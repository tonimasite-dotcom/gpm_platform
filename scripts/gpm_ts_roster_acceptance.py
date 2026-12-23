#!/usr/bin/env python3
"""Exercise two synthetic GPM workers and one matching order published from TS."""
import base64
import hashlib
import hmac
import time
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT = Path("/opt/gpm/gpm_platform")
DEPLOYED_API = "46fe4226511d739cad6fc8701655f74e979e272b"
OWNER_CODE = "1"
PEER_HASH = os.environ["TEST_PEER_HASH"]


def define_case(api, index):
    global ORDER_NUMBER, USERNAME, DISPLAY_NAME, CITY, ORDER_NOTE, PHONE, RECEIPT_DIRECTORY
    secret = api.get_setting("GPM_APP_API_TOKEN") or api.get_setting("CRM_API_KEY")
    api.check_token(secret)
    digest = hmac.new(secret.encode(), b"gpm-ts-roster-20261223-v1", hashlib.sha256).hexdigest()
    key = digest[:8]
    ORDER_NUMBER = "TSQA-" + key
    USERNAME = f"gpm-ts-qa-{key}-{index+1}"
    DISPLAY_NAME = f"Тестовый исполнитель GPM–TS {key} {index+1}"
    CITY = "GPM QA " + key
    ORDER_NOTE = "Тест GPM–TS " + key + ". Два исполнителя."
    PHONE = "+7000000" + str(int(digest[8+index*7:15+index*7], 16) % 10000).zfill(4)
    RECEIPT_DIRECTORY = Path("/root/gpm-test-accounts") / ("roster-" + key)


class FixtureError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise FixtureError(message)


def write_receipt(path, data):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, sort_keys=True)
            stream.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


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
        and not order.get("publication_review_hold")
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


def prepare_worker(api, storage, pilot, receipt_path, receipt, allowed):
    with api.db_connection() as connection:
        account = storage.one(connection, f"""
            SELECT account_id, role, is_active FROM {api.ACCOUNTS_TABLE_NAME}
            WHERE username_normalized=?
        """, (api.normalize_username(USERNAME),))
    worker_id = str(account["account_id"]) if account else ""
    if account is not None:
        require(
            receipt.get("worker_id") == worker_id
            and account["role"] == "worker"
            and account["is_active"],
            "An existing account does not belong to this acceptance run",
        )
    else:
        require(not receipt.get("worker_id"), "The recorded test account disappeared")
    check_other_workers(api, storage, pilot, worker_id, allowed)

    if account is None:
        password = secrets.token_urlsafe(25)
        invite = api.create_account_invitation(USERNAME, "worker", created_by="gpm-ts-roster-check")
        created = api.redeem_account_invitation(
            invite["token"], password, expected_role="worker", nationality=True
        )
        worker_id = str(created["account_id"])
        receipt["worker_id"] = worker_id
        write_receipt(receipt_path, receipt)
        session = api.check_app_credentials(USERNAME, password)
        api.revoke_session(
            {"sub": worker_id, "username": USERNAME, "role": "worker", "sid": session["session_id"]}
        )
        require(session["account_id"] == worker_id, "Login resolved a different worker")
    worker = {"sub": worker_id, "role": "worker", "username": USERNAME}
    profile = api.get_account_profile(worker)
    if not receipt.get("profile_ready"):
        profile = api.update_account_profile(worker, {
            "display_name": DISPLAY_NAME,
            "cities": [CITY],
            "phone": PHONE,
        })
        receipt["profile_ready"] = True
        write_receipt(receipt_path, receipt)
    require(
        profile.get("display_name") == DISPLAY_NAME
        and api.normalized_phone_identity(profile.get("phone")) == PHONE[2:]
        and api.worker_profile_cities(profile) == {api.normalized_city_identity(CITY)},
        "Test profile does not match the recorded fixture",
    )
    return worker


