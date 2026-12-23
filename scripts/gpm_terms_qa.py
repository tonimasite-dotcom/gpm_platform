#!/usr/bin/env python3
"""One-shot acceptance on the existing synthetic mobile profile and a new TS order."""
import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path("/opt/gpm/gpm_platform")
DEPLOYED_API = "d25e3f9fb39a0edd9c74f173ce994be3fc9a1039"
OWNER_CODE = "1"


def define_case(api):
    global OLD_NUMBER, ORDER_NUMBER, USERNAME, DISPLAY_NAME, CITY, ORDER_NOTE, PHONE, RECEIPT_DIRECTORY
    secret = api.get_setting("GPM_APP_API_TOKEN") or api.get_setting("CRM_API_KEY")
    api.check_token(secret)
    digest = hmac.new(secret.encode(), b"gpm-mobile-qa-20261223-v1", hashlib.sha256).hexdigest()
    key = digest[:8]
    OLD_NUMBER = "TSQA-" + key
    ORDER_NUMBER = OLD_NUMBER + "-T"
    USERNAME = f"test-{key}"
    DISPLAY_NAME = f"Тестовый исполнитель GPM {key}"
    CITY = "GPM QA " + key
    ORDER_NOTE = "Тест GPM " + key + ". Проверка условий. Без выезда и оплаты."
    PHONE = "+7000000" + str(int(digest[8:15], 16) % 10000).zfill(4)
    RECEIPT_DIRECTORY = Path("/root/gpm-test-accounts") / ("mobile-" + key)


class FixtureError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise FixtureError(message)


def checked_order(api, actor):
    order = api.get_order(ORDER_NUMBER)
    require(order is not None, "The synthetic TS order has not been published")
    require(
        str(order["id"]) == ORDER_NUMBER
        and order.get("external_order_id") == ORDER_NUMBER
        and order.get("city") == CITY
        and order.get("description") == ORDER_NOTE
        and order.get("source_instance") == api.CRM_SYNC_INSTANCE
        and order.get("source_system") == "workstaff"
        and order.get("source") in {"external", "crm"}
        and order.get("logist_account_id") == actor["sub"]
        and order.get("workers_count") == 2
        and not order.get("worker_hours") and not order.get("started_at")
        and not order.get("work_started_at") and not order.get("paid_at")
        and not order.get("moderation_parent_id")
        and not order.get("client_phone")
        and not order.get("client_email"),
        "Published order is outside the synthetic fixture",
    )
    return order


def check_other_workers(api, storage, pilot, worker_id, allowed):
    with api.db_connection() as connection:
        phones = pilot._worker_phones(connection)
        require(
            all(phone != PHONE or account == worker_id for account, phone in phones.items()),
            "The synthetic phone is already present on another GPM worker",
        )
        profiles = storage.query(connection, f"""
            SELECT a.account_id, p.data->>'city' AS city, p.data->'cities' AS cities
            FROM {api.ACCOUNTS_TABLE_NAME} a
            JOIN {api.PROFILES_TABLE_NAME} p ON p.account_id=a.account_id
            WHERE a.role='worker' AND a.is_active=TRUE
        """)
        require(
            all(str(row["account_id"]) in allowed | {worker_id} or api.normalized_city_identity(CITY)
                not in api.worker_profile_cities(row) for row in profiles),
            "Another GPM worker has the synthetic city",
        )



def mobile_worker(api, storage, pilot):
    path = RECEIPT_DIRECTORY / "receipt.json"
    require(path.resolve() == path and path.is_file(), "No original mobile receipt")
    receipt = json.loads(path.read_text())
    require(receipt.get("profile_ready") and receipt.get("order") == OLD_NUMBER, "Wrong profile receipt")
    with api.db_connection() as connection:
        account = storage.one(connection, f"""
            SELECT account_id, role, is_active FROM {api.ACCOUNTS_TABLE_NAME}
            WHERE username_normalized=?
        """, (api.normalize_username(USERNAME),))
    worker_id = str(account["account_id"]) if account else ""
    require(worker_id and receipt.get("worker_id") == worker_id and account["role"] == "worker"
            and account["is_active"], "Incorrect active mobile worker")
    check_other_workers(api, storage, pilot, worker_id, set())
    worker = {"sub": worker_id, "role": "worker", "username": USERNAME}
    profile = api.get_account_profile(worker)
    require(profile.get("display_name") == DISPLAY_NAME and api.normalized_phone_identity(profile.get("phone"))
            == PHONE[2:] and api.worker_profile_cities(profile) == {api.normalized_city_identity(CITY)},
            "Unexpected mobile profile")
    return worker


