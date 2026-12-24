"""Route linked TS orders without changing their business status or exposing staff profiles."""
import hashlib
import json
import re
from uuid import uuid4

from fastapi import HTTPException, Request, Response, Header
from app import crew_storage as s, crm_logist_ids as ids, logist_alerts

PROTOCOL = "gpm-ts-routing-v1"


def snapshot(order):
    state = order.get("_crm_routing") or {}
    identity = [order["id"], order.get("created_at"), order.get("logist_account_id"),
                state.get("version"), order.get("status"), order.get("pending_moderation_id")]
    return {"protocol": PROTOCOL, "source_instance": s.api().CRM_SYNC_INSTANCE, "order_id": order["id"],
            "incident": (order.get("_sync_incident") or {}).get("kind"),
            "version": hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest()}


def _recipient(connection, code):
    try:
        return ids.resolve(connection, code)["account_id"]
    except (ValueError, TypeError):
        raise HTTPException(409, "Не найден активный логист CRM")


def _apply(connection, order, action, event, data):
    if action in {"sync_error", "owner_missing", "sync_ok"}:
        if action == "sync_ok":
            order.pop("_sync_incident", None)
        elif (order.get("_sync_incident") or {}).get("kind") != action:
            order["_sync_incident"] = {"kind": action, "event": event}
        return
    if order["status"] in {"JUNK", "CONVERTED"}:
        raise HTTPException(409, "Заявка уже закрыта")
    if action == "owner":
        owner = _recipient(connection, data["new_crm_id"])
        if order.get("pending_moderation_id"):
            raise HTTPException(409, "Сначала завершите проверку версии публикации")
        if owner != order.get("logist_account_id"):
            order.pop("_alert_events", None)
            order.update(logist_account_id=owner, logist_phone="", telegram_username="")
            logist_alerts.enqueue(order, "owner_changed", event)
        order.pop("_sync_incident", None)
        return


def receive(order_id, data):
    api = s.api()
    if data.get("source_instance") != api.CRM_SYNC_INSTANCE:
        raise HTTPException(403, "Только для TS")
    action, event = data.get("action"), data.get("event")
    fields = {"owner": {"new_crm_id"},
              "sync_error": set(), "owner_missing": set(), "sync_ok": set()}
    if (not isinstance(action, str) or action not in fields
            or set(data) != {"source_instance", "version", "event", "action"} | fields[action]
            or not isinstance(event, str) or not re.fullmatch("[a-f0-9]{32}", event)
            or not isinstance(data["version"], str) or not re.fullmatch("[a-f0-9]{64}", data["version"])):
        raise HTTPException(422, "Некорректное событие TS")
    with s.transaction() as connection:
        order = api.read_order_in_connection(connection, order_id, for_update=True)
        if not order or not logist_alerts.is_ts(order) or order.get("external_order_id") != order_id:
            raise HTTPException(404, "Нет исходной заявки TS")
        old = snapshot(order)
        state = order.get("_crm_routing") or {}
        request = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        if state.get("request") == request:
            return old
        if data["version"] != old["version"]:
            raise HTTPException(409, "Версия заявки изменилась")
        _apply(connection, order, action, event, data)
        state = order.setdefault("_crm_routing", {})
        state.update(version=uuid4().hex, request=request)
        api.write_order_in_connection(connection, order)
        api.record_audit_event_in_connection(
            connection, event_type="ts_order_routing", outcome="success", target_type="order",
            target_id=order_id, actor_account_id="", actor_username="workstaff-test-crm",
            details={"action": action, "event": event},
        )
        return snapshot(order)


def register(app):
    @app.post("/app-api/integration/order-routing/{order_id:path}")
    async def accept(order_id: str, request: Request, response: Response,
                     x_gpm_app_token: str | None = Header(default=None)):
        import asyncio
        api = s.api()
        api.check_token(x_gpm_app_token)
        response.headers["Cache-Control"] = "no-store"
        data = await api.bounded_json_payload(request, max_bytes=2048)
        return await asyncio.to_thread(receive, order_id, data)
