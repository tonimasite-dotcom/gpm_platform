"""Order-scoped notifications. Event stamps commit with their order, never before it."""
import asyncio
from datetime import timedelta
import hashlib
import json
import logging

from app import assignment_confirmation as assignment, crew_storage as s
from app import crm_logist_ids as ids, logist_admin as admin, order_push as push, order_changes


LOG = logging.getLogger(__name__)
ACTIVE = {"PROCESSED", "IN_PROCESS"}
OPEN = ACTIVE | {"NEW", "DONE_PENDING"}
LIFETIME = timedelta(minutes=15)


def is_ts(order):
    return (order.get("source_instance") == s.api().CRM_SYNC_INSTANCE
            and order.get("source_system") == "workstaff"
            and order.get("source") in {"external", "crm"}
            and not order.get("moderation_parent_id"))


def enqueue(order, kind, key):
    owner, role = push._assignment_owner(order)
    if not owner or role != "logist" or order.get("moderation_parent_id"):
        return
    now = s.now()
    # Do not backfill historic applications, even when a subscription is enabled later.
    recent = [item for item in order.get("_alert_events", [])
              if s.api().parse_db_datetime(item["at"]) > now - LIFETIME]
    recent.append({"kind": kind, "key": key, "owner": owner, "at": s.stamp(now)})
    order["_alert_events"] = recent


def _admin(connection):
    number = admin.configured_id()
    if number:
        try:
            return ids.resolve(connection, number)["account_id"]
        except ValueError:
            pass
    return None


def _arrived(connection, order):
    rows = s.query(connection, f"""
        SELECT worker_account_id FROM {s.api().ATTENDANCE_TABLE_NAME}
        WHERE order_id=? AND check_in_at IS NOT NULL
        UNION SELECT worker_account_id FROM {s.MEMBERS} WHERE order_id=? AND action='check_in'
          AND status IN ('collected','awaiting_confirmation','pending_review','confirmed')
        """, (order["id"], order["id"]))
    return {str(row["worker_account_id"]) for row in rows}


def risks(connection, order, now):
    if order["status"] not in ACTIVE or order.get("_crm_lifecycle", {}).get("state") in {"pending", "review"}:
        return
    start = s.scheduled_start(order)
    if not start:
        return
    left = start - now
    assigned = set(s.assigned(order))
    if timedelta(0) < left <= timedelta(hours=2) and len(assigned) < int(order.get("workers_count") or 1):
        yield "crew_short", s.stamp(start)
    if timedelta(0) < left <= timedelta(minutes=30) and any(
        assignment.pending(order, worker) or order_changes.notice(order, worker) for worker in assigned
    ):
        yield "unconfirmed", s.stamp(start)
    if -LIFETIME < left <= timedelta(0) and assigned and assigned - _arrived(connection, order):
        yield "checkin_missing", s.stamp(start)


def events(connection, order, now):
    """Derive recipients only from current server state. No admin fan-out."""
    if not order or order.get("moderation_parent_id"):
        return
    status = order["status"]
    ts = is_ts(order)
    life = order.get("_crm_lifecycle") or {}
    if status == "JUNK" and life.get("state") == "cancelled":
        if now - s.api().parse_db_datetime(life["at"]) < timedelta(hours=6):
            for worker in life["recipients"]:
                yield "order_cancelled", worker, life["event"]
        return
    if status not in OPEN:
        return
    owner, role = push._assignment_owner(order)
    if role != "logist":
        return
    company = ids.for_account(connection, owner) if owner else None
    if ts or company:
        manager = _admin(connection)
        if manager:
            if not company:
                yield "owner_missing", manager, owner
            issue = order.get("_sync_incident")
            if issue and (company or issue["kind"] != "owner_missing"):
                yield issue["kind"], manager, issue["event"]
            if life.get("state") == "review":
                yield "cancel_review", manager, life["event"]
            for kind, key in risks(connection, order, now):
                yield kind, manager, key
    if not owner or (ts and not company) or life.get("state") in {"pending", "review"}:
        return
    for event in order.get("_alert_events", []):
        if event["owner"] != owner or now - s.api().parse_db_datetime(event["at"]) >= LIFETIME:
            continue
        kind, key = event["kind"], event["key"]
        if kind == "crm_order" and status == "NEW" and ts:
            policy = admin._read_policy(connection, owner)
            if policy["notify_new_orders"] and policy["can_publish_orders"]:
                yield kind, owner, key
        elif kind == "owner_changed" and ts:
            yield kind, owner, key
        elif status in ACTIVE:
            for item in order.get("applications") or []:
                if kind == "worker_applied" and item.get("id") == key and item.get("status") == "PENDING":
                    yield kind, owner, key
                    break
                if (kind == "worker_confirmed" and (item.get(assignment.FIELD) or {}).get("revision") == key
                        and assignment.public_status(item) == "CONFIRMED"
                        and item.get("worker_id") in s.assigned(order)):
                    yield kind, owner, key
                    break


def _still_valid(oid, event):
    with s.api().db_connection() as connection:
        current = s.api().read_order_in_connection(connection, oid)
        return event in events(connection, current, s.now())


def dispatch(directory, order):
    with s.api().db_connection() as connection:
        pending = list(events(connection, order, s.now()))
    for event in pending:
        kind, account, key = event
        event_id = hashlib.sha256(json.dumps([order["id"], kind, account, key]).encode()).hexdigest()
        push._deliver_assignment_event(
            directory, kind, order, [account], event_id=event_id,
            owner_role=None if kind == "order_cancelled" else "logist", deduplicate=True,
            still_valid=lambda event=event: _still_valid(order["id"], event),
        )


def tick(directory):
    api = s.api()
    with push._store(directory) as store:
        store.execute("DELETE FROM alert_receipts WHERE expires < unixepoch()")
    # Keyset pagination releases the database connection before network I/O.
    last = ""
    if api.is_postgres_enabled():
        status, life, at = "data->>'status'", "data->'_crm_lifecycle'->>'state'", "data->'_crm_lifecycle'->>'at'"
    else:
        status, life, at = (f"json_extract(data, '$.{p}')" for p in ("status", "_crm_lifecycle.state", "_crm_lifecycle.at"))
    while True:
        with api.db_connection() as connection:
            page = s.query(connection, f"""
                SELECT order_id, data FROM {api.TABLE_NAME} WHERE order_id > ? AND (
                  {status} IN ('NEW','PROCESSED','IN_PROCESS','DONE_PENDING')
                  OR ({life}='cancelled' AND {at}>?)) ORDER BY order_id LIMIT 100
                """, (last, s.stamp(s.now() - timedelta(hours=6))))
        if not page:
            break
        for row in page:
            last = row["order_id"]
            try:
                dispatch(directory, s.decode(row["data"]))
            except Exception as exc:
                LOG.warning("Logist notification deferred (%s)", type(exc).__name__)


async def run():
    while True:
        try:
            directory = push._directory()
            if directory is not None:
                await asyncio.to_thread(tick, directory)
        except Exception as exc:
            LOG.warning("Order alert cycle deferred (%s)", type(exc).__name__)
        await asyncio.sleep(30)