def active_devices(push, worker_id):
    directory = push._directory()
    require(directory is not None, "Push disabled")
    with push._store(directory) as store:
        devices = store.execute("SELECT * FROM worker_subscriptions WHERE worker_id=?", (worker_id,)).fetchall()
    active = [d for d in devices if push._active_session(d)]
    require(0 < len(active) <= 2, "Check mobile subscriptions")
    return len(active)


def run():
    from fastapi import BackgroundTasks, HTTPException
    from app import app_orders_api as api, assignment_confirmation, crew_storage, order_changes, order_push
    from app import crm_approved_workers_pilot as feed
    api.validate_runtime_configuration()
    define_case(api)
    require(api.is_postgres_enabled(), "Unexpected GPM database")
    with feed._read_only() as con:
        recipient = api.crm_logist_ids.resolve(con, OWNER_CODE)
    actor = {"sub": recipient["account_id"], "role": "logist", "username": "gpm-terms-qa"}
    api.require_company_logist(actor)
    worker = mobile_worker(api, crew_storage, feed)
    uid = worker["sub"]
    devices = active_devices(order_push, uid)
    print("Active test devices:", devices, flush=True)
    order = checked_order(api, actor)
    require(order["status"] == "NEW" and order["price_per_hour"] == 1
            and not order.get("assigned_worker_ids") and not order.get("applications")
            and not order.get("publication_review_hold") and not order.get("pending_moderation_id"),
            "Expected one unused synthetic order")
    initial_address = order["address"]

    def roster():
        current = checked_order(api, actor)
        require(current["status"] == "PROCESSED" and current["assigned_worker_ids"] == [uid]
                and len(current["applications"]) == 1 and order_changes.audience(current) == {uid}
                and current["applications"][0]["worker_id"] == uid
                and assignment_confirmation.public_status(current["applications"][0]) == "CONFIRMED",
                "Unexpected roster or confirmation")
        return current

    def wait_for(predicate, seconds=250):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            current = roster()
            if predicate(current):
                return current
            time.sleep(3)
        raise FixtureError("Timed out waiting for the expected TS edit")

    def verify_change(before, after):
        current = roster()
        view = api.order_for_user(current, worker)
        change = view.get("worker_order_change") or {}
        diff = {d["field"]: (d["before"], d["after"]) for d in change.get("changes", [])}
        require(not current.get("publication_review_hold") and view.get("terms_changed_at")
                and diff.get("performer_rate") == (before, after) and view.get("is_assigned_to_worker"),
                "No current review for the expected rate")
        if after == 3:
            require(diff.get("address") == (initial_address, "Тестовая точка Б"), "Missing new address")
        try:
            order_changes.require_review(current, uid)
        except HTTPException as error:
            require(error.status_code == 409, "Unexpected review error")
        else:
            raise FixtureError("Unreviewed change did not block work")
        return change["revision"]

    def accept(revision):
        api.decide_worker_terms_atomically(ORDER_NUMBER, worker, revision, True)
        current = roster()
        require(order_changes.revision(current) == revision and order_changes.notice(current, uid) is None,
                "Review was not saved")
        order_changes.require_review(current, uid)

    try:
        order = api.patch_order_atomically(ORDER_NUMBER, {"status": "PROCESSED"}, actor=actor, integration=False)
        application = api.apply_to_order_atomically(ORDER_NUMBER, worker, order_changes.revision(order))
        require(application["status"] == "PENDING", "Unexpected test application")
        decision = api.decide_order_application_atomically(ORDER_NUMBER, application["id"], "APPROVED", actor)
        api.decide_worker_assignment_atomically(ORDER_NUMBER, worker, decision[assignment_confirmation.FIELD]["revision"], True)
        require(not order_changes.notice(roster(), uid), "Unexpected initial review")
        print("Single mobile profile assigned and confirmed. Waiting for TS moderation.", flush=True)
        held = wait_for(lambda item: item.get("pending_moderation_id"))
        require(held["price_per_hour"] == 1 and held.get("publication_review_hold")
                and not order_changes.notice(held, uid), "Draft changed the original")
        draft_id = held["pending_moderation_id"]
        draft = api.get_order(draft_id)
        require(draft_id.startswith("gpm-review-") and draft["moderation_parent_id"] == ORDER_NUMBER
                and draft["price_per_hour"] == 2 and draft["address"] == initial_address,
                "Unexpected review copy")
        tasks = BackgroundTasks()
        api.patch_order_atomically(draft_id, {"status": "PROCESSED"}, actor=actor, integration=False,
                                   background_tasks=tasks)
        first = verify_change(1, 2)
        require(len(tasks.tasks) == 1 and tasks.tasks[0].func is order_push.notify_order_edit
                and tasks.tasks[0].args == (ORDER_NUMBER, first), "Wrong notification task")
        # Observe provider returns only in this short-lived process. No endpoint or payload is logged.
        sent = []
        send = order_push._send

        def measured(session, vapid, device, payload, topic):
            require(device["worker_id"] == uid and json.loads(payload)["order_id"] == ORDER_NUMBER,
                    "Unexpected notification target")
            send(session, vapid, device, payload, topic)
            sent.append(True)

        order_push._send = measured
        try:
            asyncio.run(tasks())
        finally:
            order_push._send = send
        print("Moderation approved. Provider accepted:", len(sent), flush=True)
        require(len(sent) == devices, "Check mobile provider acceptance")
        accept(first)
        print("First change accepted. Waiting for scheduled TS sync.", flush=True)
        wait_for(lambda item: item["price_per_hour"] == 3)
        second = verify_change(2, 3)
        require(first != second and active_devices(order_push, uid) == devices, "Unexpected version or subscriptions")
        try:
            api.decide_worker_terms_atomically(ORDER_NUMBER, worker, first, True)
        except HTTPException as error:
            require(error.status_code == 409, "Wrong stale response")
        else:
            raise FixtureError("Stale consent succeeded")
        time.sleep(25)
        require(verify_change(2, 3) == second, "Repeated exchange changed pending review")
        accept(second)
        print("Automatic sync changed rate and address. Stale consent rejected. Both reviews saved.", flush=True)
        time.sleep(70)
        repeated = roster()
        require(order_changes.revision(repeated) == second and not order_changes.notice(repeated, uid)
                and repeated["price_per_hour"] == 3 and repeated["address"] == "Тестовая точка Б",
                "Repeated sync lost consent or changed terms")
        print("Repeat preserved version, consent and assignment.", flush=True)
    finally:
        # Keep the audit trail without an additional cancellation push, completion or payment.
        current = checked_order(api, actor)
        require(order_changes.audience(current) <= {uid} and all(
            item.get("worker_id") == uid for item in current.get("applications") or []
        ), "Unrelated person on test order")
        if current.get("pending_moderation_id"):
            draft = api.get_order(current["pending_moderation_id"])
            require(draft.get("moderation_parent_id") == ORDER_NUMBER, "Wrong parent at cleanup")
            api.patch_order_atomically(draft["id"], {"status": "JUNK"}, actor=actor, integration=False)
        if current["status"] in {"NEW", "PROCESSED", "IN_PROCESS"}:
            api.patch_order_atomically(ORDER_NUMBER, {"status": "JUNK"}, actor=actor, integration=False)
        require(checked_order(api, actor)["status"] == "JUNK", "Synthetic order still active")
        print("Only the synthetic order removed from active GPM orders.", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        require(
            Path.cwd().resolve() == ROOT
            and os.getenv("GPM_APP_ENV") == "production"
            and subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == DEPLOYED_API,
            "Unexpected deployed GPM API scope",
        )
        sys.path.insert(0, str(ROOT))
        run()
    except FixtureError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    except Exception as error:
        status = getattr(error, "status_code", None)
        print(f"Acceptance stopped ({type(error).__name__}, status={status})", file=sys.stderr)
        raise SystemExit(1)
