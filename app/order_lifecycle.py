"""Explicit TS events. A missing row, a closed status or a failed sync is never a cancellation."""
import hashlib
import json
import re
from uuid import uuid4

from fastapi import HTTPException, Request, Response, Header
from app import crew_storage as s, crm_logist_ids as ids, logist_alerts

PROTOCOL = "gpm-ts-lifecycle-v1"
HOLD = {"pending", "review"}


def paused(order):
    return (order.get("_crm_lifecycle") or {}).get("state") in HOLD


def require_active(order):
    if paused(order):
        raise HTTPException(409, "Отмена согласуется в CRM. Подбор приостановлен")


def snapshot(order):
    state = order.get("_crm_lifecycle") or {}
    identity = [order["id"], order.get("created_at"), order.get("logist_account_id"),
                state.get("version"), order.get("status"), order.get("pending_moderation_id")]
    return {"protocol": PROTOCOL, "source_instance": s.api().CRM_SYNC_INSTANCE, "order_id": order["id"],
            "state": state.get("state", "open"),
            "event": state.get("event"), "incident": (order.get("_sync_incident") or {}).get("kind"),
            "version": hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest()}


def _retire_copy(connection, order):
    draft_id = order.pop("pending_moderation_id", None)
    if draft_id:
        draft = s.api().read_order_in_connection(connection, draft_id, for_update=True)
        if not draft or draft.get("moderation_parent_id") != order["id"]:
            raise HTTPException(409, "Не совпала версия публикации")
        draft.update(moderation_state="superseded")
        s.api().write_order_in_connection(connection, draft)
    order.pop("publication_review_hold", None)


def _recipient(connection, code):
    try:
        return ids.resolve(connection, code)["account_id"]
    except (ValueError, TypeError):
        raise HTTPException(409, "Не найден активный логист CRM")


def _apply(connection, order, action, event, data):
    api = s.api()
    state = order.get("_crm_lifecycle") or {}
    if action in {"sync_error", "owner_missing", "sync_ok"}:
        if action == "sync_ok":
            order.pop("_sync_incident", None)
        elif (order.get("_sync_incident") or {}).get("kind") != action:
            order["_sync_incident"] = {"kind": action, "event": event}
        return
    if order["status"] in {"JUNK", "CONVERTED"}:
        raise HTTPException(409, "Заявка уже закрыта")
    if action == "owner":
        require_active(order)
        owner = _recipient(connection, data["new_crm_id"])
        if order.get("pending_moderation_id"):
            raise HTTPException(409, "Сначала завершите проверку версии публикации")
        if owner != order.get("logist_account_id"):
            order.update(logist_account_id=owner, logist_phone="")
            logist_alerts.enqueue(order, "owner_changed", event)
        order.pop("_sync_incident", None)
        return
    if _recipient(connection, data["sender_crm_id"]) != order.get("logist_account_id"):
        raise HTTPException(403, "Заявка другого ответственного")
    if action == "prepare":
        require_active(order)
    elif not paused(order) or state.get("event") != event:
        raise HTTPException(409, "Не найдена соответствующая попытка отмены")
    if action == "resume":
        order["_crm_lifecycle"] = {"state": "open", "event": event}
        return
    # TS must explicitly attest that no work or payment has been recorded.
    # GPM checks its own attendance again under the same lock as the transition.
    needs_review = (data["clear"] is not True or order["status"] == "DONE_PENDING"
                    or api.cancellation_needs_review(connection, order))
    if needs_review or state.get("state") == "review":
        order["_crm_lifecycle"] = {"state": "review", "event": event}
    elif action == "prepare":
        order["_crm_lifecycle"] = {"state": "pending", "event": event}
    else:
        _retire_copy(connection, order)
        order["_crm_lifecycle"] = {"state": "cancelled", "event": event, "at": s.stamp(),
                                    "recipients": s.assigned(order)}
        order["status"] = "JUNK"
        order.pop("_sync_incident", None)


def receive(order_id, data):
    api = s.api()
    if data.get("source_instance") != api.CRM_SYNC_INSTANCE:
        raise HTTPException(403, "Только для TS")
    action, event = data.get("action"), data.get("event")
    fields = {"prepare": {"sender_crm_id", "clear"}, "confirm": {"sender_crm_id", "clear"},
              "resume": {"sender_crm_id"}, "owner": {"new_crm_id"},
              "sync_error": set(), "owner_missing": set(), "sync_ok": set()}
    if (not isinstance(action, str) or action not in fields
            or set(data) != {"source_instance", "version", "event", "action"} | fields[action]
            or not isinstance(event, str) or not re.fullmatch("[a-f0-9]{32}", event)
            or not isinstance(data["version"], str) or not re.fullmatch("[a-f0-9]{64}", data["version"])
            or ("clear" in data and type(data["clear"]) is not bool)):
        raise HTTPException(422, "Некорректное событие TS")
    with s.transaction() as connection:
        order = api.read_order_in_connection(connection, order_id, for_update=True)
        if not order or not logist_alerts.is_ts(order) or order.get("external_order_id") != order_id:
            raise HTTPException(404, "Нет исходной заявки TS")
        old = snapshot(order)
        state = order.get("_crm_lifecycle") or {}
        request = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        if state.get("request") == request:
            return old
        if data["version"] != old["version"]:
            raise HTTPException(409, "Версия заявки изменилась")
        _apply(connection, order, action, event, data)
        state = order.setdefault("_crm_lifecycle", {"state": "open"})
        state.update(version=uuid4().hex, request=request)
        api.write_order_in_connection(connection, order)
        api.record_audit_event_in_connection(
            connection, event_type="ts_order_lifecycle", outcome="success", target_type="order",
            target_id=order_id, actor_account_id="", actor_username="workstaff-test-crm",
            details={"action": action, "state": state["state"], "event": event},
        )
        return snapshot(order)


def register(app):
    @app.post("/app-api/integration/order-lifecycle/{order_id:path}")
    async def accept(order_id: str, request: Request, response: Response,
                     x_gpm_app_token: str | None = Header(default=None)):
        import asyncio
        api = s.api()
        api.check_token(x_gpm_app_token)
        response.headers["Cache-Control"] = "no-store"
        data = await api.bounded_json_payload(request, max_bytes=2048)
        return await asyncio.to_thread(receive, order_id, data)
