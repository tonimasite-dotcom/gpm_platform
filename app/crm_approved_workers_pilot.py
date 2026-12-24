"""Read-only, isolated TS pilot for approved applications.

The existing verified/manual CRM worker links are the only identity authority.
A preview registration receipt or a matching phone is never an active link.
The pilot remains isolated. The separately enabled TS feed is read-only.
"""
from collections import Counter
from contextlib import contextmanager
import hashlib
import hmac
import re

from fastapi import HTTPException

from app import crew_storage as s
from app.phone_numbers import normalize_russian_phone

PROTOCOL = "gpm-ts-approved-workers-pilot-v1"
FLAG = "GPM_TS_APPROVED_WORKERS_PILOT_ENABLED"
OPERATION = "approved_workers_pilot"
LIVE_OPERATION = "approved_workers_sync"
LIVE_FLAG = "GPM_TS_APPROVED_WORKERS_SYNC_ENABLED"
STATUS_PROTOCOL = "gpm-ts-linked-worker-status-v1"
PROOF_CONTEXT = STATUS_PROTOCOL
STATUS_PAGE_SIZE = 50
ACTIVE = {"PROCESSED", "IN_PROCESS"}
CRM_ID = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)


def _require_enabled(*, live=False):
    api = s.api()
    flag = LIVE_FLAG if live else FLAG
    if str(api.get_setting(flag, "false")).lower() != "true" or (not live and api.is_production_environment()):
        raise HTTPException(503, "Передача назначений и статусов в TS выключена")


@contextmanager
def _read_only():
    api = s.api()
    with api.db_connection() as connection:
        if api._is_sqlite_connection(connection):
            connection.execute("BEGIN")
            connection.execute("PRAGMA query_only=ON")
        else:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        yield connection


def _version_time(value):
    parsed = s.api().parse_db_datetime(value)
    if parsed is None:
        raise HTTPException(409, "Не удалось определить версию статуса проверки")
    return parsed.isoformat(timespec="microseconds")


def _verification_statuses(connection, worker_id):
    # Read only status metadata. No document, reason, name or phone leaves GPM.
    rows = s.query(connection, f"""
        SELECT submission_id, verification_type, status, submitted_at, reviewed_at
        FROM {s.api().WORKER_VERIFICATIONS_TABLE_NAME}
        WHERE worker_account_id=?
        ORDER BY submitted_at DESC, submission_id DESC
    """, (worker_id,))
    latest = {}
    for row in rows:
        kind = row["verification_type"]
        if kind in latest or kind not in {"identity", "npd"}:
            continue
        if row["status"] not in {"pending", "verified", "rejected"}:
            raise HTTPException(409, "Неизвестный статус проверки")
        latest[kind] = {
            "status": row["status"],
            "submission_id": str(row["submission_id"]),
            "submitted_at": _version_time(row["submitted_at"]),
            "reviewed_at": _version_time(row["reviewed_at"]) if row["reviewed_at"] is not None else None,
        }
    return latest


def snapshot(order_id, payload):
    return _snapshot(order_id, payload, live=False)


def live_snapshot(order_id, payload):
    return _snapshot(order_id, payload, live=True)


def _snapshot(order_id, payload, *, live):
    _require_enabled(live=live)
    api = s.api()
    if not isinstance(payload, dict) or set(payload) != {"operation", "source_instance", "sender_crm_id"}:
        raise HTTPException(422, "Некорректный запрос назначений")
    if payload["operation"] != (LIVE_OPERATION if live else OPERATION) or payload["source_instance"] != api.CRM_SYNC_INSTANCE:
        raise HTTPException(403, "Поддерживается только тестовая CRM")

    # Do not call init_db(), the QR write path, or any account creation method.
    with _read_only() as connection:
        order = api.read_order_in_connection(connection, order_id)
        if order is None:
            raise HTTPException(404, "Заявка не найдена")
        crm = api.crm_sync_snapshot(order)
        if crm["order_id"] != order_id:
            raise HTTPException(409, "Нужен номер исходной заявки TS")
        try:
            sender = api.crm_logist_ids.resolve(connection, payload["sender_crm_id"])
        except (ValueError, TypeError):
            raise HTTPException(403, "Укажите сохраненный ID логиста GPM")
        # Even an administrator may not act as the sender of someone else's TS order.
        if str(order.get("logist_account_id") or "") != sender["account_id"]:
            raise HTTPException(403, "Заявка закреплена за другим логистом")
        eligible = (order.get("status") in ACTIVE and not order.get("publication_review_hold")
                    and not s.api().order_lifecycle.paused(order))
        document = {
            "protocol": PROTOCOL,
            "source_instance": api.CRM_SYNC_INSTANCE,
            "order_id": crm["order_id"],
            "sender_crm_id": str(sender["crm_logist_id"]),
            "eligible": bool(eligible),
            "rows": [],
            "deferred_count": 0,
        }
        if not eligible:
            return document

        assigned = set(s.assigned(order))
        approved = {
            str(item.get("worker_id") or "")
            for item in order.get("applications") or []
            if isinstance(item, dict) and item.get("status") == "APPROVED"
            and item.get("decision_reason") not in {"assignment_declined", "order_changes_declined"}
        } & assigned
        approved.discard("")
        if len(approved) > 200:
            raise HTTPException(409, "Состав заявки требует отдельной проверки")
        for worker_id in sorted(approved):
            # Confirmation PENDING is intentional: the owner chose the logist's
            # approval, not the later worker response, as the transfer trigger.
            row = s.one(connection, f"""
                SELECT l.crm_worker_id
                FROM {s.LINKS} l
                JOIN {api.ACCOUNTS_TABLE_NAME} a ON a.account_id=l.worker_account_id
                WHERE l.source_instance=? AND l.worker_account_id=?
                  AND a.role='worker' AND a.is_active=TRUE
            """, (api.CRM_SYNC_INSTANCE, worker_id))
            if row is None or not CRM_ID.fullmatch(str(row["crm_worker_id"])):
                document["deferred_count"] += 1
                continue
            document["rows"].append({
                "crm_worker_id": str(row["crm_worker_id"]),
                "verifications": _verification_statuses(connection, worker_id),
            })
        document["rows"].sort(key=lambda row: row["crm_worker_id"])
        return document


