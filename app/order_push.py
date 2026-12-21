"""Web Push for worker order changes and company document reviewers."""

import asyncio
import base64
from contextlib import closing, contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Header, HTTPException, Request, Response
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
import requests

from app import crew_storage, crm_logist_ids, order_changes


PRODUCTION_STATE = Path("/opt/gpm/order-push")
DB_NAME = "subscriptions.sqlite3"
KEY_NAME = "vapid.pem"
PUSH_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
PUSH_HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com")
LOG = logging.getLogger(__name__)


@contextmanager
def _store(directory):
    with closing(sqlite3.connect(directory / DB_NAME, timeout=5)) as connection, connection:
        connection.row_factory = sqlite3.Row
        yield connection


def prepare(directory):
    """Prepare the private store as the GPM API runtime user, without replacing its signing key."""
    if directory.resolve() != directory or not directory.is_dir():
        raise RuntimeError("Unexpected order push state directory")
    key_path = directory / KEY_NAME
    db_path = directory / DB_NAME
    if key_path.is_symlink() or db_path.is_symlink():
        raise RuntimeError("Unexpected order push state file")
    if not key_path.exists():
        private = ec.generate_private_key(ec.SECP256R1())
        pem = private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        with NamedTemporaryFile(dir=directory, delete=False) as pending:
            temporary_path = Path(pending.name)
            pending.write(pem)
        try:
            os.link(temporary_path, key_path)
        except FileExistsError:
            pass
        finally:
            temporary_path.unlink()
    _public_key(directory)
    with _store(directory) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS worker_subscriptions (
                session_id TEXT PRIMARY KEY,
                worker_id TEXT NOT NULL,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS worker_subscriptions_by_worker
            ON worker_subscriptions(worker_id)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS verification_logist_subscriptions (
                session_id TEXT PRIMARY KEY,
                logist_id TEXT NOT NULL,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL
            )
        """)
    db_path.chmod(0o600)


def _directory():
    if not crew_storage.api().is_production_environment():
        return None
    if not all((PRODUCTION_STATE / name).is_file() for name in (DB_NAME, KEY_NAME)):
        return None
    return PRODUCTION_STATE


def _public_key(directory):
    key = Vapid.from_file(str(directory / KEY_NAME))
    raw = key.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    )
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _endpoint(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        raise ValueError("Invalid push endpoint")
    if not value.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in value):
        raise ValueError("Invalid push endpoint")
    url = urlsplit(value)
    host = url.hostname or ""
    if (
        url.scheme != "https"
        or url.netloc.lower() not in {host, f"{host}:443"}
        or not url.path.startswith("/")
        or url.fragment
        or not (host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES))
    ):
        raise ValueError("Unsupported push service")
    return value


def _key_bytes(value, expected_length):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,90}={0,2}", value):
        raise ValueError("Invalid push key")
    unpadded = value.rstrip("=")
    raw = base64.urlsafe_b64decode(unpadded + "=" * (-len(unpadded) % 4))
    if len(raw) != expected_length:
        raise ValueError("Invalid push key")
    return raw


def _subscription(payload):
    if not isinstance(payload, dict) or set(payload) != {"endpoint", "keys"}:
        raise ValueError("Invalid push subscription")
    endpoint = _endpoint(payload["endpoint"])
    keys = payload["keys"]
    if not isinstance(keys, dict) or set(keys) != {"p256dh", "auth"}:
        raise ValueError("Invalid push keys")
    public_key = _key_bytes(keys["p256dh"], 65)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
    _key_bytes(keys["auth"], 16)
    return endpoint, keys["p256dh"], keys["auth"]


def _subscription_target(verification=False):
    return (
        ("verification_logist_subscriptions", "logist_id")
        if verification else ("worker_subscriptions", "worker_id")
    )


def _subscribed(directory, user, *, verification=False):
    table, account = _subscription_target(verification)
    with _store(directory) as connection:
        return connection.execute(
            f"SELECT 1 FROM {table} WHERE session_id=? AND {account}=?",
            (user["sid"], user["sub"]),
        ).fetchone() is not None


def _subscribe(directory, user, payload, *, verification=False):
    try:
        endpoint, p256dh, auth = _subscription(payload)
    except ValueError as error:
        raise HTTPException(422, "Не удалось зарегистрировать уведомления на этом устройстве") from error
    table, account = _subscription_target(verification)
    other_table, _ = _subscription_target(not verification)
    with _store(directory) as connection:
        # A browser endpoint belongs to exactly one current account/session.
        connection.execute(f"DELETE FROM {other_table} WHERE endpoint=?", (endpoint,))
        connection.execute(
            f"DELETE FROM {table} WHERE endpoint=? AND session_id<>?",
            (endpoint, user["sid"]),
        )
        connection.execute(f"""
            INSERT INTO {table}(session_id, {account}, endpoint, p256dh, auth)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET {account}=excluded.{account},
                endpoint=excluded.endpoint, p256dh=excluded.p256dh, auth=excluded.auth
        """, (user["sid"], user["sub"], endpoint, p256dh, auth))


def _unsubscribe(directory, user, *, verification=False):
    table, account = _subscription_target(verification)
    with _store(directory) as connection:
        connection.execute(
            f"DELETE FROM {table} WHERE session_id=? AND {account}=?",
            (user["sid"], user["sub"]),
        )


def _active_session(row):
    api = crew_storage.api()
    with api.db_connection() as connection:
        session = crew_storage.one(connection, f"""
            SELECT s.expires_at FROM {api.SESSIONS_TABLE_NAME} s
            JOIN {api.ACCOUNTS_TABLE_NAME} a ON a.account_id=s.account_id
            WHERE s.session_id=? AND a.account_id=? AND a.is_active=TRUE
                AND a.role='worker' AND s.revoked_at IS NULL
                AND a.token_version=s.token_version
        """, (row["session_id"], row["worker_id"]))
    expires_at = api.parse_db_datetime(session["expires_at"]) if session else None
    return expires_at is not None and expires_at > api.utc_now()


def _active_verification_logist_session(row):
    api = crew_storage.api()
    with api.db_connection() as connection:
        session = crew_storage.one(connection, f"""
            SELECT s.expires_at FROM {api.SESSIONS_TABLE_NAME} s
            JOIN {api.ACCOUNTS_TABLE_NAME} a ON a.account_id=s.account_id
            JOIN {crm_logist_ids.MEMBERS} c ON c.account_id=a.account_id
            WHERE s.session_id=? AND a.account_id=? AND a.is_active=TRUE
                AND a.role='logist' AND c.enabled=TRUE AND s.revoked_at IS NULL
                AND a.token_version=s.token_version
        """, (row["session_id"], row["logist_id"]))
    expires_at = api.parse_db_datetime(session["expires_at"]) if session else None
    return expires_at is not None and expires_at > api.utc_now()


def _remove_invalid(directory, row, *, verification=False):
    table, _ = _subscription_target(verification)
    with _store(directory) as connection:
        connection.execute(f"""
            DELETE FROM {table}
            WHERE session_id=? AND endpoint=? AND p256dh=? AND auth=?
        """, (row["session_id"], row["endpoint"], row["p256dh"], row["auth"]))


def _send(session, vapid, row, payload, topic):
    webpush(
        subscription_info={
            "endpoint": _endpoint(row["endpoint"]),
            "keys": {"p256dh": row["p256dh"], "auth": row["auth"]},
        },
        data=payload,
        vapid_private_key=vapid,
        vapid_claims={"sub": "https://app.gpmbot.ru"},
        headers={"Topic": topic},
        content_encoding="aes128gcm",
        ttl=21600,
        timeout=4,
        requests_session=session,
    )


def notify_order_edit(order_id, revision):
    """Send only for the committed revision, to devices with active worker sessions."""
    try:
        directory = _directory()
        if directory is None:
            return
        order = crew_storage.api().get_order(order_id)
        if not order or order_changes.revision(order) != revision:
            return
        recipients = [
            worker_id for worker_id in order_changes.audience(order)
            if order_changes.notice(order, worker_id)
        ]
        if not recipients:
            return
        with _store(directory) as connection:
            devices = connection.execute(
                "SELECT * FROM worker_subscriptions WHERE worker_id IN (" +
                ",".join("?" for _ in recipients) + ")", recipients,
            ).fetchall()
        if not devices:
            return
        payload = json.dumps({
            "kind": "order_change",
            "order_id": order_id,
            "order_number": str(order.get("external_order_id") or order_id)[:80],
        }, ensure_ascii=False)
        topic = hashlib.sha256(order_id.encode()).hexdigest()[:32]
        vapid = Vapid.from_file(str(directory / KEY_NAME))
        with requests.Session() as session:
            session.trust_env = False
            session.max_redirects = 0
            for device in devices:
                if not _active_session(device):
                    _remove_invalid(directory, device)
                    continue
                try:
                    _send(session, vapid, device, payload, topic)
                except WebPushException as error:
                    if error.response is not None and error.response.status_code in {404, 410}:
                        _remove_invalid(directory, device)
                    else:
                        LOG.warning("Order push provider did not accept a notification")
                except (requests.RequestException, ValueError):
                    LOG.warning("Order push delivery failed")
    except Exception as error:
        LOG.warning("Order push task failed (%s)", type(error).__name__)


def _pending_identity(submission_id):
    api = crew_storage.api()
    with api.db_connection() as connection:
        return crew_storage.one(connection, f"""
            SELECT submission_id FROM {api.WORKER_VERIFICATIONS_TABLE_NAME}
            WHERE submission_id=? AND verification_type='identity' AND status='pending'
        """, (submission_id,)) is not None


def notify_verification_submitted(submission_id):
    """Generic notification after a committed passport submission.

    No worker identifiers, names, document data, or attachment references leave
    the authenticated reviewer queue. Recheck active company membership on send.
    """
    try:
        directory = _directory()
        if directory is None or not _pending_identity(submission_id):
            return
        with _store(directory) as connection:
            devices = connection.execute(
                "SELECT * FROM verification_logist_subscriptions"
            ).fetchall()
        if not devices:
            return
        payload = json.dumps({"kind": "verification_queue"}, ensure_ascii=False)
        vapid = Vapid.from_file(str(directory / KEY_NAME))
        with requests.Session() as session:
            session.trust_env = False
            session.max_redirects = 0
            for device in devices:
                if not _active_verification_logist_session(device):
                    _remove_invalid(directory, device, verification=True)
                    continue
                try:
                    _send(session, vapid, device, payload, "gpm-verification-queue")
                except WebPushException as error:
                    if error.response is not None and error.response.status_code in {404, 410}:
                        _remove_invalid(directory, device, verification=True)
                    else:
                        LOG.warning("Verification push provider did not accept a notification")
                except (requests.RequestException, ValueError):
                    LOG.warning("Verification push delivery failed")
    except Exception as error:
        LOG.warning("Verification push task failed (%s)", type(error).__name__)


async def _verification_logist(authorization, response):
    api = crew_storage.api()
    response.headers["Cache-Control"] = "no-store"
    user = await api.authenticated_user(authorization)
    await asyncio.to_thread(api.require_company_logist, user)
    return user


async def _worker(authorization, response):
    api = crew_storage.api()
    response.headers["Cache-Control"] = "no-store"
    user = await api.authenticated_user(authorization)
    api.require_role(user, "worker")
    return user


def register(app):
    @app.get("/app-api/me/order-push")
    async def order_push_settings(response: Response, authorization: str | None = Header(default=None)):
        user = await _worker(authorization, response)
        directory = _directory()
        if directory is None:
            return {"public_key": None, "enabled": False}
        return {
            "public_key": await asyncio.to_thread(_public_key, directory),
            "enabled": await asyncio.to_thread(_subscribed, directory, user),
        }

    @app.post("/app-api/me/order-push")
    async def enable_order_push(request: Request, response: Response, authorization: str | None = Header(default=None)):
        user = await _worker(authorization, response)
        directory = _directory()
        if directory is None:
            raise HTTPException(503, "Уведомления пока недоступны")
        payload = await crew_storage.api().bounded_json_payload(request, max_bytes=4096)
        await asyncio.to_thread(_subscribe, directory, user, payload)
        return {"enabled": True}

    @app.post("/app-api/me/order-push/disable")
    async def disable_order_push(response: Response, authorization: str | None = Header(default=None)):
        user = await _worker(authorization, response)
        directory = _directory()
        if directory is not None:
            await asyncio.to_thread(_unsubscribe, directory, user)
        return {"enabled": False}

    @app.get("/app-api/me/verification-push")
    async def verification_push_settings(response: Response, authorization: str | None = Header(default=None)):
        user = await _verification_logist(authorization, response)
        directory = _directory()
        if directory is None:
            return {"public_key": None, "enabled": False}
        return {
            "public_key": await asyncio.to_thread(_public_key, directory),
            "enabled": await asyncio.to_thread(_subscribed, directory, user, verification=True),
        }

    @app.post("/app-api/me/verification-push")
    async def enable_verification_push(request: Request, response: Response, authorization: str | None = Header(default=None)):
        user = await _verification_logist(authorization, response)
        directory = _directory()
        if directory is None:
            raise HTTPException(503, "Уведомления пока недоступны")
        payload = await crew_storage.api().bounded_json_payload(request, max_bytes=4096)
        await asyncio.to_thread(_subscribe, directory, user, payload, verification=True)
        return {"enabled": True}

    @app.post("/app-api/me/verification-push/disable")
    async def disable_verification_push(response: Response, authorization: str | None = Header(default=None)):
        user = await _verification_logist(authorization, response)
        directory = _directory()
        if directory is not None:
            await asyncio.to_thread(_unsubscribe, directory, user, verification=True)
        return {"enabled": False}


if __name__ == "__main__":
    os.umask(0o077)
    prepare(PRODUCTION_STATE)
