"""Read-only comparison for one explicitly selected TS order. No payments or state changes."""

import math

from fastapi import HTTPException

from app import crew_storage as s, crm_approved_workers_pilot as feed, ts_assignment_roster as roster


PROTOCOL = "gpm-ts-shift-v1"
ORDER_SETTING = "GPM_TS_SHIFT_RECONCILIATION_ORDER"
FINAL = {"DONE_PENDING", "CONVERTED"}


def _attendance(connection, order_id):
    api = s.api()
    rows = s.query(connection, f"""
        SELECT {api.ATTENDANCE_SELECT_FIELDS} FROM {api.ATTENDANCE_TABLE_NAME}
        WHERE order_id=? LIMIT 201
    """, (order_id,))
    if len(rows) > 200 or len({r["worker_account_id"] for r in rows}) != len(rows):
        raise HTTPException(409, "Неоднозначные отметки смены")
    # Same column order and normalization as the GPM timesheet.
    return {r["worker_account_id"]: api._attendance_from_row(tuple(r.values())) for r in rows}


def _links(connection, workers):
    if not workers:
        return {}
    api = s.api()
    rows = s.query(connection, f"""
        SELECT l.worker_account_id, l.crm_worker_id FROM {s.LINKS} l
        JOIN {api.ACCOUNTS_TABLE_NAME} a ON a.account_id=l.worker_account_id
        WHERE l.source_instance=? AND a.role='worker' AND a.is_active=TRUE
          AND l.worker_account_id IN ({','.join('?' for _ in workers)})
    """, (api.CRM_SYNC_INSTANCE, *workers))
    return {r["worker_account_id"]: r["crm_worker_id"] for r in rows
            if feed.CRM_ID.fullmatch(r["crm_worker_id"])}


def _row(order, worker, card, revision, marks, rated, review, terms):
    api = s.api()
    issues = []
    app = api.assignment_confirmation.application_for(order, worker)
    if api.assignment_confirmation.public_status(app) != "CONFIRMED":
        issues.append("assignment_pending")
    # A closed status must not hide a missing decision on changed terms.
    try:
        if api.order_changes.notice({**order, "status": "IN_PROCESS"}, worker):
            issues.append("terms_pending")
    except (KeyError, TypeError, AttributeError):
        issues.append("terms_history_invalid")
    if review:
        issues.append("attendance_review")
    if not rated and order["status"] == "CONVERTED":
        issues.append("rating_missing")

    start = api.parse_db_datetime(marks.get("check_in_at"))
    end = api.parse_db_datetime(marks.get("check_out_at"))
    hours = None
    if not start or not end:
        issues.append("missing_check_in" if not start else "missing_check_out")
    elif not marks.get("check_in_confirmed_at") or not marks.get("check_out_confirmed_at"):
        issues.append("unconfirmed_marks")
    elif end <= start:
        issues.append("invalid_interval")
    else:
        hours = math.ceil((end - start).total_seconds() / 3600)
    recorded = (order.get("worker_hours") or {}).get(worker)
    if (hours is not None or recorded is not None) and (type(recorded) is not int or recorded != hours):
        issues.append("recorded_hours_mismatch")

    # Never substitute planned hours or the customer's budget for actual work.
    payable = amount = None
    if not issues and terms and order["status"] in FINAL:
        if order["work_mode"] == "rate":
            payable = max(hours, order["min_time"])
        amount = api._order_amount(order, worker)
    return dict(crm_worker_id=card, revision=revision, rated=rated,
                check_in=marks.get("check_in_at"), check_out=marks.get("check_out_at"),
                duration_minutes=marks.get("duration_minutes"), rounded_hours=hours,
                payable_hours=payable, amount_rub=amount, issues=issues)


