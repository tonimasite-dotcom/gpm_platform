"""One explicitly scoped TS assignment. Keep the existing v1 feeds read-only."""
import hashlib
import hmac
import json
import re

from fastapi import HTTPException

from app import crew_storage as s, crm_approved_workers_pilot as feed
from app.phone_numbers import normalize_russian_phone

PROTOCOL = "gpm-ts-assignment-v2"
SCOPE_FILE = "ts-assignment-pilot.json"


def _scope(order_id):
    # This file is provisioned out of band. Never select a pilot via request fields.
    path = s.api().private_upload_dir() / SCOPE_FILE
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            raise ValueError()
        scope = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(scope, dict) or scope.get("order_id") != order_id
                or not isinstance(scope.get("worker_account_id"), str) or not scope["worker_account_id"]
                or not re.fullmatch("[0-9a-f]{64}", str(scope.get("peer_hash", "")))):
            raise ValueError()
    except (OSError, ValueError):
        raise HTTPException(403, "Заявка вне пилота TS")
    return scope


def _proof(token, *values):
    message = json.dumps([PROTOCOL, *values], ensure_ascii=False, separators=(",", ":"))
    return hmac.new(token.encode(), message.encode(), hashlib.sha256).hexdigest()


def _inspect(connection, order_id, payload, token, binding):
    api = s.api()
    scope = _scope(order_id)
    worker = scope["worker_account_id"]
    order = api.read_order_in_connection(connection, order_id, for_update=binding)
    if order is None or api.crm_sync_snapshot(order)["order_id"] != order_id:
        raise HTTPException(404, "Заявка TS не найдена")
    try:
        sender = api.crm_logist_ids.resolve(connection, payload["sender_crm_id"])
    except (TypeError, ValueError):
        raise HTTPException(403, "Нужен логист TS")
    if order.get("logist_account_id") != sender["account_id"]:
        raise HTTPException(403, "Заявка другого логиста")
    code = str(sender["crm_logist_id"])
    base = dict(protocol=PROTOCOL, source_instance=api.CRM_SYNC_INSTANCE,
                order_id=order_id, sender_crm_id=code)

    def inactive():
        if binding:
            raise HTTPException(409, "Назначение или данные исполнителя изменились")
        return dict(base, state="hold")

    if s.api().order_lifecycle.paused(order) or order.get("status") not in feed.ACTIVE or order.get("publication_review_hold"):
        return inactive()
    items = [a for a in order.get("applications") or []
             if isinstance(a, dict) and a.get("worker_id") == worker]
    if len(items) != 1:
        return inactive()
    item = items[0]
    confirmation = item.get("assignment_confirmation") or {}
    rev = confirmation.get("revision")
    if not isinstance(rev, str) or not re.fullmatch("[0-9a-f]{32}", rev):
        return inactive()
    assigned = worker in s.assigned(order)
    approved = (assigned and item.get("status") == "APPROVED" and
                confirmation.get("status") in {"PENDING", "CONFIRMED"} and
                item.get("decision_reason") not in {"assignment_declined", "order_changes_declined"})
    declined = (not assigned and item.get("status") == "REJECTED" and item.get("decided_by") == worker
                and ((item.get("decision_reason") == "assignment_declined" and
                      confirmation.get("status") == "DECLINED") or
                     item.get("decision_reason") == "order_changes_declined"))
    if not (approved or declined):
        return inactive()
    if binding:
        api._read_profile_in_connection(connection, worker)  # serialize against profile edits
    link = s.one(connection, f"SELECT crm_worker_id FROM {s.LINKS} WHERE source_instance=? AND worker_account_id=?",
                 (api.CRM_SYNC_INSTANCE, worker))
    linked = str(link["crm_worker_id"]) if link else ""
    if linked and not _peer(scope, order_id, linked):
        return inactive()
    if declined:
        if binding or not linked or api._read_attendance_in_connection(connection, order_id, worker):
            return inactive()
        return dict(base, state="declined", revision=rev, crm_worker_id=linked)

    phones = feed._worker_phones(connection)
    try:
        phone = normalize_russian_phone(phones.get(worker))
    except ValueError:
        return inactive()
    if list(phones.values()).count(phone) != 1:
        return inactive()
    # Restrict automatic matching to a reviewed identity. Do not send documents or numbers.
    if feed._verification_statuses(connection, worker).get("identity", {}).get("status") != "verified":
        return inactive()
    context = (order_id, code, rev)
    challenge = _proof(token, *context, phone)
    if binding:
        crm_id = payload["crm_worker_id"]
        if (not isinstance(crm_id, str) or not _peer(scope, order_id, crm_id)
                or payload["revision"] != rev
                or not isinstance(payload["proof"], str) or not re.fullmatch("[a-f0-9]{64}", payload["proof"])
                or not hmac.compare_digest(_proof(token, *context, phone, crm_id), payload["proof"])):
            raise HTTPException(409, "Не подтверждено совпадение исполнителя")
        if linked and linked != crm_id:
            raise HTTPException(409, "Замена действующей связи запрещена")
        if not linked:
            # The two unique keys also protect concurrent requests for the same card.
            inserted = s.one(connection, f"""INSERT INTO {s.LINKS}
                (source_instance,crm_worker_id,worker_account_id,linked_by,linked_at)
                VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING crm_worker_id""",
                (api.CRM_SYNC_INSTANCE, crm_id, worker, sender["account_id"], s.stamp()))
            if not inserted:
                raise HTTPException(409, "Конфликт связи исполнителя")
            api.record_audit_event_in_connection(
                connection, event_type="ts_worker_auto_linked", outcome="success",
                actor_account_id=sender["account_id"], actor_username="ts-assignment-sync",
                target_type="order", target_id=order_id,
                details={"crm_worker_id": crm_id, "worker_account_id": worker, "revision": rev},
            )
            linked = crm_id
    return dict(base, state="approved", revision=rev, crm_worker_id=linked, phone_proof=challenge)


def _peer(scope, order_id, crm_id):
    return bool(feed.CRM_ID.fullmatch(crm_id) and hmac.compare_digest(
        scope["peer_hash"], hashlib.sha256((order_id + "/" + crm_id).encode()).hexdigest()))


def exchange(order_id, payload, token):
    feed._require_enabled(live=True)
    s.require_enabled()
    if not isinstance(payload, dict) or not token or payload.get("operation") not in ("inspect", "bind"):
        raise HTTPException(422, "Некорректный запрос назначения")
    binding = payload["operation"] == "bind"
    fields = {"source_instance", "sender_crm_id", "operation"}
    if binding:
        fields.update({"crm_worker_id", "revision", "proof"})
    if set(payload) != fields or payload.get("source_instance") != s.api().CRM_SYNC_INSTANCE:
        raise HTTPException(403, "Доступно только для TS")
    with (s.transaction() if binding else feed._read_only()) as connection:
        return _inspect(connection, order_id, payload, token, binding)
