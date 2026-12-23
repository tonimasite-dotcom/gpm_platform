#!/usr/bin/env python3
"""Prepare one synthetic worker for a two-device test on one dedicated TS order."""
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


def define_case(api):
    global ORDER_NUMBER, USERNAME, DISPLAY_NAME, CITY, ORDER_NOTE, PHONE, RECEIPT_DIRECTORY
    secret = api.get_setting("GPM_APP_API_TOKEN") or api.get_setting("CRM_API_KEY")
    api.check_token(secret)
    digest = hmac.new(secret.encode(), b"gpm-mobile-qa-20261223-v1", hashlib.sha256).hexdigest()
    key = digest[:8]
    ORDER_NUMBER = "TSQA-" + key
    USERNAME = f"test-{key}"
    DISPLAY_NAME = f"Тестовый исполнитель GPM {key}"
    CITY = "GPM QA " + key
    ORDER_NOTE = "Тест GPM " + key + ". Два телефона. Без выезда и оплаты."
    PHONE = "+7000000" + str(int(digest[8:15], 16) % 10000).zfill(4)
    RECEIPT_DIRECTORY = Path("/root/gpm-test-accounts") / ("mobile-" + key)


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
        alphabet = "abcdefghijkmnpqrstuvwxyz23456789"
        password = "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4))
        seal_for_owner(password)
        invite = api.create_account_invitation(USERNAME, "worker", created_by="gpm-mobile-fixture")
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


def seal_for_owner(password):
    # The unencrypted value stays on the GPM server until the owner opens it locally.
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    recipient = base64.b64decode(os.environ["MOBILE_RECIPIENT"], validate=True)
    require(hashlib.sha256(recipient).hexdigest() == "975e820dcef6fa0ff245c81b7a5636a01ad721125416b6c79b4c857f684f4559",
            "Unexpected recipient")
    key = serialization.load_der_public_key(recipient)
    require(isinstance(key, rsa.RSAPublicKey) and key.key_size == 3072, "Unsupported recipient")
    payload = json.dumps(dict(username=USERNAME, password=password, order=ORDER_NUMBER)).encode()
    sealed = key.encrypt(payload, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                              algorithm=hashes.SHA256(), label=None))
    with (RECEIPT_DIRECTORY / "sealed.bin").open("xb") as file:
        file.write(sealed)


def run():
    from app import app_orders_api as api, assignment_confirmation, crew_storage as storage
    from app import crm_approved_workers_pilot as feed
    from app import crew_flow, order_push
    api.validate_runtime_configuration()
    define_case(api)
    require(api.is_postgres_enabled() and storage.enabled() and order_push._directory() is not None,
            "Expected PostgreSQL, crew features and push")
    with feed._read_only() as con:
        recipient = api.crm_logist_ids.resolve(con, OWNER_CODE)
    actor = {"sub": recipient["account_id"], "role": "logist", "username": "gpm-mobile-fixture"}
    api.require_company_logist(actor)
    order = checked_order(api, actor)
    require(not RECEIPT_DIRECTORY.parent.is_symlink() and not RECEIPT_DIRECTORY.is_symlink(),
            "Invalid private path")
    RECEIPT_DIRECTORY.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = RECEIPT_DIRECTORY / "receipt.json"
    data = json.loads(path.read_text()) if path.exists() else {"order": ORDER_NUMBER}
    require(data.get("order") == ORDER_NUMBER, "Unexpected receipt")
    require(order.get("status") in {"NEW", "PROCESSED"} and
            not order.get("crew_crm_leader_id") and not order.get("assigned_worker_ids")
            and not order.get("applications"), "Expected an unused mobile order")
    worker = prepare_worker(api, storage, feed, path, data, set())
    require((RECEIPT_DIRECTORY / "sealed.bin").stat().st_size == 384, "Missing sealed delivery")
    check_other_workers(api, storage, feed, worker["sub"], set())
    # No identity documents, credential exports in logs, messages or other workers.
    if checked_order(api, actor)["status"] == "NEW":
        order = api.patch_order_atomically(ORDER_NUMBER, {"status": "PROCESSED"},
                                           actor=actor, integration=False)
    require(api.worker_can_discover_order(order, api.get_account_profile(worker)),
            "Test profile does not match test order")
    response = api.apply_to_order_atomically(ORDER_NUMBER, worker, api.order_changes.revision(order))
    active = checked_order(api, actor)
    require(len(active.get("applications", [])) == 1 and not active.get("assigned_worker_ids")
            and response["status"] == "PENDING", "Unexpected roster before approval")
    decision = api.decide_order_application_atomically(ORDER_NUMBER, response["id"], "APPROVED", actor)
    require(assignment_confirmation.public_status(decision) == "PENDING", "Expected phone confirmation")
    print("Approved only the synthetic member. Waiting for the regular TS leader sync.", flush=True)
    for _ in range(44):
        current = checked_order(api, actor)
        require(current["assigned_worker_ids"] == [worker["sub"]] and len(current["applications"]) == 1
                and current["status"] == "IN_PROCESS", "Incorrect assignment")
        if storage.protected(current) and not current.get("crew_leader_sync_blocked"):
            break
        time.sleep(4)
    state = crew_flow.state(ORDER_NUMBER, worker)
    peer = str(current.get("crew_crm_leader_id") or "")
    require(peer.isdigit() and hashlib.sha256((ORDER_NUMBER + "/" + peer).encode()).hexdigest() == PEER_HASH
            and current.get("crew_leader_account_id") == worker["sub"]
            and current.get("crew_leader_sync_managed") and state.get("enabled")
            and state.get("is_leader") and state.get("mode") == "solo" and not state.get("paused"),
            "TS did not confirm the expected solo profile")
    data.update(solo=True, pending=True)
    write_receipt(path, data)
    print("One matching TS order, one mobile profile, solo QR ready. No notification sent.")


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
    finally:
        if "RECEIPT_DIRECTORY" in globals():
            f = RECEIPT_DIRECTORY / "sealed.bin"
            if not f.parent.is_symlink() and not f.is_symlink() and f.is_file() and f.stat().st_size == 384:
                print("SEALED=" + base64.b64encode(f.read_bytes()).decode(), flush=True)
