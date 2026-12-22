#!/usr/bin/env python3
"""Exercise one synthetic GPM worker and one matching order published from TS."""
import base64
import fcntl
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT = Path("/opt/gpm/gpm_platform")
DEPLOYED_API = "9788f5ef48ee6d940847fe5f5b1c4258ba8c5b47"
ORDER_NUMBER = "TSQA-19af8c47"
OWNER_CODE = "1"
USERNAME = "gpm-ts-qa-19af8c47"
DISPLAY_NAME = "Тестовый исполнитель GPM–TS 19af8c47"
CITY = "GPM QA 19af8c47"
ORDER_NOTE = "Тест GPM–TS 19af8c47. Проверка обмена."
PHONE = "+70000008337"
RECEIPT_DIRECTORY = Path("/root/gpm-test-accounts") / USERNAME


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
        and order.get("workers_count") == 1
        and not order.get("publication_review_hold")
        and not order.get("moderation_parent_id")
        and not order.get("client_phone")
        and not order.get("client_email"),
        "Published order is outside the synthetic fixture",
    )
    return order


def check_other_workers(api, storage, pilot, worker_id):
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
            all(str(row["account_id"]) == worker_id or api.normalized_city_identity(CITY)
                not in api.worker_profile_cities(row) for row in profiles),
            "Another GPM worker has the synthetic city",
        )


def prepare_worker(api, storage, pilot, receipt_path, receipt):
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
    check_other_workers(api, storage, pilot, worker_id)

    if account is None:
        password = secrets.token_urlsafe(25)
        invite = api.create_account_invitation(USERNAME, "worker", created_by="gpm-ts-acceptance")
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


def run():
    from app import app_orders_api as api, assignment_confirmation, crew_storage, crm_approved_workers_pilot

    api.validate_runtime_configuration()
    require(api.is_postgres_enabled(), "Production PostgreSQL was not confirmed")
    require(crew_storage.enabled(), "The existing TS worker link operation is disabled")

    with api.db_connection() as connection:
        recipient = api.crm_logist_ids.resolve(connection, OWNER_CODE)
    actor = {"sub": recipient["account_id"], "role": "logist", "username": "gpm-ts-acceptance"}
    api.require_company_logist(actor)
    order = checked_order(api, actor)
    require(
        order.get("status") in {"NEW", "PROCESSED", "IN_PROCESS"},
        "The synthetic order is no longer available for acceptance",
    )
    request = {
        "operation": "approved_workers_sync",
        "source_instance": api.CRM_SYNC_INSTANCE,
        "sender_crm_id": OWNER_CODE,
    }
    crm_approved_workers_pilot.live_snapshot(ORDER_NUMBER, request)

    require(
        not RECEIPT_DIRECTORY.parent.is_symlink() and not RECEIPT_DIRECTORY.is_symlink(),
        "Private receipt directory has an unexpected path",
    )
    RECEIPT_DIRECTORY.mkdir(parents=True, mode=0o700, exist_ok=True)
    receipt_path = RECEIPT_DIRECTORY / "ts-acceptance.json"
    lock_path = RECEIPT_DIRECTORY / "ts-acceptance.lock"
    require(not lock_path.is_symlink() and not receipt_path.is_symlink(), "Unexpected receipt file")
    with lock_path.open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.exists() else {}
        require(receipt.get("order", ORDER_NUMBER) == ORDER_NUMBER, "Receipt belongs to another order")
        receipt["order"] = ORDER_NUMBER
        known_worker_id = receipt.get("worker_id")
        require(
            all(isinstance(item, dict) and item.get("worker_id") == known_worker_id
                for item in order.get("applications", []))
            and all(worker_id == known_worker_id for worker_id in order.get("assigned_worker_ids", [])),
            "The test order contains another worker",
        )
        print("Synthetic order and corporate owner verified", flush=True)
        worker = prepare_worker(api, crew_storage, crm_approved_workers_pilot, receipt_path, receipt)
        print("Synthetic worker profile and exclusive city verified", flush=True)

        order = checked_order(api, actor)
        if order["status"] == "NEW":
            order = api.patch_order_atomically(
                ORDER_NUMBER, {"status": "PROCESSED"}, actor=actor, integration=False
            )
        if order["status"] == "PROCESSED":
            require(
                api.worker_can_discover_order(order, api.get_account_profile(worker)),
                "The test worker cannot access the order",
            )
        application = assignment_confirmation.application_for(order, worker["sub"])
        if application is None:
            application = api.apply_to_order_atomically(
                ORDER_NUMBER, worker, api.order_changes.revision(order)
            )
        if application["status"] == "PENDING":
            before = crm_approved_workers_pilot.live_snapshot(ORDER_NUMBER, request)
            require(
                before["eligible"] and before["rows"] == [] and before["deferred_count"] == 0,
                "The pending application appeared in the assignment feed",
            )
            receipt["pending_excluded"] = True
            write_receipt(receipt_path, receipt)
            application = api.decide_order_application_atomically(
                ORDER_NUMBER, application["id"], "APPROVED", actor
            )
        require(receipt.get("pending_excluded"), "No pre-approval observation was recorded")
        require(
            application["status"] == "APPROVED"
            and assignment_confirmation.public_status(application) == "PENDING"
            and checked_order(api, actor).get("assigned_worker_ids") == [worker["sub"]],
            "Approval did not create exactly one awaiting-confirmation assignment",
        )
        print("Normal approval added one worker before the worker confirmed", flush=True)

        verification = review_test_documents(api, actor, worker)
        result = {
            "order": ORDER_NUMBER,
            "approved": True,
            "excluded_before_approval": True,
            "worker_confirmation": "PENDING",
            "passport": verification["identity"]["status"],
            "npd": verification["npd"]["status"],
        }
        receipt["result"] = result
        write_receipt(receipt_path, receipt)
        print(json.dumps(result, sort_keys=True), flush=True)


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