def verification_payload(kind):
    if kind == "npd":
        return {"data": {"inn": "000000000000"}}
    # A one-pixel PNG makes the upload path exercise a plain labeled fixture.
    image = base64.b64encode(bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
        "0000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082"
    )).decode("ascii")
    return {
        "data": {
            "full_name": DISPLAY_NAME,
            "passport_series": "0000",
            "passport_number": "000000",
            "issued_at": "01.01.2020",
            "department_code": "000-000",
            "issued_by": "Синтетические данные приемки GPM и TS",
        },
        "attachment": {"filename": USERNAME + ".png", "media_type": "image/png", "base64": image},
    }


def review_test_documents(api, actor, worker):
    for kind in ("identity", "npd"):
        current = api.latest_worker_verifications(worker["sub"]).get(kind)
        if current is None:
            current = api.submit_worker_verification(worker, kind, verification_payload(kind))
        if current["status"] == "pending":
            current = api.review_worker_verification(actor, current["submission_id"], {"status": "verified"})
        require(current["status"] == "verified", "A test verification could not be approved")
    return api.latest_worker_verifications(worker["sub"])


def inspect_eligibility(api, storage, feed):
    # Read-only. No contact data, names, document contents or identifiers in the result.
    from collections import Counter
    from app.phone_numbers import normalize_russian_phone
    with feed._read_only() as con:
        phones = feed._worker_phones(con)
        counts = Counter(phones.values())
        accounts = storage.query(con, f"""
            SELECT a.account_id FROM {api.ACCOUNTS_TABLE_NAME} a
            JOIN {api.PROFILES_TABLE_NAME} p ON p.account_id=a.account_id
            WHERE a.role='worker' AND a.is_active=TRUE
            AND lower(a.username || ' ' || coalesce(p.data->>'display_name',''))
                !~ '(synthetic|demo|test|qa-|тест|демо|проверка|пример)'
        """)
        status = "no_candidate"
        for a in accounts:
            wid = str(a["account_id"])
            try:
                phone = normalize_russian_phone(phones.get(wid))
            except ValueError:
                continue
            if phone.startswith("+7000") or counts[phone] != 1:
                continue
            status = "no_verified_candidate"
            if feed._verification_statuses(con, wid).get("identity", {}).get("status") == "verified":
                status = "reviewed_candidate"
                break
        print("Read-only profile preflight:", status, flush=True)


