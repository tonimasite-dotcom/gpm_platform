"""Two-worker TS check. Import for isolated tests, run one phase at a time on GPM."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
import re
import signal
import sys
import time
from unittest.mock import patch

from app import app_orders_api as api
from app import assignment_confirmation, crew_confirmation, crew_flow, crew_storage
from app import crm_approved_workers_pilot as feed
from app import order_changes, worker_ratings


MARKER = "Тест TS и GPM. Два исполнителя, 1 и 5 часов, минимум 4 часа. "
PHASES = ("inspect", "assign", "leader", "arrival", "short_exit", "long_exit", "accept", "verify")
AMOUNTS = (2600, 3250)
MINUTES = (60, 300)
RESERVED = {f"{n:03d}/26" for n in range(1, 8)}


class StopCheck(Exception):
    """Only fixed diagnostic codes are emitted, never database or API messages."""


def require(condition, code):
    if not condition:
        raise StopCheck(code)


def log(label, event, elapsed=0, reason="-"):
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"{timestamp} step={label} event={event} elapsed_ms={elapsed} reason={reason}", flush=True)


def failure_code(error):
    if isinstance(error, StopCheck):
        return str(error)
    if isinstance(error, TimeoutError):
        return "step_timeout"
    sqlstate = getattr(error, "pgcode", None)
    if sqlstate in ("55P03", "57014", "40P01", "40001"):
        return "sql_" + sqlstate
    status = getattr(error, "status_code", None)
    if type(status) is int and 400 <= status <= 599:
        return f"http_{status}"
    return "unexpected_error"


def on_timeout(signum, frame):
    raise TimeoutError()


@contextmanager
def step(label, seconds=20):
    """Set one non-nested deadline. The SSH wrapper also bounds the whole process."""
    started = time.monotonic()
    log(label, "start")
    previous = signal.signal(signal.SIGALRM, on_timeout)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    except Exception as error:
        log(label, "failed", int((time.monotonic() - started) * 1000), failure_code(error))
        raise
    else:
        log(label, "ok", int((time.monotonic() - started) * 1000))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


@contextmanager
def bounded_database(read_only=False):
    """Apply limits to every new connection, including those opened by API helpers."""
    dsn = api.postgres_dsn()
    if not dsn:
        require(not api.is_production_environment(), "postgres_required")
        yield
        return
    from psycopg2.extensions import make_dsn, parse_dsn
    options = parse_dsn(dsn).get("options", "")
    options += " -c statement_timeout=8000 -c lock_timeout=2500"
    options += " -c idle_in_transaction_session_timeout=15000"
    if read_only:
        options += " -c default_transaction_read_only=on"
    limited = make_dsn(dsn, connect_timeout=5, options=options)
    with patch.object(api, "postgres_dsn", return_value=limited):
        yield


@dataclass(frozen=True)
class Case:
    number: str
    start: datetime
    logist: dict
    workers: tuple
    cards: tuple

    @property
    def ids(self):
        return {worker["sub"] for worker in self.workers}


def read_order(number):
    # get_order() calls init_db(). Preflight must not initialize or migrate anything.
    with feed._read_only() as conn:
        return api.read_order_in_connection(conn, number)


def check_identity(case, order):
    require(order and order.get("id") == case.number, "order_missing")
    require(case.number not in RESERVED, "reserved_order")
    require(api.crm_sync_snapshot(order)["order_id"] == case.number, "wrong_ts_order")
    require(order.get("logist_account_id") == case.logist["sub"], "wrong_logist")
    require(order.get("description") == MARKER + case.number + ".", "wrong_test_marker")
    require(order.get("address") == "Москва, Тестовая улица, " + str(order.get("address_number")), "wrong_test_address")
    require(str(order.get("address_number")).isdigit(), "wrong_address_number")
    require(api.parse_db_datetime(order["scheduled_at"]) == case.start, "schedule_changed")
    require(order.get("workers_count") == 2 and order.get("min_time") == 4, "wrong_terms")
    require(order.get("hours") == 4, "wrong_duration")
    require(order.get("work_mode") == "rate" and order.get("price_per_hour") == 650, "wrong_rate")
    require(api.order_city_identity(order) == api.normalized_city_identity("Москва"), "wrong_city")
    require(not order.get("publication_review_hold") and not order.get("pending_moderation_id"), "moderation_pending")
    require(api._attendance_verifier_mode(order) == "guest_code", "wrong_qr_mode")
    require(len(case.ids) == len(set(case.cards)) == 2, "duplicate_worker_or_card")


def preflight(case):
    with step("order.preflight"):
        order = read_order(case.number)
        check_identity(case, order)
        require(case.start >= api.utc_now() + timedelta(minutes=30), "start_too_close_or_past")
        require(order["status"] == "NEW", "order_not_new")
        require(not any(order.get(field) for field in ("assigned_worker_ids", "applications", "worker_hours", "worker_reviews")), "order_has_history")
        with feed._read_only() as conn:
            require(not api.attendance_already_started(conn, order), "attendance_exists")
    for label, worker in zip(("short", "long"), case.workers):
        with step("eligibility." + label):
            profile = api.get_account_profile(worker)
            require(api.order_city_identity(order) in api.worker_profile_cities(profile), "city_mismatch")
            require(api.worker_can_discover_order({**order, "status": "PROCESSED"}, profile), "worker_ineligible")
    return order


def assign(case):
    # Eligibility is checked before any write. This scenario never edits worker profiles.
    preflight(case)
    with step("publish"):
        order = api.patch_order_atomically(case.number, {"status": "PROCESSED"}, actor=case.logist, integration=False)
        require(order["status"] == "PROCESSED", "publish_failed")
    applications = []
    for label, worker in zip(("short", "long"), case.workers):
        with step("apply." + label):
            result = api.apply_to_order_atomically(case.number, worker, terms_revision=order_changes.revision(order))
            require(result["status"] == "PENDING" and result["worker_id"] == worker["sub"], "application_failed")
            applications.append(result["id"])
    for label, application in zip(("short", "long"), applications):
        with step("approve." + label):
            api.decide_order_application_atomically(case.number, application, "APPROVED", case.logist)
    with step("roster.approved"):
        order = read_order(case.number)
        require(order["status"] == "IN_PROCESS" and set(order["assigned_worker_ids"]) == case.ids, "assignment_failed")
        payload = {"operation": feed.LIVE_OPERATION, "source_instance": api.CRM_SYNC_INSTANCE, "sender_crm_id": "1"}
        roster = feed.live_snapshot(case.number, payload)
        require(roster["eligible"] and not roster["deferred_count"], "roster_deferred")
        require({row["crm_worker_id"] for row in roster["rows"]} == set(case.cards), "roster_mismatch")
    for label, worker in zip(("short", "long"), case.workers):
        with step("confirm." + label):
            item = assignment_confirmation.application_for(order, worker["sub"])
            require(assignment_confirmation.public_status(item) == "PENDING", "confirmation_not_pending")
            api.decide_worker_assignment_atomically(case.number, worker, item["assignment_confirmation"]["revision"], True)
    with step("roster.confirmed"):
        require_confirmed(case, read_order(case.number))


def require_confirmed(case, order):
    check_identity(case, order)
    require(set(order.get("assigned_worker_ids") or []) == case.ids, "roster_changed")
    for worker in case.workers:
        item = assignment_confirmation.application_for(order, worker["sub"]) or {}
        require(assignment_confirmation.public_status(item) == "CONFIRMED", "confirmation_missing")


def wait_for_leader(case, seconds=150):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with step("leader.poll", min(12, max(0.01, deadline - time.monotonic()))):
            order = read_order(case.number)
            require_confirmed(case, order)
            require(order["status"] == "IN_PROCESS", "wrong_order_phase")
            if order.get("crew_leader_sync_managed") and not order.get("crew_leader_sync_blocked") and str(order.get("crew_crm_leader_id")) == case.cards[0]:
                require(order.get("crew_leader_account_id") == case.workers[0]["sub"], "wrong_leader")
                require(crew_storage.protected(order), "crew_qr_disabled")
                return
        log("leader", "waiting", reason="ts_leader_pending" if not order.get("crew_leader_sync_blocked") else "ts_leader_blocked")
        time.sleep(min(10, max(0, deadline - time.monotonic())))
    log("leader", "failed", reason="ts_leader_timeout")
    raise StopCheck("ts_leader_timeout")

def mark(case, action, group):
    short, long = case.workers
    label = "arrival" if action == "check_in" else ("short_exit" if short in group else "long_exit")
    with step(label + ".check"):
        order = read_order(case.number)
        require_confirmed(case, order)
        require(order["status"] == "IN_PROCESS" and not order.get("crew_leader_sync_blocked"), "shift_not_open")
        require(order.get("crew_leader_account_id") == short["sub"], "wrong_leader")
        require(crew_storage.protected(order), "crew_qr_disabled")
        require(str(order.get("crew_crm_leader_id")) == case.cards[0] and order.get("crew_leader_sync_managed"), "ts_leader_missing")
        with feed._read_only() as conn:
            rows = [api._read_attendance_in_connection(conn, case.number, w["sub"]) for w in case.workers]
        if action == "check_in":
            require(not any(rows), "arrival_already_recorded")
            expected = case.start
        else:
            require(all(rows), "arrival_missing")
            expected_states = ["checked_in", "checked_in"] if short in group else ["completed", "checked_in"]
            require([row["status"] for row in rows] == expected_states, "wrong_exit_order")
            index = 0 if short in group else 1
            expected = api.parse_db_datetime(rows[index]["check_in_at"]) + timedelta(minutes=MINUTES[index])
        require(abs((api.utc_now() - expected).total_seconds()) < 25, "outside_time_window")
    with step(label + ".qr_start"):
        session = crew_flow.start(case.number, short, action, None)
    if long in group:
        with step(label + ".qr_member"):
            proof = crew_flow.presence(case.number, long, None, action)
            crew_flow.scan(session["session_id"], short, proof["confirmation_url"], None)
    with step(label + ".qr_group"):
        qr = crew_flow.freeze(session["session_id"], short, "https://app-api.gpmbot.ru")
        require(qr["participants"] == len(group) and qr["verifier_mode"] == "guest_code", "wrong_qr_group")
        token = qr["confirmation_url"].rsplit("/", 1)[1]
        context = api.public_attendance_confirmation_context(token=token)
        require(len(context["participants"]) == len(group) and not context["already_confirmed"], "invalid_qr")
    with step(label + ".guest_code"):
        guest = api.guest_confirm_attendance(token=token)
        receipt = api.complete_guest_attendance_by_worker(short, guest["completion_code"])
        require(receipt["pending_review"] == len(group), "wrong_review_count")
    with step(label + ".review_list"):
        pending = crew_flow.state(case.number, case.logist)["proofs"]
        require({p["worker_account_id"] for p in pending} == {w["sub"] for w in group}, "wrong_review_group")
        require(all(p["action"] == action and p["status"] == "pending_review" for p in pending), "wrong_mark")
    for index, proof in enumerate(pending, 1):
        with step(label + f".review_{index}"):
            result = crew_confirmation.review(proof["evidence_id"], case.logist, "approve",
                                              "Тест TS и GPM. Проверка двух смен без геолокации.")
            require(result["success"], "review_failed")
    with step(label + ".verify"):
        order = read_order(case.number)
        expected_status = "DONE_PENDING" if label == "long_exit" else "IN_PROCESS"
        require(order["status"] == expected_status, "wrong_shift_status")
        with feed._read_only() as conn:
            for worker in group:
                row = api._read_attendance_in_connection(conn, case.number, worker["sub"])
                require(row and row[action + "_at"], "mark_missing")


def check_hours(case, expected_status):
    with step("hours." + expected_status.lower()):
        order = read_order(case.number)
        require_confirmed(case, order)
        require(order["status"] == expected_status, "wrong_acceptance_status")
        with feed._read_only() as conn:
            for worker, minutes, expected in zip(case.workers, MINUTES, AMOUNTS):
                row = api._read_attendance_in_connection(conn, case.number, worker["sub"])
                require(row and row["status"] == "completed" and row["duration_minutes"] == minutes, "minutes_mismatch")
                require(order["worker_hours"][worker["sub"]] == minutes // 60, "hours_mismatch")
                require(api._order_amount(order, worker["sub"]) == expected, "amount_mismatch")
        return order


def check_finance(case, status):
    for label, worker, amount in zip(("short", "long"), case.workers, AMOUNTS):
        with step("finance." + status + "." + label):
            rows = [r for r in api.account_finance(worker)["transactions"] if r["order_id"] == case.number]
            require(len(rows) == 1 and rows[0]["amount"] == amount and rows[0]["status"] == status, "finance_mismatch")


def accept(case):
    done = check_hours(case, "DONE_PENDING")
    with step("ratings.preflight"):
        require(worker_ratings.workers_without_review(done) == case.ids, "already_reviewed")
    check_finance(case, "pending")
    for label, worker in zip(("short", "long"), case.workers):
        with step("rate." + label):
            result = api.review_order_worker_atomically(case.number, worker["sub"], "success", case.logist)
            require(result["review"]["result"] == "success" and not result["already_recorded"], "review_failed")
    with step("accept"):
        reviewed = read_order(case.number)
        require(not worker_ratings.workers_without_review(reviewed), "reviews_missing")
        accepted = api.patch_order_atomically(case.number, {"status": "CONVERTED"}, actor=case.logist, integration=False)
        require(accepted["status"] == "CONVERTED", "acceptance_failed")
    check_hours(case, "CONVERTED")
    check_finance(case, "available")


def load_case(number, start):
    """Use only the two verified test assignments. Never scan the worker directory."""
    with step("scope"):
        require(re.fullmatch(r"\d{3,9}/\d{2}", number) and number not in RESERVED, "fresh_number_required")
        require(start.tzinfo is not None, "timezone_required")
        require(api.is_production_environment() and api.is_postgres_enabled(), "wrong_environment")
        require(api.CRM_SYNC_INSTANCE == "https://ts.workstaffcrm.ru" and crew_storage.enabled(), "wrong_instance")
        require(str(api.get_setting(feed.LIVE_FLAG, "false")).lower() == "true", "sync_disabled")
        with feed._read_only() as conn:
            owner = api.crm_logist_ids.resolve(conn, 1)
            require(owner["crm_logist_id"] == 1, "wrong_sender")
            logist = crew_storage.one(conn, "SELECT account_id AS sub, role, username FROM gpm_app_accounts WHERE account_id=? AND role='logist' AND is_active=TRUE", (owner["account_id"],))
            require(logist, "logist_missing")
            workers, cards = [], []
            require(api.logist_admin.is_admin(1), "wrong_sender_role")
            for old_number, status in (("005/26", "CONVERTED"), ("004/26", "IN_PROCESS")):
                old = api.read_order_in_connection(conn, old_number)
                require(old and old["status"] == status and old["logist_account_id"] == logist["sub"], "wrong_reference")
                require(str(old.get("description", "")).startswith("Тест TS и GPM."), "reference_not_test")
                require(api.crm_sync_snapshot(old)["order_id"] == old_number and len(old["assigned_worker_ids"]) == 1, "reference_changed")
                worker = crew_storage.one(conn, """
                    SELECT a.account_id AS sub, a.username, a.role, l.crm_worker_id
                    FROM gpm_app_accounts a JOIN gpm_app_crm_worker_links l ON l.worker_account_id=a.account_id
                    WHERE a.account_id=? AND a.role='worker' AND a.is_active=TRUE AND l.source_instance=?
                """, (old["assigned_worker_ids"][0], api.CRM_SYNC_INSTANCE))
                require(worker and str(worker["crm_worker_id"]).isdigit(), "worker_link_missing")
                statuses = feed._verification_statuses(conn, worker["sub"])
                require(all(statuses.get(k, {}).get("status") == "verified" for k in ("identity", "npd")), "documents_unverified")
                cards.append(str(worker.pop("crm_worker_id")))
                workers.append(worker)
        return Case(number, start.astimezone(timezone.utc), logist, tuple(workers), tuple(cards))


def run_phase(case, phase):
    if phase == "inspect":
        preflight(case)
    elif phase == "assign":
        assign(case)
    elif phase == "leader":
        wait_for_leader(case)
    elif phase == "arrival":
        mark(case, "check_in", case.workers)
    elif phase in ("short_exit", "long_exit"):
        mark(case, "check_out", (case.workers[int(phase == "long_exit")],))
    elif phase == "accept":
        accept(case)
    elif phase == "verify":
        check_hours(case, "CONVERTED")
    else:
        raise StopCheck("unknown_phase")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--order", required=True)
    parser.add_argument("--start", required=True, help="ISO 8601 with offset")
    parser.add_argument("--phase", choices=PHASES, default="inspect")
    parser.add_argument("--approve-write", action="store_true")
    args = parser.parse_args()
    try:
        log("scenario", "start")
        read_only = args.phase in ("inspect", "leader", "verify")
        require(read_only or args.approve_write, "explicit_write_required")
        with bounded_database(read_only):
            case = load_case(args.order, datetime.fromisoformat(args.start))
            run_phase(case, args.phase)
        log("scenario", "ok")
    except Exception as error:
        log("scenario", "failed", reason=failure_code(error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