def _phone(value):
    try:
        return normalize_russian_phone(value)
    except ValueError:
        if not isinstance(value, str) or len(value) > 64:
            return None
        number = re.sub(r"[()\s-]", "", value)
        return number if re.fullmatch(r"\+[1-9][0-9]{7,14}", number) else None


def _worker_phones(connection):
    api = s.api()
    phone = "json_extract(p.data, '$.phone')" if api._is_sqlite_connection(connection) else "p.data->>'phone'"
    rows = s.query(connection, f"""
        SELECT a.account_id, {phone} AS phone
        FROM {api.ACCOUNTS_TABLE_NAME} a
        JOIN {api.PROFILES_TABLE_NAME} p ON p.account_id=a.account_id
        WHERE a.role='worker' AND a.is_active=TRUE
    """)
    return {str(row["account_id"]): _phone(row["phone"]) for row in rows}


def worker_statuses(payload, token):
    _require_enabled(live=True)
    api = s.api()
    if not isinstance(payload, dict) or set(payload) != {"source_instance", "cursor"}:
        raise HTTPException(422, "Некорректный запрос статусов")
    cursor = payload["cursor"]
    if not isinstance(cursor, str) or (cursor and not CRM_ID.fullmatch(cursor)):
        raise HTTPException(422, "Некорректная страница статусов")
    if payload["source_instance"] != api.CRM_SYNC_INSTANCE:
        raise HTTPException(403, "Поддерживается только тестовая CRM")

    rows = []
    with _read_only() as connection:
        links = s.query(connection, f"""
            SELECT l.crm_worker_id, l.worker_account_id
            FROM {s.LINKS} l JOIN {api.ACCOUNTS_TABLE_NAME} a ON a.account_id=l.worker_account_id
            WHERE l.source_instance=? AND l.crm_worker_id>?
              AND a.role='worker' AND a.is_active=TRUE
            ORDER BY l.crm_worker_id
            LIMIT ?
        """, (api.CRM_SYNC_INSTANCE, cursor, STATUS_PAGE_SIZE + 1))
        page = links[:STATUS_PAGE_SIZE]
        phones = _worker_phones(connection) if page else {}
        counts = Counter(phone for phone in phones.values() if phone)
        for link in page:
            crm_id = str(link["crm_worker_id"])
            worker_id = str(link["worker_account_id"])
            if not CRM_ID.fullmatch(crm_id):
                raise HTTPException(409, "Некорректная подтвержденная связь с TS")
            phone = phones.get(worker_id)
            if not phone or counts[phone] != 1:
                continue
            profile_id = "gpm_" + hashlib.sha256(worker_id.encode("utf-8")).hexdigest()
            message = "\n".join((PROOF_CONTEXT, profile_id, crm_id, phone))
            rows.append({
                "crm_worker_id": crm_id,
                "profile_id": profile_id,
                "phone_proof": hmac.new(token.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest(),
                "verifications": _verification_statuses(connection, worker_id),
            })

    return {
        "protocol": STATUS_PROTOCOL,
        "source_instance": api.CRM_SYNC_INSTANCE,
        "next_cursor": str(page[-1]["crm_worker_id"]) if len(links) > STATUS_PAGE_SIZE else "",
        "rows": rows,
    }
