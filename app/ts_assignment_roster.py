"""Reconcile individual decisions on an authenticated, original TS order."""
from collections import Counter
import hashlib
import hmac
import json
import re

from fastapi import HTTPException

from app import crew_storage as s, crm_approved_workers_pilot as feed
from app.phone_numbers import normalize_russian_phone

PROTOCOL = "gpm-ts-assignment-roster-v1"
LIMIT = 200
REV = re.compile("[0-9a-f]{32}")
PROOF = re.compile("[0-9a-f]{64}")


def proof(token, *values):
    message = json.dumps([PROTOCOL, *values], ensure_ascii=False, separators=(",", ":"))
    return hmac.new(token.encode(), message.encode(), hashlib.sha256).hexdigest()


def _valid(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value)


def _requests(payload):
    fields = {"operation", "source_instance", "sender_crm_id"}
    if payload.get("operation") == "inspect" and set(payload) == fields:
        return {}
    rows = payload.get("rows")
    if (payload.get("operation") != "confirm" or set(payload) != fields | {"rows"}
            or not isinstance(rows, list) or not 1 <= len(rows) <= LIMIT):
        raise HTTPException(422, "Некорректный запрос состава TS")
    requests, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict):
            raise HTTPException(422, "Некорректная запись TS")
        needed = {"state", "revision", "crm_worker_id"}
        if row.get("state") == "approved":
            needed.add("proof")
            if not _valid(PROOF, row.get("proof")):
                raise HTTPException(422, "Не подтвержден номер")
        elif row.get("state") != "declined":
            raise HTTPException(422, "Неизвестное состояние назначения")
        if (set(row) != needed or not _valid(REV, row.get("revision"))
                or not _valid(feed.CRM_ID, row.get("crm_worker_id"))
                or row["revision"] in requests or row["crm_worker_id"] in seen):
            raise HTTPException(422, "Неверные или повторные назначения")
        requests[row["revision"]] = row
        seen.add(row["crm_worker_id"])
    return requests


def _decisions(order):
    assigned = set(s.assigned(order))
    apps = [a for a in order.get("applications") or [] if isinstance(a, dict)
            and isinstance(a.get("worker_id"), str) and a["worker_id"]]
    counts = Counter(a["worker_id"] for a in apps)
    result = {}
    for item in apps:
        worker = item["worker_id"]
        confirmation = item.get("assignment_confirmation")
        if counts[worker] != 1 or not isinstance(confirmation, dict):
            continue
        rev = confirmation.get("revision")
        if not _valid(REV, rev):
            continue
        reason = item.get("decision_reason")
        if (worker in assigned and item.get("status") == "APPROVED"
                and confirmation.get("status") in ("PENDING", "CONFIRMED")
                and reason not in ("assignment_declined", "order_changes_declined")):
            state = "approved"
        elif (worker not in assigned and item.get("status") == "REJECTED"
              and item.get("decided_by") == worker
              and ((reason == "assignment_declined" and confirmation.get("status") == "DECLINED")
                   or reason == "order_changes_declined")):
            state = "declined"
        else:
            continue
        if rev in result:
            raise HTTPException(409, "Неоднозначная версия назначения")
        result[rev] = (worker, state)
    return result


def _link(connection, worker, card, actor, number, revision):
    api = s.api()
    inserted = s.one(connection, f"""INSERT INTO {s.LINKS}
        (source_instance,crm_worker_id,worker_account_id,linked_by,linked_at)
        VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING crm_worker_id""",
        (api.CRM_SYNC_INSTANCE, card, worker, actor, s.stamp()))
    if inserted:
        api.record_audit_event_in_connection(
            connection, event_type="ts_worker_auto_linked", outcome="success",
            actor_account_id=actor, actor_username="ts-assignment-sync",
            target_type="order", target_id=number,
            details={"crm_worker_id": card, "worker_account_id": worker, "revision": revision})
        return True
    # Another order may have linked the same pair while this order was being read.
    return bool(s.one(connection, f"""SELECT 1 FROM {s.LINKS}
        WHERE source_instance=? AND crm_worker_id=? AND worker_account_id=?""",
        (api.CRM_SYNC_INSTANCE, card, worker)))