def run():
    from app import app_orders_api as api, assignment_confirmation, crew_storage as storage
    from app import crm_approved_workers_pilot as feed
    api.validate_runtime_configuration()
    define_case(api, 0)
    require(api.is_postgres_enabled() and storage.enabled(), "Unexpected GPM database or feature flag")
    with feed._read_only() as con:
        recipient = api.crm_logist_ids.resolve(con, OWNER_CODE)
    actor = {"sub": recipient["account_id"], "role": "logist", "username": "gpm-ts-roster-check"}
    api.require_company_logist(actor)
    order = checked_order(api, actor)
    require(order.get("status") == "NEW" and not order.get("applications")
            and not order.get("assigned_worker_ids"), "Expected an unused synthetic order")
    request = dict(operation=feed.LIVE_OPERATION, source_instance=api.CRM_SYNC_INSTANCE,
                   sender_crm_id=OWNER_CODE)
    feed.live_snapshot(ORDER_NUMBER, request)
    inspect_eligibility(api, storage, feed)
    require(not RECEIPT_DIRECTORY.parent.is_symlink() and not RECEIPT_DIRECTORY.is_symlink(),
            "Invalid private path")
    RECEIPT_DIRECTORY.mkdir(parents=True, mode=0o700, exist_ok=False)
    members = []
    for index in range(2):
        define_case(api, index)
        path = RECEIPT_DIRECTORY / f"worker-{index}.json"
        data = {"order": ORDER_NUMBER}
        worker = prepare_worker(api, storage, feed, path, data, {w["sub"] for w in members})
        verification = review_test_documents(api, actor, worker)
        require(all(verification[k]["status"] == "verified" for k in ("identity", "npd")),
                "Synthetic status check failed")
        members.append(worker)
    ids = {w["sub"] for w in members}
    require(len(ids) == 2, "Two different accounts required")
    check_other_workers(api, storage, feed, members[1]["sub"], ids)
    require(checked_order(api, actor)["status"] == "NEW", "Order changed before moderation")
    order = api.patch_order_atomically(ORDER_NUMBER, {"status": "PROCESSED"}, actor=actor, integration=False)
    applications = []
    for worker in members:
        require(api.worker_can_discover_order(order, api.get_account_profile(worker)),
                "Synthetic worker cannot access the test city")
        application = api.apply_to_order_atomically(ORDER_NUMBER, worker, api.order_changes.revision(order))
        require(application["status"] == "PENDING", "Expected a new response")
        applications.append(application["id"])
    initial = feed.live_snapshot(ORDER_NUMBER, request)
    require(initial["eligible"] and not initial["rows"] and initial["deferred_count"] == 0,
            "An unapproved response was included in the feed")
    decisions = []
    for application in applications:
        result = api.decide_order_application_atomically(ORDER_NUMBER, application, "APPROVED", actor)
        require(result["status"] == "APPROVED" and assignment_confirmation.public_status(result) == "PENDING",
                "Expected pending worker confirmation")
        decisions.append(result["assignment_confirmation"]["revision"])
    require(len(set(decisions)) == 2, "Duplicate revisions")
    require(set(checked_order(api, actor)["assigned_worker_ids"]) == ids, "Unexpected composition")
    print("Both synthetic approvals confirmed, awaiting normal TS exchange", flush=True)
    for _ in range(48):
        active = feed.live_snapshot(ORDER_NUMBER, request)
        if active["eligible"] and active["deferred_count"] == 0 and len(active["rows"]) == 2:
            break
        time.sleep(5)
    else:
        raise FixtureError("TS has not confirmed both automatic matches")
    with feed._read_only() as con:
        peers = [str(storage.one(con, f"""
            SELECT crm_worker_id FROM {storage.LINKS}
            WHERE source_instance=? AND worker_account_id=?
        """, (api.CRM_SYNC_INSTANCE, w["sub"]))["crm_worker_id"]) for w in members]
    require(hashlib.sha256((ORDER_NUMBER + "/" + "/".join(peers)).encode()).hexdigest() == PEER_HASH,
            "Unexpected peer mapping")
    require(all(row["verifications"][k]["status"] == "verified" for row in active["rows"]
                for k in ("identity","npd")), "Synthetic checks missing")
    receipt = RECEIPT_DIRECTORY / "accepted.json"
    write_receipt(receipt, dict(order=ORDER_NUMBER, peers=peers, revisions=decisions))
    print("Both automatic matches confirmed. Waiting for two normal cycles", flush=True)
    time.sleep(165)
    current = checked_order(api, actor)
    require(set(current["assigned_worker_ids"]) == ids and len(current["applications"]) == 2
            and feed.live_snapshot(ORDER_NUMBER, request) == active, "Unexpected change during replay")
    for idx, w in enumerate(members):
        item = assignment_confirmation.application_for(current, w["sub"])
        require(item["id"] == applications[idx] and item["status"] == "APPROVED"
                and item["assignment_confirmation"]["revision"] == decisions[idx]
                and assignment_confirmation.public_status(item) == "PENDING", "Changed response")
    api.decide_worker_assignment_atomically(ORDER_NUMBER, members[0], decisions[0], accepted=False)
    after = checked_order(api, actor)
    require(after["assigned_worker_ids"] == [members[1]["sub"]] and after["status"] == "PROCESSED",
            "The other worker did not stay assigned")
    remaining = feed.live_snapshot(ORDER_NUMBER, request)
    require([r["crm_worker_id"] for r in remaining["rows"]] == [peers[1]], "Unexpected remaining member")
    write_receipt(receipt, dict(order=ORDER_NUMBER, peers=peers, revisions=decisions, declined=0, remaining=1))
    print("One synthetic refusal confirmed. The other member remains assigned. No messages requested", flush=True)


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