def _document(connection, order, sender):
    api = s.api()
    number = order["id"]
    workers = sorted(s.assigned(order))
    if len(workers) > 200 or len(workers) != len(order.get("assigned_worker_ids") or []):
        raise HTTPException(409, "Неоднозначный состав смены")
    assigned = set(workers)
    revisions = {worker: rev for rev, (worker, state) in roster._decisions(order).items()
                 if state == "approved"}
    links = _links(connection, workers)
    marks = _attendance(connection, number)
    review = {r["worker_account_id"] for r in s.query(connection, f"""
        SELECT DISTINCT worker_account_id FROM {s.MEMBERS}
        WHERE order_id=? AND status='pending_review'
    """, (number,))}
    unrated = api.worker_ratings.workers_without_review(order)
    issues = []
    if not workers:
        issues.append("empty_crew")
    if len(workers) != order.get("workers_count"):
        issues.append("staff_count_mismatch")
    if (marks.keys() | review | set(order.get("worker_hours") or {})) - assigned:
        issues.append("unassigned_attendance")
    rate = api.order_changes.terms(order)["performer_rate"]
    mode = order.get("work_mode")
    minimum = order.get("min_time")
    if (not rate or mode not in ("rate", "shift") or type(minimum) is not int
            or not 1 <= minimum <= 24):
        issues.append("unverified_terms")
    rows = [_row(order, w, links[w], revisions[w], marks.get(w, {}), w not in unrated,
                 w in review, "unverified_terms" not in issues)
            for w in workers if w in links and w in revisions]
    if len(rows) < len(workers):
        issues.append("unmatched_assignment")
    return dict(protocol=PROTOCOL, source_instance=api.CRM_SYNC_INSTANCE,
                order_id=number, sender_crm_id=str(sender["crm_logist_id"]),
                status=order["status"], scheduled_at=order.get("scheduled_at"),
                mode=mode, rate=rate, min_hours=minimum, planned_hours=order.get("hours"),
                slots=order.get("workers_count"), unmatched=len(workers) - len(rows),
                issues=issues, rows=sorted(rows, key=lambda r: r["crm_worker_id"]))


def snapshot(order_id, payload):
    api = s.api()
    scope = api.get_setting(ORDER_SETTING, "")
    if not scope or scope != order_id:
        raise HTTPException(403, "Заявка не выбрана для сверки")
    if not isinstance(payload, dict) or set(payload) != {"source_instance", "sender_crm_id"}:
        raise HTTPException(422, "Некорректный запрос сверки")
    if payload["source_instance"] != api.CRM_SYNC_INSTANCE:
        raise HTTPException(403, "Сверка доступна только для TS")
    s.require_enabled()
    with feed._read_only() as connection:
        # A legacy row can have the same display ID under a different external key.
        # Never choose the first of two matches for a financial comparison.
        display_id = "json_extract(data, '$.id')" if api._is_sqlite_connection(connection) else "data->>'id'"
        matches = s.query(connection, f"""
            SELECT order_id, data FROM {api.TABLE_NAME}
            WHERE order_id=? OR {display_id}=? LIMIT 2
        """, (order_id, order_id))
        if len(matches) > 1:
            raise HTTPException(409, "Неоднозначный номер заявки TS")
        if not matches or matches[0]["order_id"] != order_id:
            raise HTTPException(404, "Не найдена исходная заявка TS")
        order = s.decode(matches[0]["data"])
        if order.get("id") != order_id or api.crm_sync_snapshot(order)["order_id"] != order_id:
            raise HTTPException(404, "Не найдена исходная заявка TS")
        try:
            sender = api.crm_logist_ids.resolve(connection, payload["sender_crm_id"])
        except (ValueError, TypeError):
            raise HTTPException(403, "Нужен подтвержденный логист TS")
        if order.get("logist_account_id") != sender["account_id"]:
            raise HTTPException(403, "Заявка другого логиста")
        if order.get("publication_review_hold") or order.get("status") not in feed.ACTIVE | FINAL:
            raise HTTPException(409, "Заявка недоступна для сверки")
        return _document(connection, order, sender)