def _changed():
    raise HTTPException(409, "Состав заявки изменился. Обновите данные")


def exchange(order_id, payload, token):
    feed._require_enabled(live=True)
    s.require_enabled()
    api = s.api()
    if not token or not isinstance(payload, dict) or payload.get("source_instance") != api.CRM_SYNC_INSTANCE:
        raise HTTPException(403, "Обмен доступен только для TS")
    requests = _requests(payload)
    with (s.transaction() if requests else feed._read_only()) as connection:
        order = api.read_order_in_connection(connection, order_id, for_update=bool(requests))
        if not order or api.crm_sync_snapshot(order)["order_id"] != order_id:
            raise HTTPException(404, "Исходная заявка TS не найдена")
        try:
            sender = api.crm_logist_ids.resolve(connection, payload["sender_crm_id"])
        except (ValueError, TypeError):
            raise HTTPException(403, "Нужен подтвержденный логист TS")
        if order.get("logist_account_id") != sender["account_id"]:
            raise HTTPException(403, "Заявка другого логиста")
        code = str(sender["crm_logist_id"])
        result = dict(protocol=PROTOCOL, source_instance=api.CRM_SYNC_INSTANCE, order_id=order_id,
                      sender_crm_id=code, rows=[], deferred_count=0)
        if (api.order_lifecycle.paused(order) or order.get("status") not in feed.ACTIVE or order.get("publication_review_hold")
                or api.attendance_already_started(connection, order)):
            if requests:
                _changed()
            return result
        decisions = _decisions(order)
        if requests:
            # Lock profiles in a stable order and recompute every decision. A stale
            # revision, another sender or a changed phone cannot authorize a write.
            if not requests.keys() <= decisions.keys():
                _changed()
            decisions = {rev: decisions[rev] for rev in requests}
            for worker, state in sorted(decisions.values()):
                if state == "approved":
                    api._read_profile_in_connection(connection, worker)
        elif not decisions and not s.assigned(order):
            return result
        if not requests:
            approved = {w for w, state in decisions.values() if state == "approved"}
            result["deferred_count"] = len(set(s.assigned(order)) - approved)
        phones = feed._worker_phones(connection) if any(v[1] == "approved" for v in decisions.values()) else {}
        counts = Counter(phone for phone in phones.values() if phone)
        context = (order_id, code)
        for rev, (worker, state) in decisions.items():
            claim = requests.get(rev)
            if claim and claim["state"] != state:
                _changed()
            link = s.one(connection, f"""SELECT crm_worker_id FROM {s.LINKS}
                WHERE source_instance=? AND worker_account_id=?""", (api.CRM_SYNC_INSTANCE, worker))
            card = str(link["crm_worker_id"]) if link else ""
            if link and not _valid(feed.CRM_ID, card):
                raise HTTPException(409, "Проверьте связь карточки TS")
            item = dict(revision=rev, state=state, crm_worker_id=card)
            if state == "declined":
                if claim and (not card or card != claim["crm_worker_id"]):
                    _changed()
                if not card:
                    continue
            else:
                try:
                    phone = normalize_russian_phone(phones.get(worker))
                except ValueError:
                    phone = ""
                # Never create a link by a phone suffix, an ambiguous number or
                # an unreviewed identity. Previously confirmed links stay stable.
                if (not phone or counts[phone] != 1 or
                        (not card and feed._verification_statuses(connection, worker)
                         .get("identity", {}).get("status") != "verified")):
                    if claim:
                        _changed()
                    result["deferred_count"] += 1
                    continue
                item["phone_proof"] = proof(token, "match", *context, phone)
                if claim:
                    requested = claim["crm_worker_id"]
                    expected = proof(token, "bind", *context, rev, phone, requested)
                    if not hmac.compare_digest(claim["proof"], expected) or (card and card != requested):
                        _changed()
                    if not card and not _link(connection, worker, requested, sender["account_id"], order_id, rev):
                        # A card already linked to someone else blocks this person alone.
                        result["deferred_count"] += 1
                        continue
                    item["crm_worker_id"] = requested
            result["rows"].append(item)
        if len(result["rows"]) > LIMIT:
            raise HTTPException(409, "Состав заявки требует проверки")
        return result
