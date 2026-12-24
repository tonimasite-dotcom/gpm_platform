import asyncio
import html
import json
import math
import os
import base64
import hashlib
import hmac
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import sqlite3
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.parse import parse_qs
from urllib.request import Request as UrlRequest, urlopen
from uuid import UUID, uuid4

import yaml

from app import crm_logist_ids, logist_admin, worker_payouts, worker_ratings, logist_alerts, order_lifecycle
from app import assignment_confirmation, crew_storage, crew_flow, crew_confirmation, crew_routes, order_changes, order_push
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse


BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.yml"
LOCAL_CONFIG_FILE = BASE_DIR / "config.local.yml"
DEFAULT_SQLITE_DB_FILE = BASE_DIR / "gpm_app_orders.sqlite3"
LEGACY_SQLITE_DB_FILE = BASE_DIR / "crm_app_orders.sqlite3"
TABLE_NAME = "gpm_app_orders"
LEGACY_TABLE_NAME = "crm_app_orders"
ACCOUNTS_TABLE_NAME = "gpm_app_accounts"
SESSIONS_TABLE_NAME = "gpm_app_sessions"
AUDIT_TABLE_NAME = "gpm_app_audit_log"
MIGRATIONS_TABLE_NAME = "gpm_app_schema_migrations"
INVITATIONS_TABLE_NAME = "gpm_app_account_invitations"
PROFILES_TABLE_NAME = "gpm_app_profiles"
WORKER_VERIFICATIONS_TABLE_NAME = "gpm_app_worker_verifications"
CHAT_THREADS_TABLE_NAME = "gpm_app_chat_threads"
CHAT_MESSAGES_TABLE_NAME = "gpm_app_chat_messages"
CHAT_READS_TABLE_NAME = "gpm_app_chat_reads"
ORDER_NUMBER_SEQUENCE_TABLE_NAME = "gpm_app_order_number_seq"
ACTOR_CODES_TABLE_NAME = "gpm_app_account_actor_codes"
ACTOR_CODE_SEQUENCE_TABLE_NAME = "gpm_app_actor_code_seq"
ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME = "gpm_app_actor_daily_order_seq"
ATTENDANCE_TABLE_NAME = "gpm_app_order_attendance"
ATTENDANCE_CHALLENGES_TABLE_NAME = "gpm_app_attendance_challenges"
APP_ROLES = {"client", "worker", "logist"}
WORKER_RESULT_DELTAS = {"success": 1, "fail": -2, "good": -1, "excellent": 2}
ACCOUNT_SCHEMA_VERSION = "0001_db_accounts"
INVITATION_SCHEMA_VERSION = "0002_account_invitations"
WORKSPACE_SCHEMA_VERSION = "0003_role_workspaces"
WORKER_VERIFICATION_SCHEMA_VERSION = "0004_worker_verifications"
ACTOR_CODE_SCHEMA_VERSION = "0005_actor_order_numbering"
ATTENDANCE_SCHEMA_VERSION = "0006_order_attendance"
ATTENDANCE_CHALLENGE_TTL = timedelta(minutes=1)
MOSCOW_TZ = timezone(timedelta(hours=3))  # MSK has had no DST since 2014
ORDER_NUMBER_ACTOR_ROLES = {"client": "C", "logist": "L"}
ACCESS_TOKEN_TTL = timedelta(hours=12)
INVITATION_TTL = timedelta(days=3)
LOGIN_FAILURE_LIMIT = 5
LOGIN_LOCKOUT_DURATION = timedelta(minutes=15)
PASSWORD_SCRYPT_N = 2**14
PASSWORD_SCRYPT_R = 8
PASSWORD_SCRYPT_P = 1
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256
MAX_VERIFICATION_ATTACHMENT_BYTES = 8 * 1024 * 1024
MAX_VERIFICATION_REQUEST_BYTES = 12 * 1024 * 1024
VERIFICATION_TYPES = {"identity", "npd"}
VERIFICATION_ATTACHMENT_MEDIA_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
}
DADATA_SUGGEST_URL = (
    "https://suggestions.dadata.ru/suggestions/api/4_1/rs/suggest/address"
)
ADDRESS_SUGGEST_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
PLACEHOLDER_VALUES = {
    "",
    "admin",
    "change-me",
    "changeme",
    "password",
    "replace-me",
    "secret",
    "token",
}
ORDER_STATUSES = {
    "NEW",
    "PROCESSED",
    "IN_PROCESS",
    "DONE_PENDING",
    "CONVERTED",
    "JUNK",
}
PUBLIC_ORDER_SOURCES = {"manual", "external", "crm"}
WORKFLOW_FIELDS = {
    "status",
    "assigned_worker_ids",
    "applications",
    "recruitment_closed_at",
    "recruitment_closed_by",
    "worker_reviews",
    "worker_hours",
}
ORDER_DRAFT_EDITABLE_FIELDS = {
    "title",
    "description",
    "address",
    "workers_count",
    "hours",
    "scheduled_at",
    "city",
    "metro",
    "national",
    "min_time",
    "price_per_hour",
    "price_regular",
    "price_state",
    "individual_price",
    "legal_price",
    "worker_category",
    "work_mode",
    "shift_description",
    "additional_info",
}
LOGIST_RESTRICTED_DRAFT_FIELDS = {"individual_price", "legal_price"}
CRM_SYNC_INSTANCE = "https://ts.workstaffcrm.ru"
CRM_SYNC_PROTOCOL = "gpm-crm-sync-v1"
CRM_SYNC_GEO_FIELDS = {"address_street", "address_number", "address_lat", "address_lon"}
CRM_SYNC_FIELDS = ORDER_DRAFT_EDITABLE_FIELDS | CRM_SYNC_GEO_FIELDS
ALLOWED_STATUS_TRANSITIONS = {
    "NEW": {"PROCESSED", "JUNK"},
    "PROCESSED": {"IN_PROCESS", "JUNK"},
    "IN_PROCESS": {"DONE_PENDING", "JUNK"},
    "DONE_PENDING": {"IN_PROCESS", "CONVERTED", "JUNK"},
    "CONVERTED": set(),
    "JUNK": set(),
}

try:
    import psycopg2
except ImportError:  # pragma: no cover - local SQLite fallback does not need it.
    psycopg2 = None

def read_config(path: Path = CONFIG_FILE) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


CONFIG = {
    **read_config(),
    **read_config(LOCAL_CONFIG_FILE),
}


def get_setting(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is not None and value != "":
        return value
    config_value = CONFIG.get(name)
    if config_value is None:
        return default
    return str(config_value)


def parse_allowed_origins() -> list[str]:
    raw = get_setting(
        "GPM_APP_ALLOWED_ORIGINS",
        "http://127.0.0.1:8090,http://localhost:8090",
    ) or ""
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def is_placeholder(value: str | None) -> bool:
    return (value or "").strip().lower() in PLACEHOLDER_VALUES


def is_production_environment() -> bool:
    return (get_setting("GPM_APP_ENV", "development") or "").strip().lower() in {
        "prod",
        "production",
    }


def validate_runtime_configuration() -> None:
    if not is_production_environment():
        return

    if not postgres_dsn():
        raise RuntimeError("GPM_APP_DATABASE_URL is required in production")

    origins = parse_allowed_origins()
    if os.getenv("GPM_APP_ALLOWED_ORIGINS") is None:
        raise RuntimeError("GPM_APP_ALLOWED_ORIGINS must be set in production env")
    if not origins or "*" in origins:
        raise RuntimeError("explicit GPM_APP_ALLOWED_ORIGINS are required in production")
    for origin in origins:
        parsed_origin = urlsplit(origin)
        if (
            parsed_origin.scheme not in {"http", "https"}
            or not parsed_origin.netloc
            or parsed_origin.path not in {"", "/"}
            or parsed_origin.query
            or parsed_origin.fragment
        ):
            raise RuntimeError("GPM_APP_ALLOWED_ORIGINS contains an invalid origin")

    required_secrets = {
        "GPM_APP_API_TOKEN": get_setting("GPM_APP_API_TOKEN"),
        "GPM_APP_JWT_SECRET": get_setting("GPM_APP_JWT_SECRET"),
    }
    for name, value in required_secrets.items():
        if is_placeholder(value):
            raise RuntimeError(f"{name} must be configured in production")

    jwt_value = required_secrets["GPM_APP_JWT_SECRET"] or ""
    if len(jwt_value.encode("utf-8")) < 32:
        raise RuntimeError("GPM_APP_JWT_SECRET must contain at least 32 bytes")

    private_upload_setting = get_setting("GPM_APP_PRIVATE_UPLOAD_DIR")
    if not private_upload_setting:
        raise RuntimeError("GPM_APP_PRIVATE_UPLOAD_DIR must be set in production env")
    if not Path(private_upload_setting).is_absolute():
        raise RuntimeError("GPM_APP_PRIVATE_UPLOAD_DIR must be an absolute path")

def postgres_dsn() -> str | None:
    dsn = get_setting("GPM_APP_DATABASE_URL") or get_setting("DATABASE_URL")
    if dsn and dsn.startswith("postgresql+asyncpg://"):
        return dsn.replace("postgresql+asyncpg://", "postgresql://", 1)
    return dsn


def sqlite_db_file() -> Path:
    configured = get_setting("GPM_APP_SQLITE_DB_FILE")
    if configured:
        return Path(configured)
    if LEGACY_SQLITE_DB_FILE.exists():
        return LEGACY_SQLITE_DB_FILE
    return DEFAULT_SQLITE_DB_FILE


def private_upload_dir() -> Path:
    configured = get_setting("GPM_APP_PRIVATE_UPLOAD_DIR")
    if configured:
        return Path(configured)
    return sqlite_db_file().parent / ".private_uploads"


app = FastAPI(title="GPM App Orders API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=parse_allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["*"],
)


def is_postgres_enabled() -> bool:
    return bool(postgres_dsn())


@contextmanager
def db_connection():
    dsn = postgres_dsn()
    if dsn:
        if psycopg2 is None:
            raise RuntimeError("psycopg2 is required when GPM_APP_DATABASE_URL is set")
        connection = psycopg2.connect(dsn)
        try:
            yield connection
        finally:
            connection.close()
        return

    db_file = sqlite_db_file()
    db_file.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_file)
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _is_sqlite_connection(connection: Any) -> bool:
    return isinstance(connection, sqlite3.Connection)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def serialize_datetime(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def parse_db_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def create_auth_schema(connection: Any) -> None:
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE_NAME} (
                    version TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {ACCOUNTS_TABLE_NAME} (
                    account_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    username_normalized TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('client', 'worker', 'logist')),
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    failed_login_count INTEGER NOT NULL DEFAULT 0,
                    locked_until TIMESTAMPTZ,
                    token_version INTEGER NOT NULL DEFAULT 1,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_login_at TIMESTAMPTZ
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {INVITATIONS_TABLE_NAME} (
                    invitation_id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    username TEXT NOT NULL,
                    username_normalized TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('client', 'worker', 'logist')),
                    created_by TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    expires_at TIMESTAMPTZ NOT NULL,
                    used_at TIMESTAMPTZ,
                    revoked_at TIMESTAMPTZ,
                    account_id TEXT REFERENCES {ACCOUNTS_TABLE_NAME}(account_id)
                )
                """
            )
            cursor.execute(
                f"""
                CREATE INDEX IF NOT EXISTS gpm_app_invitations_username_idx
                ON {INVITATIONS_TABLE_NAME}(username_normalized)
                """
            )
            cursor.execute(
                f"""
                CREATE UNIQUE INDEX IF NOT EXISTS gpm_app_invitations_active_username_idx
                ON {INVITATIONS_TABLE_NAME}(username_normalized)
                WHERE used_at IS NULL AND revoked_at IS NULL
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {SESSIONS_TABLE_NAME} (
                    session_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    token_version INTEGER NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    expires_at TIMESTAMPTZ NOT NULL,
                    revoked_at TIMESTAMPTZ
                )
                """
            )
            cursor.execute(
                f"""
                CREATE INDEX IF NOT EXISTS gpm_app_sessions_account_idx
                ON {SESSIONS_TABLE_NAME}(account_id)
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {AUDIT_TABLE_NAME} (
                    event_id TEXT PRIMARY KEY,
                    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    actor_account_id TEXT,
                    actor_username TEXT,
                    event_type TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    target_type TEXT,
                    target_id TEXT,
                    details JSONB NOT NULL DEFAULT '{{}}'::jsonb
                )
                """
            )
            cursor.execute(
                f"""
                CREATE INDEX IF NOT EXISTS gpm_app_audit_occurred_idx
                ON {AUDIT_TABLE_NAME}(occurred_at)
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {PROFILES_TABLE_NAME} (
                    account_id TEXT PRIMARY KEY REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    data JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {WORKER_VERIFICATIONS_TABLE_NAME} (
                    submission_id TEXT PRIMARY KEY,
                    worker_account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    verification_type TEXT NOT NULL CHECK (
                        verification_type IN ('identity', 'npd')
                    ),
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'verified', 'rejected')
                    ),
                    data JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                    attachment_name TEXT,
                    attachment_media_type TEXT,
                    attachment_path TEXT,
                    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    reviewed_at TIMESTAMPTZ,
                    reviewer_account_id TEXT REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    rejection_reason TEXT
                )
                """
            )
            cursor.execute(
                f"""
                CREATE INDEX IF NOT EXISTS gpm_app_worker_verifications_queue_idx
                ON {WORKER_VERIFICATIONS_TABLE_NAME}(status, submitted_at)
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {CHAT_THREADS_TABLE_NAME} (
                    thread_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    thread_type TEXT NOT NULL CHECK (
                        thread_type IN ('clientLogist', 'workerLogist', 'clientWorker', 'support')
                    ),
                    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
                    requires_attention BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE(order_id, thread_type)
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {CHAT_MESSAGES_TABLE_NAME} (
                    message_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL REFERENCES {CHAT_THREADS_TABLE_NAME}(thread_id),
                    sender_account_id TEXT,
                    sender_role TEXT NOT NULL CHECK (
                        sender_role IN ('client', 'worker', 'logist', 'system')
                    ),
                    sender_name TEXT NOT NULL,
                    message_text TEXT NOT NULL,
                    is_system BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                f"""
                CREATE INDEX IF NOT EXISTS gpm_app_chat_messages_thread_idx
                ON {CHAT_MESSAGES_TABLE_NAME}(thread_id, created_at)
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {CHAT_READS_TABLE_NAME} (
                    thread_id TEXT NOT NULL REFERENCES {CHAT_THREADS_TABLE_NAME}(thread_id),
                    account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    read_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY(thread_id, account_id)
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {ACTOR_CODES_TABLE_NAME} (
                    account_id TEXT PRIMARY KEY REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    role TEXT NOT NULL CHECK (role IN ('client', 'logist')),
                    actor_code INTEGER NOT NULL,
                    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE(role, actor_code)
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {ACTOR_CODE_SEQUENCE_TABLE_NAME} (
                    role TEXT PRIMARY KEY CHECK (role IN ('client', 'logist')),
                    counter INTEGER NOT NULL
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME} (
                    account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    order_date TEXT NOT NULL,
                    counter INTEGER NOT NULL,
                    PRIMARY KEY(account_id, order_date)
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {ATTENDANCE_TABLE_NAME} (
                    attendance_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    worker_account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    check_in_at TIMESTAMPTZ,
                    check_in_confirmed_at TIMESTAMPTZ,
                    check_in_confirmed_by TEXT,
                    check_out_at TIMESTAMPTZ,
                    check_out_confirmed_at TIMESTAMPTZ,
                    check_out_confirmed_by TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE(order_id, worker_account_id)
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {ATTENDANCE_CHALLENGES_TABLE_NAME} (
                    challenge_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    worker_account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
                    action TEXT NOT NULL CHECK (action IN ('check_in', 'check_out')),
                    token_hash TEXT NOT NULL UNIQUE,
                    request_code_hash TEXT NOT NULL UNIQUE,
                    completion_code_hash TEXT UNIQUE,
                    verifier_mode TEXT NOT NULL CHECK (
                        verifier_mode IN ('authenticated_client', 'guest_code')
                    ),
                    expires_at TIMESTAMPTZ NOT NULL,
                    verifier_confirmed_at TIMESTAMPTZ,
                    verifier_identity TEXT,
                    used_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                f"""
                CREATE INDEX IF NOT EXISTS gpm_app_attendance_challenges_lookup_idx
                ON {ATTENDANCE_CHALLENGES_TABLE_NAME}(order_id, worker_account_id, action)
                """
            )
            cursor.execute(
                f"""
                INSERT INTO {MIGRATIONS_TABLE_NAME}(version)
                VALUES (%s)
                ON CONFLICT (version) DO NOTHING
                """,
                (ACCOUNT_SCHEMA_VERSION,),
            )
            cursor.execute(
                f"""
                INSERT INTO {MIGRATIONS_TABLE_NAME}(version)
                VALUES (%s)
                ON CONFLICT (version) DO NOTHING
                """,
                (INVITATION_SCHEMA_VERSION,),
            )
            cursor.execute(
                f"""
                INSERT INTO {MIGRATIONS_TABLE_NAME}(version)
                VALUES (%s)
                ON CONFLICT (version) DO NOTHING
                """,
                (WORKSPACE_SCHEMA_VERSION,),
            )
            cursor.execute(
                f"""
                INSERT INTO {MIGRATIONS_TABLE_NAME}(version)
                VALUES (%s)
                ON CONFLICT (version) DO NOTHING
                """,
                (WORKER_VERIFICATION_SCHEMA_VERSION,),
            )
            cursor.execute(
                f"""
                INSERT INTO {MIGRATIONS_TABLE_NAME}(version)
                VALUES (%s)
                ON CONFLICT (version) DO NOTHING
                """,
                (ACTOR_CODE_SCHEMA_VERSION,),
            )
            cursor.execute(
                f"""
                INSERT INTO {MIGRATIONS_TABLE_NAME}(version)
                VALUES (%s)
                ON CONFLICT (version) DO NOTHING
                """,
                (ATTENDANCE_SCHEMA_VERSION,),
            )
        return

    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE_NAME} (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {ACCOUNTS_TABLE_NAME} (
            account_id TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            username_normalized TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('client', 'worker', 'logist')),
            is_active INTEGER NOT NULL DEFAULT 1,
            failed_login_count INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            token_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_login_at TEXT
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {INVITATIONS_TABLE_NAME} (
            invitation_id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            username TEXT NOT NULL,
            username_normalized TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('client', 'worker', 'logist')),
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            revoked_at TEXT,
            account_id TEXT REFERENCES {ACCOUNTS_TABLE_NAME}(account_id)
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS gpm_app_invitations_username_idx
        ON {INVITATIONS_TABLE_NAME}(username_normalized)
        """
    )
    connection.execute(
        f"""
        CREATE UNIQUE INDEX IF NOT EXISTS gpm_app_invitations_active_username_idx
        ON {INVITATIONS_TABLE_NAME}(username_normalized)
        WHERE used_at IS NULL AND revoked_at IS NULL
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SESSIONS_TABLE_NAME} (
            session_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            token_version INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at TEXT NOT NULL,
            revoked_at TEXT
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS gpm_app_sessions_account_idx
        ON {SESSIONS_TABLE_NAME}(account_id)
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {AUDIT_TABLE_NAME} (
            event_id TEXT PRIMARY KEY,
            occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            actor_account_id TEXT,
            actor_username TEXT,
            event_type TEXT NOT NULL,
            outcome TEXT NOT NULL,
            target_type TEXT,
            target_id TEXT,
            details TEXT NOT NULL DEFAULT '{{}}'
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS gpm_app_audit_occurred_idx
        ON {AUDIT_TABLE_NAME}(occurred_at)
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {PROFILES_TABLE_NAME} (
            account_id TEXT PRIMARY KEY REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            data TEXT NOT NULL DEFAULT '{{}}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {WORKER_VERIFICATIONS_TABLE_NAME} (
            submission_id TEXT PRIMARY KEY,
            worker_account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            verification_type TEXT NOT NULL CHECK (
                verification_type IN ('identity', 'npd')
            ),
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'verified', 'rejected')
            ),
            data TEXT NOT NULL DEFAULT '{{}}',
            attachment_name TEXT,
            attachment_media_type TEXT,
            attachment_path TEXT,
            submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TEXT,
            reviewer_account_id TEXT REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            rejection_reason TEXT
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS gpm_app_worker_verifications_queue_idx
        ON {WORKER_VERIFICATIONS_TABLE_NAME}(status, submitted_at)
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {CHAT_THREADS_TABLE_NAME} (
            thread_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            thread_type TEXT NOT NULL CHECK (
                thread_type IN ('clientLogist', 'workerLogist', 'clientWorker', 'support')
            ),
            is_archived INTEGER NOT NULL DEFAULT 0,
            requires_attention INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(order_id, thread_type)
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {CHAT_MESSAGES_TABLE_NAME} (
            message_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL REFERENCES {CHAT_THREADS_TABLE_NAME}(thread_id),
            sender_account_id TEXT,
            sender_role TEXT NOT NULL CHECK (
                sender_role IN ('client', 'worker', 'logist', 'system')
            ),
            sender_name TEXT NOT NULL,
            message_text TEXT NOT NULL,
            is_system INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS gpm_app_chat_messages_thread_idx
        ON {CHAT_MESSAGES_TABLE_NAME}(thread_id, created_at)
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {CHAT_READS_TABLE_NAME} (
            thread_id TEXT NOT NULL REFERENCES {CHAT_THREADS_TABLE_NAME}(thread_id),
            account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            read_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(thread_id, account_id)
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {ACTOR_CODES_TABLE_NAME} (
            account_id TEXT PRIMARY KEY REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            role TEXT NOT NULL CHECK (role IN ('client', 'logist')),
            actor_code INTEGER NOT NULL,
            assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(role, actor_code)
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {ACTOR_CODE_SEQUENCE_TABLE_NAME} (
            role TEXT PRIMARY KEY CHECK (role IN ('client', 'logist')),
            counter INTEGER NOT NULL
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME} (
            account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            order_date TEXT NOT NULL,
            counter INTEGER NOT NULL,
            PRIMARY KEY(account_id, order_date)
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {ATTENDANCE_TABLE_NAME} (
            attendance_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            worker_account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            check_in_at TEXT,
            check_in_confirmed_at TEXT,
            check_in_confirmed_by TEXT,
            check_out_at TEXT,
            check_out_confirmed_at TEXT,
            check_out_confirmed_by TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(order_id, worker_account_id)
        )
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {ATTENDANCE_CHALLENGES_TABLE_NAME} (
            challenge_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            worker_account_id TEXT NOT NULL REFERENCES {ACCOUNTS_TABLE_NAME}(account_id),
            action TEXT NOT NULL CHECK (action IN ('check_in', 'check_out')),
            token_hash TEXT NOT NULL UNIQUE,
            request_code_hash TEXT NOT NULL UNIQUE,
            completion_code_hash TEXT UNIQUE,
            verifier_mode TEXT NOT NULL CHECK (
                verifier_mode IN ('authenticated_client', 'guest_code')
            ),
            expires_at TEXT NOT NULL,
            verifier_confirmed_at TEXT,
            verifier_identity TEXT,
            used_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS gpm_app_attendance_challenges_lookup_idx
        ON {ATTENDANCE_CHALLENGES_TABLE_NAME}(order_id, worker_account_id, action)
        """
    )
    connection.execute(
        f"""
        INSERT OR IGNORE INTO {MIGRATIONS_TABLE_NAME}(version) VALUES (?)
        """,
        (ACCOUNT_SCHEMA_VERSION,),
    )
    connection.execute(
        f"""
        INSERT OR IGNORE INTO {MIGRATIONS_TABLE_NAME}(version) VALUES (?)
        """,
        (INVITATION_SCHEMA_VERSION,),
    )
    connection.execute(
        f"""
        INSERT OR IGNORE INTO {MIGRATIONS_TABLE_NAME}(version) VALUES (?)
        """,
        (WORKSPACE_SCHEMA_VERSION,),
    )
    connection.execute(
        f"""
        INSERT OR IGNORE INTO {MIGRATIONS_TABLE_NAME}(version) VALUES (?)
        """,
        (WORKER_VERIFICATION_SCHEMA_VERSION,),
    )
    connection.execute(
        f"""
        INSERT OR IGNORE INTO {MIGRATIONS_TABLE_NAME}(version) VALUES (?)
        """,
        (ACTOR_CODE_SCHEMA_VERSION,),
    )
    connection.execute(
        f"""
        INSERT OR IGNORE INTO {MIGRATIONS_TABLE_NAME}(version) VALUES (?)
        """,
        (ATTENDANCE_SCHEMA_VERSION,),
    )


def count_accounts_in_connection(connection: Any, *, active_only: bool = False) -> int:
    predicate = " WHERE is_active = TRUE" if active_only else ""
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT COUNT(*) FROM {ACCOUNTS_TABLE_NAME}{predicate}")
            return int(cursor.fetchone()[0])
    predicate = " WHERE is_active = 1" if active_only else ""
    row = connection.execute(
        f"SELECT COUNT(*) FROM {ACCOUNTS_TABLE_NAME}{predicate}"
    ).fetchone()
    return int(row[0]) if row else 0


def database_has_active_accounts() -> bool:
    try:
        with db_connection() as connection:
            return count_accounts_in_connection(connection, active_only=True) > 0
    except Exception:
        return False


def record_audit_event_in_connection(
    connection: Any,
    *,
    event_type: str,
    outcome: str,
    actor_account_id: str | None = None,
    actor_username: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    values = (
        str(uuid4()),
        serialize_datetime(utc_now()),
        actor_account_id,
        actor_username,
        event_type,
        outcome,
        target_type,
        target_id,
        json.dumps(details or {}, ensure_ascii=False, separators=(",", ":")),
    )
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {AUDIT_TABLE_NAME}(
                    event_id, occurred_at, actor_account_id, actor_username,
                    event_type, outcome, target_type, target_id, details
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                values,
            )
        return
    connection.execute(
        f"""
        INSERT INTO {AUDIT_TABLE_NAME}(
            event_id, occurred_at, actor_account_id, actor_username,
            event_type, outcome, target_type, target_id, details
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        values,
    )


def bootstrap_configured_accounts(connection: Any) -> int:
    if count_accounts_in_connection(connection) > 0:
        return 0

    accounts = configured_app_accounts(strict=is_production_environment())
    for account in accounts:
        account_id = str(uuid4())
        username = account["username"].strip()
        values = (
            account_id,
            username,
            normalize_username(username),
            hash_password(account["password"]),
            account["role"],
            serialize_datetime(utc_now()),
            serialize_datetime(utc_now()),
        )
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO {ACCOUNTS_TABLE_NAME}(
                        account_id, username, username_normalized, password_hash,
                        role, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (username_normalized) DO NOTHING
                    """,
                    values,
                )
        else:
            connection.execute(
                f"""
                INSERT OR IGNORE INTO {ACCOUNTS_TABLE_NAME}(
                    account_id, username, username_normalized, password_hash,
                    role, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
        if account["role"] in ORDER_NUMBER_ACTOR_ROLES:
            ensure_actor_code(connection, account_id, account["role"])
        record_audit_event_in_connection(
            connection,
            event_type="account_bootstrapped",
            outcome="success",
            actor_account_id=account_id,
            actor_username=username,
            target_type="account",
            target_id=account_id,
            details={"role": account["role"]},
        )
    return len(accounts)


def init_db() -> None:
    if is_postgres_enabled():
        with db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
                        order_id TEXT PRIMARY KEY,
                        data JSONB NOT NULL,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                cursor.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {ORDER_NUMBER_SEQUENCE_TABLE_NAME} (
                        id INTEGER PRIMARY KEY,
                        counter BIGINT NOT NULL
                    )
                    """
                )
            create_auth_schema(connection)
            crm_logist_ids.ensure_schema(connection)
            crew_storage.ensure_schema(connection)
            bootstrap_configured_accounts(connection)
            connection.commit()
        return

    with db_connection() as connection:
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
                order_id TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {LEGACY_TABLE_NAME} (
                order_id TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {ORDER_NUMBER_SEQUENCE_TABLE_NAME} (
                id INTEGER PRIMARY KEY,
                counter INTEGER NOT NULL
            )
            """
        )
        connection.execute(
            f"""
            INSERT OR IGNORE INTO {TABLE_NAME}(order_id, data, updated_at)
            SELECT order_id, data, updated_at FROM {LEGACY_TABLE_NAME}
            """
        )
        create_auth_schema(connection)
        crm_logist_ids.ensure_schema(connection)
        crew_storage.ensure_schema(connection)
        bootstrap_configured_accounts(connection)


def check_token(token: str | None) -> None:
    expected = get_setting("GPM_APP_API_TOKEN") or get_setting("CRM_API_KEY")
    if is_placeholder(expected):
        raise HTTPException(status_code=503, detail="integration auth is not configured")
    if not token or not secure_compare(token, expected or ""):
        raise HTTPException(status_code=401, detail="invalid app token")


def secure_compare(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def jwt_secret() -> str:
    secret = get_setting("GPM_APP_JWT_SECRET")
    if is_placeholder(secret) or len((secret or "").encode("utf-8")) < 32:
        raise HTTPException(status_code=503, detail="app auth is not configured")
    return secret or ""


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))


def jwt_sign(message: str) -> str:
    signature = hmac.new(
        jwt_secret().encode("utf-8"),
        message.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return b64url_encode(signature)


def create_access_token(
    account_id: str,
    username: str,
    role: str,
    session_id: str,
    token_version: int,
    expires_at: datetime,
) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": account_id,
        "username": username,
        "role": role,
        "sid": session_id,
        "ver": token_version,
        "iat": now,
        "exp": int(expires_at.timestamp()),
    }
    signing_input = ".".join(
        [
            b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8")),
            b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
        ]
    )
    return f"{signing_input}.{jwt_sign(signing_input)}"


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        header_part, payload_part, signature = token.split(".", 2)
    except ValueError as error:
        raise HTTPException(status_code=401, detail="invalid bearer token") from error

    signing_input = f"{header_part}.{payload_part}"
    expected_signature = jwt_sign(signing_input)
    if not secure_compare(signature, expected_signature):
        raise HTTPException(status_code=401, detail="invalid bearer token")

    try:
        header = json.loads(b64url_decode(header_part))
        payload = json.loads(b64url_decode(payload_part))
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
        raise HTTPException(status_code=401, detail="invalid bearer token") from error

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise HTTPException(status_code=401, detail="invalid bearer token")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=401, detail="invalid bearer token")
    try:
        expires_at = int(payload.get("exp", 0))
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=401, detail="invalid bearer token") from error
    if expires_at < int(time.time()):
        raise HTTPException(status_code=401, detail="bearer token expired")

    return payload


def current_user(authorization: str | None) -> dict[str, Any]:
    if not authorization:
        raise HTTPException(status_code=401, detail="authorization required")

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="authorization required")

    payload = decode_access_token(token)
    account_id = str(payload.get("sub") or "")
    session_id = str(payload.get("sid") or "")
    role = str(payload.get("role") or "")
    try:
        token_version = int(payload.get("ver", 0))
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=401, detail="invalid bearer token") from error
    if not account_id or not session_id or role not in APP_ROLES or token_version < 1:
        raise HTTPException(status_code=401, detail="invalid bearer token")

    with db_connection() as connection:
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT a.account_id, a.username, a.role, a.is_active,
                           a.token_version, s.expires_at, s.revoked_at,
                           s.token_version
                    FROM {SESSIONS_TABLE_NAME} s
                    JOIN {ACCOUNTS_TABLE_NAME} a ON a.account_id = s.account_id
                    WHERE s.session_id = %s
                    """,
                    (session_id,),
                )
                row = cursor.fetchone()
        else:
            row = connection.execute(
                f"""
                SELECT a.account_id, a.username, a.role, a.is_active,
                       a.token_version, s.expires_at, s.revoked_at,
                       s.token_version
                FROM {SESSIONS_TABLE_NAME} s
                JOIN {ACCOUNTS_TABLE_NAME} a ON a.account_id = s.account_id
                WHERE s.session_id = ?
                """,
                (session_id,),
            ).fetchone()

    if row is None:
        raise HTTPException(status_code=401, detail="invalid bearer token")
    session_expires_at = parse_db_datetime(row[5])
    if (
        str(row[0]) != account_id
        or str(row[2]) != role
        or not bool(row[3])
        or int(row[4]) != token_version
        or int(row[7]) != token_version
        or row[6] is not None
        or session_expires_at is None
        or session_expires_at <= utc_now()
    ):
        raise HTTPException(status_code=401, detail="invalid bearer token")
    return {
        **payload,
        "sub": account_id,
        "username": str(row[1]),
        "role": str(row[2]),
    }


async def authenticated_user(authorization: str | None) -> dict[str, Any]:
    return await asyncio.to_thread(current_user, authorization)


def normalize_username(username: str) -> str:
    return username.strip().casefold()


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("password is required")
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=PASSWORD_SCRYPT_N,
        r=PASSWORD_SCRYPT_R,
        p=PASSWORD_SCRYPT_P,
        maxmem=64 * 1024 * 1024,
        dklen=32,
    )
    return "$".join(
        [
            "scrypt",
            str(PASSWORD_SCRYPT_N),
            str(PASSWORD_SCRYPT_R),
            str(PASSWORD_SCRYPT_P),
            b64url_encode(salt),
            b64url_encode(digest),
        ]
    )


def verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, n_value, r_value, p_value, salt_value, digest_value = (
            password_hash.split("$", 5)
        )
        if algorithm != "scrypt":
            return False
        n = int(n_value)
        r = int(r_value)
        p = int(p_value)
        if n < 2**14 or n > 2**18 or r < 1 or r > 32 or p < 1 or p > 8:
            return False
        expected = b64url_decode(digest_value)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=b64url_decode(salt_value),
            n=n,
            r=r,
            p=p,
            maxmem=256 * 1024 * 1024,
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


_DUMMY_PASSWORD_HASH: str | None = None


def dummy_password_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("gpm-invalid-password-candidate")
    return _DUMMY_PASSWORD_HASH


def normalize_invitation_token(token: str) -> str:
    return token.strip()


def invitation_token_hash(token: str) -> str:
    return hashlib.sha256(normalize_invitation_token(token).encode("utf-8")).hexdigest()


def validate_invitation_username(username: str) -> str:
    cleaned = username.strip()
    if not 3 <= len(cleaned) <= 64:
        raise ValueError("username must contain between 3 and 64 characters")
    if not all(character.isalnum() or character in {".", "_", "-"} for character in cleaned):
        raise ValueError("username contains unsupported characters")
    if is_placeholder(cleaned):
        raise ValueError("username is not allowed")
    return cleaned


def validate_new_password(password: str, username: str) -> None:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"password must contain between {MIN_PASSWORD_LENGTH} and "
            f"{MAX_PASSWORD_LENGTH} characters"
        )
    if is_placeholder(password) or normalize_username(username) in password.casefold():
        raise ValueError("password is too easy to guess")


def create_account_invitation(
    username: str,
    role: str,
    *,
    created_by: str,
    gpm_company_logist: bool = False,
    ttl: timedelta = INVITATION_TTL,
) -> dict[str, Any]:
    username = validate_invitation_username(username)
    normalized_username = normalize_username(username)
    role = role.strip().lower()
    if role not in APP_ROLES:
        raise ValueError("invalid account role")
    if not timedelta(minutes=5) <= ttl <= timedelta(days=14):
        raise ValueError("invitation lifetime must be between 5 minutes and 14 days")
    if not created_by.strip():
        raise ValueError("invitation creator is required")

    if type(gpm_company_logist) is not bool or (gpm_company_logist and role != "logist"):
        raise ValueError("Company invitations are only available for logists")

    token = secrets.token_urlsafe(32)
    token_digest = invitation_token_hash(token)
    now = utc_now()
    expires_at = now + ttl
    invitation_id = str(uuid4())
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
            account_row = connection.execute(
                f"SELECT account_id FROM {ACCOUNTS_TABLE_NAME} WHERE username_normalized = ?",
                (normalized_username,),
            ).fetchone()
            if account_row is not None:
                raise ValueError("an account with this username already exists")
            connection.execute(
                f"""
                UPDATE {INVITATIONS_TABLE_NAME}
                SET revoked_at = ?
                WHERE username_normalized = ? AND used_at IS NULL AND revoked_at IS NULL
                """,
                (serialize_datetime(now), normalized_username),
            )
            connection.execute(
                f"""
                INSERT INTO {INVITATIONS_TABLE_NAME}(
                    invitation_id, token_hash, username, username_normalized,
                    role, created_by, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    invitation_id,
                    token_digest,
                    username,
                    normalized_username,
                    role,
                    created_by.strip()[:120],
                    serialize_datetime(now),
                    serialize_datetime(expires_at),
                ),
            )
        else:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT account_id FROM {ACCOUNTS_TABLE_NAME} WHERE username_normalized = %s",
                    (normalized_username,),
                )
                if cursor.fetchone() is not None:
                    raise ValueError("an account with this username already exists")
                cursor.execute(
                    f"""
                    UPDATE {INVITATIONS_TABLE_NAME}
                    SET revoked_at = %s
                    WHERE username_normalized = %s
                      AND used_at IS NULL AND revoked_at IS NULL
                    """,
                    (serialize_datetime(now), normalized_username),
                )
                cursor.execute(
                    f"""
                    INSERT INTO {INVITATIONS_TABLE_NAME}(
                        invitation_id, token_hash, username, username_normalized,
                        role, created_by, created_at, expires_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        invitation_id,
                        token_digest,
                        username,
                        normalized_username,
                        role,
                        created_by.strip()[:120],
                        serialize_datetime(now),
                        serialize_datetime(expires_at),
                    ),
                )
        if gpm_company_logist:
            crm_logist_ids.mark_invitation(connection, invitation_id)
        record_audit_event_in_connection(
            connection,
            event_type="invitation_created",
            outcome="success",
            actor_username=created_by.strip()[:120],
            target_type="invitation",
            target_id=invitation_id,
            details={"username": username, "role": role, "expires_at": serialize_datetime(expires_at)},
        )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return {
        "invitation_id": invitation_id,
        "token": token,
        "username": username,
        "role": role,
        "expires_at": serialize_datetime(expires_at),
    }


def redeem_account_invitation(
    token: str,
    password: str,
    *,
    expected_role: str | None = None,
    nationality: bool | None = None,
    require_worker_nationality: bool = False,
    audit_details: dict[str, Any] | None = None,
) -> dict[str, str]:
    # Public registration requires citizenship; trusted provisioning callers may
    # still create an account whose citizenship will be set by a logist later.
    normalized_token = normalize_invitation_token(token)
    if not 20 <= len(normalized_token) <= 200:
        raise HTTPException(status_code=400, detail="invalid or expired invitation")
    token_digest = invitation_token_hash(normalized_token)
    now = utc_now()
    result: dict[str, str] | None = None
    failure_reason: str | None = None

    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                f"""
                SELECT invitation_id, username, role, expires_at, used_at, revoked_at
                FROM {INVITATIONS_TABLE_NAME} WHERE token_hash = ?
                """,
                (token_digest,),
            ).fetchone()
        else:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT invitation_id, username, role, expires_at, used_at, revoked_at
                    FROM {INVITATIONS_TABLE_NAME} WHERE token_hash = %s FOR UPDATE
                    """,
                    (token_digest,),
                )
                row = cursor.fetchone()

        expires_at = parse_db_datetime(row[3]) if row is not None else None
        invitation_valid = bool(
            row is not None
            and expires_at is not None
            and expires_at > now
            and row[4] is None
            and row[5] is None
        )
        role = str(row[2]) if row is not None else ""
        username = str(row[1]) if row is not None else ""
        if not invitation_valid:
            failure_reason = "invalid_or_expired"
        elif expected_role and expected_role.strip().lower() != role:
            failure_reason = "role_mismatch"
        elif role == "worker" and (
            (require_worker_nationality and not isinstance(nationality, bool))
            or (nationality is not None and not isinstance(nationality, bool))
        ):
            raise HTTPException(status_code=422, detail="Укажите гражданство")
        else:
            try:
                validate_new_password(password, username)
            except ValueError:
                failure_reason = "password_policy"

        if failure_reason is None and row is not None:
            normalized_username = normalize_username(username)
            if _is_sqlite_connection(connection):
                existing = connection.execute(
                    f"SELECT account_id FROM {ACCOUNTS_TABLE_NAME} WHERE username_normalized = ?",
                    (normalized_username,),
                ).fetchone()
            else:
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"SELECT account_id FROM {ACCOUNTS_TABLE_NAME} WHERE username_normalized = %s",
                        (normalized_username,),
                    )
                    existing = cursor.fetchone()
            if existing is not None:
                failure_reason = "username_exists"

        if failure_reason is None and row is not None:
            account_id = str(uuid4())
            password_hash = hash_password(password)
            values = (
                account_id,
                username,
                normalize_username(username),
                password_hash,
                role,
                serialize_datetime(now),
                serialize_datetime(now),
            )
            if _is_sqlite_connection(connection):
                connection.execute(
                    f"""
                    INSERT INTO {ACCOUNTS_TABLE_NAME}(
                        account_id, username, username_normalized, password_hash,
                        role, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                connection.execute(
                    f"""
                    UPDATE {INVITATIONS_TABLE_NAME}
                    SET used_at = ?, account_id = ? WHERE invitation_id = ?
                    """,
                    (serialize_datetime(now), account_id, str(row[0])),
                )
            else:
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"""
                        INSERT INTO {ACCOUNTS_TABLE_NAME}(
                            account_id, username, username_normalized, password_hash,
                            role, created_at, updated_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        values,
                    )
                    cursor.execute(
                        f"""
                        UPDATE {INVITATIONS_TABLE_NAME}
                        SET used_at = %s, account_id = %s WHERE invitation_id = %s
                        """,
                        (serialize_datetime(now), account_id, str(row[0])),
                    )
            if role in ORDER_NUMBER_ACTOR_ROLES:
                ensure_actor_code(connection, account_id, role)
            if role == "logist" and crm_logist_ids.company_invitation(connection, str(row[0])):
                crm_logist_ids.grant(connection, account_id, assigned_by="company-invitation:" + str(row[0]))
            if role == "worker" and isinstance(nationality, bool):
                _write_profile_in_connection(connection, account_id, {"nationality": nationality})
            record_audit_event_in_connection(
                connection,
                event_type="invitation_redeemed",
                outcome="success",
                actor_account_id=account_id,
                actor_username=username,
                target_type="account",
                target_id=account_id,
                details={**(audit_details or {}), "role": role, "invitation_id": str(row[0])},
            )
            result = {"account_id": account_id, "username": username, "role": role}
        else:
            record_audit_event_in_connection(
                connection,
                event_type="invitation_redeemed",
                outcome="failure",
                actor_username=username or None,
                target_type="invitation",
                target_id=str(row[0]) if row is not None else None,
                details={**(audit_details or {}), "reason": failure_reason},
            )
        if not _is_sqlite_connection(connection):
            connection.commit()

    if result is None:
        raise HTTPException(status_code=400, detail="invalid or expired invitation")
    return result


def configured_app_accounts(*, strict: bool = False) -> list[dict[str, str]]:
    accounts: list[dict[str, str]] = []
    seen_usernames: set[str] = set()

    for role in sorted(APP_ROLES):
        prefix = f"GPM_APP_{role.upper()}"
        username_name = f"{prefix}_USERNAME"
        password_name = f"{prefix}_PASSWORD"
        username = (get_setting(username_name) or "").strip()
        password = get_setting(password_name) or ""
        explicitly_configured = username_name in os.environ or password_name in os.environ
        if not username and not password:
            continue
        if not username or not password:
            raise RuntimeError(f"{prefix}_USERNAME and {prefix}_PASSWORD must be set together")
        if is_placeholder(username) or is_placeholder(password):
            if strict and explicitly_configured:
                raise RuntimeError(f"{prefix} uses an unsafe placeholder credential")
            continue
        normalized_username = normalize_username(username)
        if normalized_username in seen_usernames:
            raise RuntimeError("app account usernames must be unique")
        if strict and len(password) < 12:
            raise RuntimeError("production app account passwords need at least 12 characters")
        seen_usernames.add(normalized_username)
        accounts.append({"username": username, "password": password, "role": role})

    legacy_username = (get_setting("GPM_APP_USERNAME") or "").strip()
    legacy_password = get_setting("GPM_APP_PASSWORD") or ""
    legacy_role = (get_setting("GPM_APP_ROLE") or "").strip().lower()
    if legacy_username or legacy_password or legacy_role:
        if strict:
            raise RuntimeError("legacy shared app credentials are not allowed in production")
        if legacy_role not in APP_ROLES:
            raise RuntimeError("GPM_APP_ROLE must define the server-assigned account role")
        if not is_placeholder(legacy_username) and not is_placeholder(legacy_password):
            if not legacy_username or not legacy_password:
                raise RuntimeError("GPM_APP_USERNAME and GPM_APP_PASSWORD must be set together")
            normalized_username = normalize_username(legacy_username)
            if normalized_username in seen_usernames:
                raise RuntimeError("app account usernames must be unique")
            seen_usernames.add(normalized_username)
            accounts.append(
                {
                    "username": legacy_username,
                    "password": legacy_password,
                    "role": legacy_role,
                }
            )

    return accounts


def validate_account_source_configuration() -> None:
    try:
        accounts = configured_app_accounts(strict=is_production_environment())
    except RuntimeError as error:
        raise RuntimeError("app login bootstrap configuration is invalid") from error
    if accounts or database_has_active_accounts():
        return
    raise RuntimeError("DB-backed app login is not configured")


def _fetch_account_for_login(connection: Any, username: str) -> tuple[Any, ...] | None:
    normalized = normalize_username(username)
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT account_id, username, password_hash, role, is_active,
                       failed_login_count, locked_until, token_version
                FROM {ACCOUNTS_TABLE_NAME}
                WHERE username_normalized = %s
                FOR UPDATE
                """,
                (normalized,),
            )
            return cursor.fetchone()
    return connection.execute(
        f"""
        SELECT account_id, username, password_hash, role, is_active,
               failed_login_count, locked_until, token_version
        FROM {ACCOUNTS_TABLE_NAME}
        WHERE username_normalized = ?
        """,
        (normalized,),
    ).fetchone()


def check_app_credentials(
    username: str,
    password: str,
    *,
    audit_details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = utc_now()
    submitted_username = username.strip()[:254]
    result: dict[str, Any] | None = None
    auth_failed = False

    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        row = _fetch_account_for_login(connection, submitted_username)
        password_matches = verify_password(
            password,
            str(row[2]) if row is not None else dummy_password_hash(),
        )
        locked_until = parse_db_datetime(row[6]) if row is not None else None
        account_available = bool(row and row[4])
        account_locked = bool(locked_until and locked_until > now)

        if row is None or not password_matches or not account_available or account_locked:
            auth_failed = True
            if row is not None and account_available and not account_locked:
                previous_failures = 0 if locked_until else int(row[5])
                failed_login_count = previous_failures + 1
                new_locked_until = (
                    now + LOGIN_LOCKOUT_DURATION
                    if failed_login_count >= LOGIN_FAILURE_LIMIT
                    else None
                )
                if not _is_sqlite_connection(connection):
                    with connection.cursor() as cursor:
                        cursor.execute(
                            f"""
                            UPDATE {ACCOUNTS_TABLE_NAME}
                            SET failed_login_count = %s, locked_until = %s,
                                updated_at = %s
                            WHERE account_id = %s
                            """,
                            (
                                failed_login_count,
                                serialize_datetime(new_locked_until)
                                if new_locked_until
                                else None,
                                serialize_datetime(now),
                                str(row[0]),
                            ),
                        )
                else:
                    connection.execute(
                        f"""
                        UPDATE {ACCOUNTS_TABLE_NAME}
                        SET failed_login_count = ?, locked_until = ?, updated_at = ?
                        WHERE account_id = ?
                        """,
                        (
                            failed_login_count,
                            serialize_datetime(new_locked_until)
                            if new_locked_until
                            else None,
                            serialize_datetime(now),
                            str(row[0]),
                        ),
                    )
            record_audit_event_in_connection(
                connection,
                event_type="login",
                outcome="failure",
                actor_account_id=str(row[0]) if row is not None else None,
                actor_username=str(row[1]) if row is not None else submitted_username,
                target_type="account",
                target_id=str(row[0]) if row is not None else None,
                details={**(audit_details or {}), "reason": "invalid_credentials"},
            )
        else:
            account_id = str(row[0])
            account_username = str(row[1])
            role = str(row[3])
            token_version = int(row[7])
            session_id = str(uuid4())
            expires_at = now + ACCESS_TOKEN_TTL
            if not _is_sqlite_connection(connection):
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"""
                        UPDATE {ACCOUNTS_TABLE_NAME}
                        SET failed_login_count = 0, locked_until = NULL,
                            last_login_at = %s, updated_at = %s
                        WHERE account_id = %s
                        """,
                        (serialize_datetime(now), serialize_datetime(now), account_id),
                    )
                    cursor.execute(
                        f"""
                        INSERT INTO {SESSIONS_TABLE_NAME}(
                            session_id, account_id, token_version, created_at, expires_at
                        ) VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            session_id,
                            account_id,
                            token_version,
                            serialize_datetime(now),
                            serialize_datetime(expires_at),
                        ),
                    )
            else:
                connection.execute(
                    f"""
                    UPDATE {ACCOUNTS_TABLE_NAME}
                    SET failed_login_count = 0, locked_until = NULL,
                        last_login_at = ?, updated_at = ?
                    WHERE account_id = ?
                    """,
                    (serialize_datetime(now), serialize_datetime(now), account_id),
                )
                connection.execute(
                    f"""
                    INSERT INTO {SESSIONS_TABLE_NAME}(
                        session_id, account_id, token_version, created_at, expires_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        account_id,
                        token_version,
                        serialize_datetime(now),
                        serialize_datetime(expires_at),
                    ),
                )
            record_audit_event_in_connection(
                connection,
                event_type="login",
                outcome="success",
                actor_account_id=account_id,
                actor_username=account_username,
                target_type="session",
                target_id=session_id,
                details=audit_details,
            )
            result = {
                "account_id": account_id,
                "username": account_username,
                "role": role,
                "session_id": session_id,
                "token_version": token_version,
                "expires_at": expires_at,
            }
        if not _is_sqlite_connection(connection):
            connection.commit()

    if auth_failed or result is None:
        raise HTTPException(status_code=401, detail="invalid login or password")
    result["access_token"] = create_access_token(
        result["account_id"],
        result["username"],
        result["role"],
        result["session_id"],
        result["token_version"],
        result["expires_at"],
    )
    return result


def revoke_session(user: dict[str, Any], *, audit_details: dict[str, Any] | None = None) -> None:
    session_id = str(user.get("sid") or "")
    account_id = str(user.get("sub") or "")
    if not session_id or not account_id:
        raise HTTPException(status_code=401, detail="invalid bearer token")
    revoked_at = serialize_datetime(utc_now())
    with db_connection() as connection:
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE {SESSIONS_TABLE_NAME}
                    SET revoked_at = COALESCE(revoked_at, %s)
                    WHERE session_id = %s AND account_id = %s
                    """,
                    (revoked_at, session_id, account_id),
                )
        else:
            connection.execute(
                f"""
                UPDATE {SESSIONS_TABLE_NAME}
                SET revoked_at = COALESCE(revoked_at, ?)
                WHERE session_id = ? AND account_id = ?
                """,
                (revoked_at, session_id, account_id),
            )
        record_audit_event_in_connection(
            connection,
            event_type="logout",
            outcome="success",
            actor_account_id=account_id,
            actor_username=str(user.get("username") or ""),
            target_type="session",
            target_id=session_id,
            details=audit_details,
        )
        if not _is_sqlite_connection(connection):
            connection.commit()


def _optional_float(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def fetch_address_suggestions(query: str, city: str) -> list[dict[str, Any]]:
    api_key = get_setting("DADATA_API_KEY")
    if not api_key or api_key == "change-me":
        raise HTTPException(status_code=503, detail="address suggestions are not configured")

    cache_key = f"{city.strip().lower()}|{query.strip().lower()}"
    cached = ADDRESS_SUGGEST_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < 300:
        return cached[1]

    search_text = ", ".join(part for part in (city.strip(), query.strip()) if part)
    payload = json.dumps({"query": search_text, "count": 7}).encode("utf-8")
    request = UrlRequest(
        DADATA_SUGGEST_URL,
        data=payload,
        method="POST",
        headers={
            "Accept": "application/json",
            "Authorization": f"Token {api_key}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=8) as response:
            raw_data = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code in (401, 403):
            raise HTTPException(
                status_code=503,
                detail="address service authorization failed",
            ) from error
        if error.code == 429:
            raise HTTPException(
                status_code=503,
                detail="address suggestion limit reached",
            ) from error
        raise HTTPException(status_code=502, detail="address service error") from error
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=502, detail="address service unavailable") from error

    suggestions: list[dict[str, Any]] = []
    for item in raw_data.get("suggestions", []):
        if not isinstance(item, dict):
            continue
        data = item.get("data")
        if not isinstance(data, dict):
            data = {}
        title = str(item.get("value") or "").strip()
        if not title:
            continue

        street = str(
            data.get("street_with_type")
            or data.get("settlement_with_type")
            or data.get("city_with_type")
            or title
        ).strip()
        house_number = str(data.get("house") or "").strip() or None
        latitude = _optional_float(data.get("geo_lat"))
        longitude = _optional_float(data.get("geo_lon"))
        suggestions.append(
            {
                "title": title,
                "details": str(item.get("unrestricted_value") or title).strip(),
                "street": street,
                "house_number": house_number,
                "latitude": latitude,
                "longitude": longitude,
                "complete": bool(house_number and latitude is not None and longitude is not None),
                "provider": "dadata",
            }
        )

    if len(ADDRESS_SUGGEST_CACHE) >= 500:
        ADDRESS_SUGGEST_CACHE.clear()
    ADDRESS_SUGGEST_CACHE[cache_key] = (time.time(), suggestions)
    return suggestions


def save_order(order: dict[str, Any]) -> None:
    init_db()
    with db_connection() as connection:
        write_order_in_connection(connection, order)
        if is_postgres_enabled():
            connection.commit()


def write_order_in_connection(connection: Any, order: dict[str, Any]) -> None:
    crew_storage.guard_close(connection, order)
    serialized = json.dumps(order, ensure_ascii=False)
    if is_postgres_enabled():
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {TABLE_NAME}(order_id, data, updated_at)
                VALUES (%s, %s::jsonb, NOW())
                ON CONFLICT(order_id) DO UPDATE SET
                    data = excluded.data,
                    updated_at = NOW()
                """,
                (order["external_order_id"], serialized),
            )
        return

    connection.execute(
        f"""
        INSERT INTO {TABLE_NAME}(order_id, data, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(order_id) DO UPDATE SET
            data = excluded.data,
            updated_at = CURRENT_TIMESTAMP
        """,
        (order["external_order_id"], serialized),
    )


def ensure_order_display_title(order: dict[str, Any]) -> dict[str, Any]:
    """Fill a missing generated title from the server-owned order number.

    Actor-created orders are normalized before their number is allocated.  A
    short-lived production bug therefore stored ``"Заявка № "`` even though
    ``id`` and ``external_order_id`` already contained the generated number.
    Repair that narrow case on reads as well as fixing new writes, so affected
    orders display correctly without a destructive database migration.
    """
    order_number = str(
        order.get("external_order_id") or order.get("id") or ""
    ).strip()
    title = str(order.get("title") or "").strip()
    if order_number and title in {"", "Заявка №"}:
        repaired = dict(order)
        repaired["title"] = f"Заявка № {order_number}"
        return repaired
    return order


def list_orders() -> list[dict[str, Any]]:
    init_db()
    if is_postgres_enabled():
        with db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT data FROM {TABLE_NAME} ORDER BY updated_at DESC"
                )
                rows = cursor.fetchall()
        return [
            ensure_order_display_title(
                row[0] if isinstance(row[0], dict) else json.loads(row[0])
            )
            for row in rows
            if not ((row[0] if isinstance(row[0], dict) else json.loads(row[0])).get("moderation_parent_id"))
            or (row[0] if isinstance(row[0], dict) else json.loads(row[0])).get("moderation_state") == "pending"
        ]

    with db_connection() as connection:
        rows = connection.execute(
            f"SELECT data FROM {TABLE_NAME} ORDER BY updated_at DESC"
        ).fetchall()
    return [ensure_order_display_title(json.loads(row[0])) for row in rows
            if not json.loads(row[0]).get("moderation_parent_id")
            or json.loads(row[0]).get("moderation_state") == "pending"]


def get_order(order_id: str) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        return read_order_in_connection(connection, order_id)


def read_order_in_connection(
    connection: Any,
    order_id: str,
    *,
    for_update: bool = False,
) -> dict[str, Any] | None:
    if is_postgres_enabled():
        lock_clause = " FOR UPDATE" if for_update else ""
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT data FROM {TABLE_NAME}
                WHERE order_id = %s OR data->>'id' = %s
                LIMIT 1{lock_clause}
                """,
                (order_id, order_id),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return ensure_order_display_title(
            row[0] if isinstance(row[0], dict) else json.loads(row[0])
        )

    row = connection.execute(
        f"SELECT data FROM {TABLE_NAME} WHERE order_id = ? LIMIT 1",
        (order_id,),
    ).fetchone()
    return None if row is None else ensure_order_display_title(json.loads(row[0]))


def check_database_health() -> str:
    with db_connection() as connection:
        if is_postgres_enabled():
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                row = cursor.fetchone()
        else:
            row = connection.execute("SELECT 1").fetchone()
    if not row or int(row[0]) != 1:
        raise RuntimeError("database health check failed")
    return "postgres" if is_postgres_enabled() else "sqlite"


def bounded_text(
    value: Any,
    field: str,
    *,
    max_length: int,
    required: bool = False,
) -> str:
    if isinstance(value, (dict, list, tuple, set)):
        raise ValueError(f"{field} must be text")
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{field} is required")
    if len(text) > max_length:
        raise ValueError(f"{field} is too long")
    if any(ord(character) < 32 and character not in "\t\n" for character in text):
        raise ValueError(f"{field} contains control characters")
    return text


def bounded_integer(
    value: Any,
    field: str,
    *,
    minimum: int,
    maximum: int,
) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must be an integer") from error
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{field} must be an integer")
    if not minimum <= parsed <= maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    return parsed


def require_performer_rate(order: dict[str, Any]) -> None:
    rates = [order.get(field) for field in ("price_per_hour", "price_regular", "price_state")]
    if not any(isinstance(rate, int) and not isinstance(rate, bool) and 0 < rate <= 1_000_000_000 for rate in rates):
        raise ValueError("Укажите положительную ставку исполнителя за час или смену")


def _validate_app_order_start(scheduled_at: datetime) -> None:
    now = datetime.now(timezone.utc)
    if scheduled_at <= now:
        raise ValueError("Дата и время уже прошли. Укажите новые.")
    if scheduled_at - now < timedelta(hours=1):
        raise ValueError("Выберите время не раньше чем через час.")


def normalize_external_order(
    payload: dict[str, Any],
    *,
    created_by: str | None = None,
    created_by_role: str | None = None,
    require_order_number: bool = True,
) -> dict[str, Any]:
    order_data = payload.get("order_data")
    if not isinstance(order_data, dict):
        raise ValueError("order_data is required")

    completion_date = order_data.get("completion_date")
    if not isinstance(completion_date, dict):
        raise ValueError("order_data.completion_date is required")

    loaders = order_data.get("loaders")
    if not isinstance(loaders, dict):
        raise ValueError("order_data.loaders is required")

    info = order_data.get("info")
    if not isinstance(info, dict):
        raise ValueError("order_data.info is required")

    order_number = bounded_text(
        order_data.get("order_number"),
        "order_data.order_number",
        max_length=120,
        required=require_order_number,
    )
    if any(ord(character) < 32 for character in order_number):
        raise ValueError("order_data.order_number contains control characters")

    additional = info.get("additional", "")
    if isinstance(additional, (list, dict)):
        additional = json.dumps(additional, ensure_ascii=False)
    additional = bounded_text(
        str(additional).replace("\\xa0", " "),
        "order_data.info.additional",
        max_length=2000,
    )

    raw_national = order_data.get("national", order_data.get("nationality"))
    if raw_national in (True, "yes", "ru", "rf", "russian"):
        national = "yes"
    elif raw_national in (False, "no", "non_ru", "non-rf", "foreign"):
        national = "no"
    elif "Только РФ" in additional or "RF only" in additional:
        national = "yes"
    elif "Только не РФ" in additional or "non-RF only" in additional:
        national = "no"
    else:
        national = "every"
    address = bounded_text(
        info.get("address") or info.get("address_street") or "Адрес не указан",
        "order_data.info.address",
        max_length=500,
        required=True,
    )

    source = str(payload.get("source") or "external").strip().lower()
    if source not in PUBLIC_ORDER_SOURCES:
        raise ValueError("unsupported order source")

    scheduled_at = bounded_text(
        completion_date.get("date"),
        "order_data.completion_date.date",
        max_length=80,
        required=True,
    )
    if created_by is not None:
        try:
            parsed_schedule = datetime.fromisoformat(
                scheduled_at.replace("Z", "+00:00")
            )
        except ValueError as error:
            raise ValueError("scheduled date must be ISO 8601") from error
        if parsed_schedule.tzinfo is None:
            raise ValueError("scheduled date must include a timezone")
        _validate_app_order_start(parsed_schedule)
    workers_count = bounded_integer(
        loaders.get("loader_count"),
        "order_data.loaders.loader_count",
        minimum=1,
        maximum=100,
    )
    raw_hours = order_data.get("hours")
    if raw_hours in (None, ""):
        raw_hours = order_data.get("min_time", 4)
    hours = bounded_integer(
        raw_hours,
        "order_data.hours",
        minimum=1,
        maximum=24,
    )
    min_time = bounded_integer(
        order_data.get("min_time", hours),
        "order_data.min_time",
        minimum=1,
        maximum=24,
    )
    order = {
        "id": order_number,
        "title": f"Заявка № {order_number}",
        "address": address,
        "workers_count": workers_count,
        "hours": hours,
        "description": bounded_text(
            order_data.get("note"),
            "order_data.note",
            max_length=800,
        ),
        "client_email": bounded_text(
            payload.get("client_email"),
            "client_email",
            max_length=254,
        ),
        "client_phone": bounded_text(
            payload.get("client_phone"),
            "client_phone",
            max_length=40,
        ),
        "scheduled_at": scheduled_at,
        "city": bounded_text(
            payload.get("city")
            or order_data.get("city")
            or info.get("city")
            or info.get("address_city")
            or city_from_address(address),
            "city",
            max_length=120,
        ),
        "source": source,
        "source_system": bounded_text(
            payload.get("source_system")
            or ("gpm-app" if source == "manual" else "workstaff"),
            "source_system",
            max_length=80,
            required=True,
        ),
        "source_instance": (
            bounded_text(payload.get("source_instance"), "source_instance", max_length=200)
            if created_by is None else ""
        ),
        "external_order_id": order_number,
        "metro": info.get("metro_station"),
        "national": national,
        "min_time": min_time,
        "price_per_hour": (
            bounded_integer(order_data["price_per_hour"], "order_data.price_per_hour", minimum=0, maximum=1_000_000_000)
            if order_data.get("price_per_hour") not in (None, "") else None
        ),
        "price_regular": (
            bounded_integer(order_data["price_regular"], "order_data.price_regular", minimum=0, maximum=1_000_000_000)
            if order_data.get("price_regular") not in (None, "") else None
        ),
        "price_state": (
            bounded_integer(order_data["price_state"], "order_data.price_state", minimum=0, maximum=1_000_000_000)
            if order_data.get("price_state") not in (None, "") else None
        ),
        "individual_price": (
            bounded_integer(order_data["individual_price"], "order_data.individual_price", minimum=0, maximum=1_000_000_000)
            if order_data.get("individual_price") not in (None, "") else None
        ),
        "legal_price": (
            bounded_integer(order_data["legal_price"], "order_data.legal_price", minimum=0, maximum=1_000_000_000)
            if order_data.get("legal_price") not in (None, "") else None
        ),
        "nationality": (
            "ru" if national == "yes" else "non_ru" if national == "no" else "any"
        ),
        "worker_category": order_data.get("worker_category", "loader"),
        "work_mode": order_data.get("work_mode", "rate"),
        "shift_description": order_data.get("shift_description"),
        "telegram_username": str(payload.get("telegram_username") or "").replace("@", ""),
        "logist_phone": bounded_text(
            payload.get("logist_phone"),
            "logist_phone",
            max_length=40,
        ),
        "logist_account_id": "",
        "timezone": order_data.get("timezone", "Europe/Moscow"),
        "additional_info": additional,
        "address_street": info.get("address_street") or address,
        "address_number": info.get("address_number") or "0",
        "address_lat": info.get("address_lat") or 0,
        "address_lon": info.get("address_lon") or 0,
        "status": "NEW",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": created_by,
        "created_by_role": created_by_role,
        "assigned_worker_ids": [],
        "applications": [],
    }
    if order["work_mode"] not in {"rate", "shift"}:
        raise ValueError("invalid work_mode")
    require_performer_rate(order)
    return order


def merge_existing_workflow_state(
    incoming: dict[str, Any],
    existing: dict[str, Any] | None,
) -> dict[str, Any]:
    if not existing:
        return incoming

    existing_instance = str(existing.get("source_instance") or "")
    incoming_instance = str(incoming.get("source_instance") or "")
    if existing_instance and incoming_instance != existing_instance:
        raise HTTPException(status_code=409, detail="CRM source instance mismatch")

    merged = dict(incoming)
    for field in ("_decline_history", "_crm_lifecycle", "_alert_events", "_sync_incident"):
        if field in existing:
            merged[field] = existing[field]
    for field in WORKFLOW_FIELDS:
        if field in existing:
            merged[field] = existing[field]
    # Only the explicitly identified test CRM opts into the new active-content
    # behavior. Legacy/other CRM publishers keep their pre-release semantics.
    current_status = str(existing.get("status") or "").strip().upper()
    test_crm = (
        incoming_instance == CRM_SYNC_INSTANCE
        and incoming.get("source_system") == "workstaff"
        and incoming.get("source") in {"external", "crm"}
    )
    if current_status in {"CONVERTED", "JUNK"} or (current_status != "NEW" and not test_crm):
        for field in ORDER_DRAFT_EDITABLE_FIELDS:
            if field in existing:
                merged[field] = existing[field]
    if len(existing.get("assigned_worker_ids") or []) > int(merged.get("workers_count") or 1):
        raise HTTPException(status_code=409, detail="worker count cannot be lower than assigned workers")
    if order_changes.STATE in existing:
        merged[order_changes.STATE] = existing[order_changes.STATE]
    merged["logist_account_id"] = existing.get("logist_account_id") or incoming.get("logist_account_id", "")
    for field in ("created_at", "created_by", "created_by_role"):
        if existing.get(field) not in (None, ""):
            merged[field] = existing[field]
    return merged


def _visible_worker_rating(review: dict[str, Any]) -> dict[str, Any]:
    from app.worker_ratings import visible_review
    return visible_review(review)


def order_application_view(application: dict[str, Any]) -> dict[str, Any]:
    visible = {key: application[key] for key in (
        "id", "order_id", "worker_id", "worker_name", "status",
        "created_at", "decided_at", "decided_by", "decision_reason",
    ) if key in application}
    confirmation_status = assignment_confirmation.public_status(application)
    if confirmation_status:
        visible["assignment_confirmation_status"] = confirmation_status
    return visible


def public_order_worker(worker: dict[str, Any]) -> dict[str, Any]:
    visible = {key: worker[key] for key in (
        "id", "display_name", "full_name", "rating", "rating_summary",
    ) if key in worker}
    if worker.get("identity_status") == "verified" or worker.get("passport_verified") is True:
        visible["passport_verified"] = True
    if worker.get("npd_status") == "verified" or worker.get("self_employed_verified") is True:
        visible["self_employed_verified"] = True
    return visible


def shared_order(order):
    # Private operations data must never reach the CRM export or other workers.
    return {key: value for key, value in order.items()
            if key not in {"_decline_history", "_crm_lifecycle", "_alert_events", "_sync_incident"}}


def order_for_user(order: dict[str, Any], user: dict[str, Any], *, staff=False) -> dict[str, Any]:
    role = str(user.get("role") or "")
    visible = shared_order(order)
    if order_lifecycle.paused(order):
        visible["cancellation_state"] = order["_crm_lifecycle"]["state"]
    if role == "logist" and staff and order.get("_sync_incident"):
        visible["crm_issue"] = order["_sync_incident"]["kind"]
    visible.pop("source_payload", None)
    visible.pop(order_changes.STATE, None)
    visible.pop("terms_changed_at", None)
    changed_at = order_changes.changed_at(order)
    if changed_at:
        visible["terms_changed_at"] = changed_at
    if role != "logist":
        visible.pop("pending_moderation_id", None)
        visible.pop("publication_review_hold", None)
    assigned = [str(item) for item in order.get("assigned_worker_ids") or []]
    applications = [
        dict(item)
        for item in order.get("applications") or []
        if isinstance(item, dict)
    ]
    visible["assigned_count"] = len(assigned)
    if role in {"client", "logist"}:
        visible["applications"] = [order_application_view(application) for application in applications]
        if staff and role == "logist":
            for item in visible["applications"]:
                entry = order.get("_decline_history", {}).get(str(item.get("id")))
                if entry and item.get("worker_id") == entry["worker_id"]:
                    item["decline_note"] = entry["reason"]
        if "assigned_workers" in visible:
            visible["assigned_workers"] = [
                public_order_worker(worker) for worker in order.get("assigned_workers") or []
                if isinstance(worker, dict)
            ]
        visible["unrated_worker_ids"] = sorted(worker_ratings.workers_without_review(order))
    if role == "worker":
        account_id = str(user.get("sub") or "")
        own_application = next(
            (
                item
                for item in applications
                if str(item.get("worker_id") or "") == account_id
            ),
            None,
        )
        visible["worker_application_status"] = (
            str(own_application.get("status") or "") or None
            if own_application is not None
            else None
        )
        visible["is_assigned_to_worker"] = account_id in assigned
        visible["terms_revision"] = order_changes.revision(order)
        worker_notice = order_changes.notice(order, account_id)
        if worker_notice:
            visible["worker_order_change"] = worker_notice
        if account_id in assigned:
            confirmation = assignment_confirmation.pending(order, account_id)
            if confirmation is not None:
                visible["worker_assignment_confirmation"] = {"revision": confirmation["revision"]}
            if own_application:
                visible["assignment_confirmation_status"] = assignment_confirmation.public_status(own_application)
        visible.pop("applications", None)
        visible.pop("assigned_worker_ids", None)
        visible.pop("assigned_workers", None)
        own_review = (order.get("worker_reviews") or {}).get(account_id)
        visible["worker_reviews"] = (
            {account_id: _visible_worker_rating(own_review)}
            if isinstance(own_review, dict) else {}
        )
        for field in (
            "client_email",
            "client_phone",
            "telegram_username",
            "logist_phone",
            "logist_account_id",
            "created_by",
            "created_by_role",
        ):
            visible.pop(field, None)
    elif role == "client":
        visible["can_rate_workers"] = (
            order.get("status") == "DONE_PENDING"
            and worker_ratings.client_can_rate_order(order, user)
        )
        visible.pop("logist_account_id", None)
        visible.pop("worker_reviews", None)
    return visible


def orders_for_user(
    orders: list[dict[str, Any]],
    user: dict[str, Any],
    *,
    profile: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    role = str(user.get("role") or "")
    orders = [order for order in orders if not order.get("moderation_parent_id")
              or (role == "logist" and order.get("moderation_state") == "pending")]
    username = str(user.get("sub") or "")
    if role == "client":
        orders = [order for order in orders if order.get("created_by") == username]
    elif role == "logist" and not logist_admin.is_admin_actor(user, profile):
        orders = [
            order
            for order in orders
            if logist_owns_order(order, user, profile=profile)
        ]
    elif role == "worker":
        account_id = str(user.get("sub") or "")
        orders = [
            order
            for order in orders
            if order_changes.notice(order, account_id)
            or worker_can_discover_order(order, profile)
            or (
                order_changes.STATE in order and order.get("status") in order_changes.ACTIVE
                and (_worker_application(order, account_id) or {}).get("status") == "PENDING"
            )
            or (
                account_id in [
                    str(item) for item in order.get("assigned_worker_ids") or []
                ]
                and str(order.get("status") or "")
                in {"PROCESSED", "IN_PROCESS", "DONE_PENDING", "CONVERTED"}
            )
        ]
    staff = role == "logist" and (profile or {}).get("is_gpm_company_logist") is True
    return [order_for_user(order, user, staff=staff) for order in orders]


def worker_decline_history(worker_id, user):
    profile = get_account_profile(user)
    if user.get("role") != "logist" or profile.get("is_gpm_company_logist") is not True:
        return []
    admin = logist_admin.is_admin_actor(user, profile)
    entries = []
    for order in list_orders():
        if order.get("moderation_parent_id") or not order.get("_decline_history"):
            continue
        if not admin and not logist_owns_order(order, user, profile=profile):
            continue
        for item in order["_decline_history"].values():
            if item["worker_id"] == worker_id:
                entries.append({"order_id": order["id"], "reason": item["reason"],
                                "decided_at": item["decided_at"], "minutes_left": item["minutes_left"]})
    return sorted(entries, key=lambda row: row["decided_at"], reverse=True)[:50]


def enrich_order_worker_profiles(
    orders: list[dict[str, Any]], *, include_staff_details: bool = False,
) -> list[dict[str, Any]]:
    summaries: dict[str, dict[str, Any] | None] = {}
    for order in orders:
        for application in order.get("applications") or []:
            worker_id = str(application.get("worker_id") or "")
            if worker_id not in summaries:
                summaries[worker_id] = worker_summary(worker_id)
            worker = summaries[worker_id] or {}
            application["worker"] = worker if include_staff_details else public_order_worker(worker)
        assigned_workers = []
        for assigned_id in order.get("assigned_worker_ids") or []:
            worker_id = str(assigned_id)
            if worker_id not in summaries:
                summaries[worker_id] = worker_summary(worker_id)
            worker = summaries[worker_id]
            if worker is not None:
                assigned_workers.append(public_order_worker(worker))
        order["assigned_workers"] = assigned_workers
    return orders


ATTENDANCE_CHALLENGE_SELECT_FIELDS = """
    challenge_id, order_id, worker_account_id, action, token_hash,
    request_code_hash, completion_code_hash, verifier_mode, expires_at,
    verifier_confirmed_at, verifier_identity, used_at, created_at
"""

ATTENDANCE_SELECT_FIELDS = """
    attendance_id, order_id, worker_account_id, check_in_at,
    check_in_confirmed_at, check_in_confirmed_by, check_out_at,
    check_out_confirmed_at, check_out_confirmed_by, created_at, updated_at
"""


def _attendance_secret_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _attendance_action_label(action: str) -> str:
    return "приход" if action == "check_in" else "уход"


def _attendance_verifier_mode(order: dict[str, Any]) -> str:
    if (
        str(order.get("created_by_role") or "") == "client"
        and str(order.get("created_by") or "")
    ):
        return "authenticated_client"
    return "guest_code"


def _attendance_challenge_from_row(row: Any) -> dict[str, Any]:
    return {
        "challenge_id": str(row[0]),
        "order_id": str(row[1]),
        "worker_account_id": str(row[2]),
        "action": str(row[3]),
        "token_hash": str(row[4]),
        "request_code_hash": str(row[5]),
        "completion_code_hash": str(row[6] or ""),
        "verifier_mode": str(row[7]),
        "expires_at": parse_db_datetime(row[8]),
        "verifier_confirmed_at": parse_db_datetime(row[9]),
        "verifier_identity": str(row[10] or ""),
        "used_at": parse_db_datetime(row[11]),
        "created_at": parse_db_datetime(row[12]),
    }


def _attendance_from_row(row: Any) -> dict[str, Any]:
    def timestamp(index: int) -> str | None:
        parsed = parse_db_datetime(row[index])
        return serialize_datetime(parsed) if parsed is not None else None

    check_in_at = timestamp(3)
    check_out_at = timestamp(6)
    status = "completed" if check_out_at else "checked_in" if check_in_at else "not_started"
    duration_minutes = None
    parsed_in = parse_db_datetime(row[3])
    parsed_out = parse_db_datetime(row[6])
    if parsed_in is not None and parsed_out is not None:
        duration_minutes = max(0, round((parsed_out - parsed_in).total_seconds() / 60))
    return {
        "attendance_id": str(row[0]),
        "order_id": str(row[1]),
        "worker_account_id": str(row[2]),
        "status": status,
        "check_in_at": check_in_at,
        "check_in_confirmed_at": timestamp(4),
        "check_in_confirmed_by": str(row[5] or ""),
        "check_out_at": check_out_at,
        "check_out_confirmed_at": timestamp(7),
        "check_out_confirmed_by": str(row[8] or ""),
        "duration_minutes": duration_minutes,
        "created_at": timestamp(9),
        "updated_at": timestamp(10),
    }


def _read_attendance_in_connection(
    connection: Any,
    order_id: str,
    worker_account_id: str,
    *,
    for_update: bool = False,
) -> dict[str, Any] | None:
    if not _is_sqlite_connection(connection):
        lock_clause = " FOR UPDATE" if for_update else ""
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {ATTENDANCE_SELECT_FIELDS}
                FROM {ATTENDANCE_TABLE_NAME}
                WHERE order_id = %s AND worker_account_id = %s{lock_clause}
                """,
                (order_id, worker_account_id),
            )
            row = cursor.fetchone()
    else:
        row = connection.execute(
            f"""
            SELECT {ATTENDANCE_SELECT_FIELDS}
            FROM {ATTENDANCE_TABLE_NAME}
            WHERE order_id = ? AND worker_account_id = ?
            """,
            (order_id, worker_account_id),
        ).fetchone()
    return _attendance_from_row(row) if row is not None else None


def _read_attendance_challenge(
    connection: Any,
    *,
    secret_kind: str,
    secret_value: str,
    for_update: bool = False,
) -> dict[str, Any] | None:
    columns = {
        "token": "token_hash",
        "request_code": "request_code_hash",
        "completion_code": "completion_code_hash",
    }
    column = columns.get(secret_kind)
    if column is None:
        raise ValueError("unsupported attendance secret kind")
    digest = _attendance_secret_hash(secret_value.strip())
    if not _is_sqlite_connection(connection):
        lock_clause = " FOR UPDATE" if for_update else ""
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {ATTENDANCE_CHALLENGE_SELECT_FIELDS}
                FROM {ATTENDANCE_CHALLENGES_TABLE_NAME}
                WHERE {column} = %s
                LIMIT 1{lock_clause}
                """,
                (digest,),
            )
            row = cursor.fetchone()
    else:
        row = connection.execute(
            f"""
            SELECT {ATTENDANCE_CHALLENGE_SELECT_FIELDS}
            FROM {ATTENDANCE_CHALLENGES_TABLE_NAME}
            WHERE {column} = ? LIMIT 1
            """,
            (digest,),
        ).fetchone()
    return _attendance_challenge_from_row(row) if row is not None else None


def _unique_attendance_code(
    connection: Any,
    column: str,
    *,
    alphabet: str,
    length: int,
) -> str:
    if column not in {"request_code_hash", "completion_code_hash"}:
        raise ValueError("unsupported attendance code column")
    for _ in range(20):
        code = "".join(secrets.choice(alphabet) for _ in range(length))
        digest = _attendance_secret_hash(code)
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT 1 FROM {ATTENDANCE_CHALLENGES_TABLE_NAME} WHERE {column} = %s LIMIT 1",
                    (digest,),
                )
                exists = cursor.fetchone() is not None
        else:
            exists = (
                connection.execute(
                    f"SELECT 1 FROM {ATTENDANCE_CHALLENGES_TABLE_NAME} WHERE {column} = ? LIMIT 1",
                    (digest,),
                ).fetchone()
                is not None
            )
        if not exists:
            return code
    raise RuntimeError("could not allocate a unique attendance code")


def _worker_name_in_connection(connection: Any, account_id: str) -> str:
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT a.username, p.data
                FROM {ACCOUNTS_TABLE_NAME} a
                LEFT JOIN {PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
                WHERE a.account_id = %s
                """,
                (account_id,),
            )
            row = cursor.fetchone()
    else:
        row = connection.execute(
            f"""
            SELECT a.username, p.data
            FROM {ACCOUNTS_TABLE_NAME} a
            LEFT JOIN {PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
            WHERE a.account_id = ?
            """,
            (account_id,),
        ).fetchone()
    if row is None:
        return "Исполнитель"
    return str(_profile_from_row((row[1],)).get("display_name") or row[0] or "Исполнитель")


def create_attendance_challenge(
    order_id: str,
    user: dict[str, Any],
    *,
    public_api_url: str,
) -> dict[str, Any]:
    require_role(user, "worker")
    current_order = get_order(order_id) or {}
    if current_order.get("crew_leader_sync_blocked"):
        raise HTTPException(409, current_order["crew_leader_sync_blocked"])
    if crew_storage.protected(current_order):
        return crew_flow.presence(order_id, user, public_api_url=public_api_url)
    init_db()
    worker_account_id = str(user.get("sub") or "")
    now = utc_now()
    expires_at = now + ATTENDANCE_CHALLENGE_TTL
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        order = read_order_in_connection(connection, order_id, for_update=True)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        if crew_storage.protected(order) or order.get("crew_leader_sync_managed"):
            raise HTTPException(409, order.get("crew_leader_sync_blocked") or "Обновите заявку и повторите отметку через QR-табель")
        order_changes.require_review(order, worker_account_id)
        assignment_confirmation.require_confirmed(order, worker_account_id)
        assigned = [str(item) for item in order.get("assigned_worker_ids") or []]
        if worker_account_id not in assigned:
            raise HTTPException(status_code=403, detail="worker is not assigned to this order")
        if str(order.get("status") or "") in {"JUNK", "CONVERTED"}:
            raise HTTPException(status_code=409, detail="order is already closed")
        attendance = _read_attendance_in_connection(
            connection,
            str(order.get("id") or order_id),
            worker_account_id,
            for_update=True,
        )
        if attendance is None or attendance["check_in_at"] is None:
            action = "check_in"
            crew_storage.require_attendance_time(order, action, event_at=now)
        elif attendance["check_out_at"] is None:
            action = "check_out"
        else:
            raise HTTPException(status_code=409, detail="attendance is already completed")

        canonical_order_id = str(order.get("id") or order_id)
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
                    SET expires_at = %s
                    WHERE order_id = %s AND worker_account_id = %s
                      AND action = %s AND used_at IS NULL AND expires_at > %s
                    """,
                    (now, canonical_order_id, worker_account_id, action, now),
                )
        else:
            connection.execute(
                f"""
                UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
                SET expires_at = ?
                WHERE order_id = ? AND worker_account_id = ?
                  AND action = ? AND used_at IS NULL AND expires_at > ?
                """,
                (
                    serialize_datetime(now),
                    canonical_order_id,
                    worker_account_id,
                    action,
                    serialize_datetime(now),
                ),
            )

        token = secrets.token_urlsafe(32)
        request_code = _unique_attendance_code(
            connection,
            "request_code_hash",
            alphabet="ABCDEFGHJKLMNPQRSTUVWXYZ23456789",
            length=8,
        )
        challenge_id = str(uuid4())
        verifier_mode = _attendance_verifier_mode(order)
        values = (
            challenge_id,
            canonical_order_id,
            worker_account_id,
            action,
            _attendance_secret_hash(token),
            _attendance_secret_hash(request_code),
            verifier_mode,
            expires_at,
            now,
        )
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO {ATTENDANCE_CHALLENGES_TABLE_NAME}(
                        challenge_id, order_id, worker_account_id, action,
                        token_hash, request_code_hash, verifier_mode,
                        expires_at, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    values,
                )
            connection.commit()
        else:
            connection.execute(
                f"""
                INSERT INTO {ATTENDANCE_CHALLENGES_TABLE_NAME}(
                    challenge_id, order_id, worker_account_id, action,
                    token_hash, request_code_hash, verifier_mode,
                    expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (*values[:-2], serialize_datetime(expires_at), serialize_datetime(now)),
            )
    confirmation_url = (
        f"{public_api_url.rstrip('/')}/attendance/confirm/{token}"
    )
    return {
        "challenge_id": challenge_id,
        "order_id": canonical_order_id,
        "action": action,
        "action_label": _attendance_action_label(action),
        "verifier_mode": verifier_mode,
        "confirmation_url": confirmation_url,
        "request_code": request_code,
        "expires_at": serialize_datetime(expires_at),
        "expires_in_seconds": int(ATTENDANCE_CHALLENGE_TTL.total_seconds()),
    }


def _validate_live_attendance_challenge(challenge: dict[str, Any] | None) -> dict[str, Any]:
    if challenge is None:
        raise HTTPException(status_code=404, detail="attendance confirmation not found")
    if challenge["used_at"] is not None:
        raise HTTPException(status_code=409, detail="attendance confirmation already used")
    expires_at = challenge["expires_at"]
    if expires_at is None or utc_now() >= expires_at:
        raise HTTPException(status_code=410, detail="attendance confirmation expired")
    return challenge


def _locked_live_attendance_challenge(connection: Any, *, secret_kind: str, secret_value: str) -> dict[str, Any]:
    found = _validate_live_attendance_challenge(
        _read_attendance_challenge(connection, secret_kind=secret_kind, secret_value=secret_value)
    )
    order = read_order_in_connection(connection, found["order_id"], for_update=True)
    if order is None or order.get("status") not in {"PROCESSED", "IN_PROCESS"}:
        raise HTTPException(status_code=409, detail="order is not accepting attendance")
    challenge = _validate_live_attendance_challenge(
        _read_attendance_challenge(connection, secret_kind=secret_kind, secret_value=secret_value, for_update=True)
    )
    crew_storage.require_attendance_time(order, challenge["action"], event_at=challenge["created_at"])
    return challenge


def _complete_attendance_event_in_connection(
    connection: Any,
    challenge: dict[str, Any],
    *,
    confirmer: str,
    event_at: datetime | None = None,
    _crew_member: bool = False,
) -> dict[str, Any]:
    if not _crew_member and crew_confirmation.for_challenge(connection, challenge["challenge_id"]):
        return crew_confirmation.complete(connection, challenge, confirmer)
    now = utc_now()
    event_at = event_at or now
    order_id = challenge["order_id"]
    worker_account_id = challenge["worker_account_id"]
    order = read_order_in_connection(connection, order_id, for_update=True)
    if order is None or order.get("status") not in {"PROCESSED", "IN_PROCESS"}:
        raise HTTPException(status_code=409, detail="order is not accepting attendance")
    order_changes.require_review(order, worker_account_id)
    assignment_confirmation.require_confirmed(order, worker_account_id)
    assigned = [str(item) for item in order.get("assigned_worker_ids") or []]
    if worker_account_id not in assigned:
        raise HTTPException(status_code=403, detail="worker is not assigned to this order")
    existing = _read_attendance_in_connection(
        connection, order_id, worker_account_id, for_update=True
    )
    action = challenge["action"]
    crew_storage.require_attendance_time(order, action, event_at=event_at)
    if action == "check_in":
        if existing is not None and existing["check_in_at"] is not None:
            raise HTTPException(status_code=409, detail="worker is already checked in")
        attendance_id = str(uuid4())
        values = (
            attendance_id,
            order_id,
            worker_account_id,
            event_at,
            now,
            confirmer,
            now,
            now,
        )
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO {ATTENDANCE_TABLE_NAME}(
                        attendance_id, order_id, worker_account_id,
                        check_in_at, check_in_confirmed_at, check_in_confirmed_by,
                        created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    values,
                )
        else:
            connection.execute(
                f"""
                INSERT INTO {ATTENDANCE_TABLE_NAME}(
                    attendance_id, order_id, worker_account_id,
                    check_in_at, check_in_confirmed_at, check_in_confirmed_by,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    attendance_id,
                    order_id,
                    worker_account_id,
                    serialize_datetime(event_at),
                    serialize_datetime(now),
                    confirmer,
                    serialize_datetime(now),
                    serialize_datetime(now),
                ),
            )
    else:
        if existing is None or existing["check_in_at"] is None:
            raise HTTPException(status_code=409, detail="worker has not checked in")
        if existing["check_out_at"] is not None:
            raise HTTPException(status_code=409, detail="worker is already checked out")
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE {ATTENDANCE_TABLE_NAME}
                    SET check_out_at = %s, check_out_confirmed_at = %s,
                        check_out_confirmed_by = %s, updated_at = %s
                    WHERE order_id = %s AND worker_account_id = %s
                    """,
                    (event_at, now, confirmer, now, order_id, worker_account_id),
                )
        else:
            connection.execute(
                f"""
                UPDATE {ATTENDANCE_TABLE_NAME}
                SET check_out_at = ?, check_out_confirmed_at = ?,
                    check_out_confirmed_by = ?, updated_at = ?
                WHERE order_id = ? AND worker_account_id = ?
                """,
                (
                    serialize_datetime(event_at),
                    serialize_datetime(now),
                    confirmer,
                    serialize_datetime(now),
                    order_id,
                    worker_account_id,
                ),
            )
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
                SET used_at = %s
                WHERE challenge_id = %s
                """,
                (now, challenge["challenge_id"]),
            )
    else:
        connection.execute(
            f"""
            UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
            SET used_at = ? WHERE challenge_id = ?
            """,
            (serialize_datetime(now), challenge["challenge_id"]),
        )
    confirmer_account_id = (
        confirmer.split(":", 1)[1] if confirmer.startswith("client:") else None
    )
    record_audit_event_in_connection(
        connection,
        event_type=f"attendance_{action}",
        outcome="success",
        actor_account_id=confirmer_account_id,
        actor_username=confirmer,
        target_type="order_attendance",
        target_id=f"{order_id}:{worker_account_id}",
        details={
            "order_id": order_id,
            "worker_account_id": worker_account_id,
            "action": action,
            "challenge_id": challenge["challenge_id"],
        },
    )
    attendance = _read_attendance_in_connection(
        connection, order_id, worker_account_id
    )
    if attendance is None:
        raise RuntimeError("attendance row was not created")
    if action == "check_out":
        started = parse_db_datetime(attendance["check_in_at"])
        ended = parse_db_datetime(attendance["check_out_at"])
        actual_hours = math.ceil(max(0, (ended - started).total_seconds()) / 3600)
        order["worker_hours"] = {**(order.get("worker_hours") or {}), worker_account_id: actual_hours}
        all_finished = all(
            (_read_attendance_in_connection(connection, order_id, worker_id) or {}).get("check_out_at")
            for worker_id in assigned
        )
        if all_finished:
            order["status"] = "DONE_PENDING"
        write_order_in_connection(connection, order)
        record_audit_event_in_connection(
            connection, event_type="order_attendance_completed", outcome="success",
            actor_account_id=worker_account_id, actor_username=confirmer,
            target_type="order", target_id=order_id,
            details={"worker_id": worker_account_id, "billable_hours": actual_hours, "all_finished": all_finished},
        )
    return attendance


def confirm_attendance_by_client(
    user: dict[str, Any],
    *,
    token: str = "",
    request_code: str = "",
) -> dict[str, Any]:
    require_role(user, "client")
    secret_kind = "token" if token.strip() else "request_code"
    secret_value = token.strip() or request_code.strip().upper()
    if not secret_value:
        raise HTTPException(status_code=422, detail="attendance token or code is required")
    init_db()
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        challenge = _locked_live_attendance_challenge(connection, secret_kind=secret_kind, secret_value=secret_value)
        if challenge["verifier_mode"] != "authenticated_client":
            raise HTTPException(
                status_code=409,
                detail="this order requires on-site guest confirmation",
            )
        order = read_order_in_connection(connection, challenge["order_id"])
        if order is None or str(order.get("created_by") or "") != str(user.get("sub") or ""):
            raise HTTPException(status_code=404, detail="attendance confirmation not found")
        now = utc_now()
        verifier = f"client:{user.get('sub') or ''}"
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
                    SET verifier_confirmed_at = %s, verifier_identity = %s
                    WHERE challenge_id = %s
                    """,
                    (now, verifier, challenge["challenge_id"]),
                )
        else:
            connection.execute(
                f"""
                UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
                SET verifier_confirmed_at = ?, verifier_identity = ?
                WHERE challenge_id = ?
                """,
                (serialize_datetime(now), verifier, challenge["challenge_id"]),
            )
        challenge["verifier_confirmed_at"] = now
        attendance = _complete_attendance_event_in_connection(
            connection, challenge, confirmer=verifier
        )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return attendance


def preview_attendance_for_client(
    user: dict[str, Any],
    *,
    token: str = "",
    request_code: str = "",
) -> dict[str, Any]:
    require_role(user, "client")
    secret_kind = "token" if token.strip() else "request_code"
    secret_value = token.strip() or request_code.strip().upper()
    if not secret_value:
        raise HTTPException(status_code=422, detail="attendance token or code is required")
    init_db()
    with db_connection() as connection:
        challenge = _validate_live_attendance_challenge(
            _read_attendance_challenge(
                connection,
                secret_kind=secret_kind,
                secret_value=secret_value,
            )
        )
        if challenge["verifier_mode"] != "authenticated_client":
            raise HTTPException(
                status_code=409,
                detail="this order requires on-site guest confirmation",
            )
        order = read_order_in_connection(connection, challenge["order_id"])
        if order is None or str(order.get("created_by") or "") != str(user.get("sub") or ""):
            raise HTTPException(status_code=404, detail="attendance confirmation not found")
        worker_name = _worker_name_in_connection(
            connection, challenge["worker_account_id"]
        )
    return {
        "order_id": challenge["order_id"],
        "order_title": str(order.get("title") or challenge["order_id"]),
        "worker_name": worker_name,
        "action": challenge["action"],
        "action_label": _attendance_action_label(challenge["action"]),
        "expires_at": serialize_datetime(challenge["expires_at"]),
        **crew_confirmation.preview(challenge["challenge_id"]),
    }


def guest_confirm_attendance(
    *,
    token: str = "",
    request_code: str = "",
) -> dict[str, Any]:
    secret_kind = "token" if token.strip() else "request_code"
    secret_value = token.strip() or request_code.strip().upper()
    if not secret_value:
        raise HTTPException(status_code=422, detail="attendance token or code is required")
    init_db()
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        challenge = _locked_live_attendance_challenge(connection, secret_kind=secret_kind, secret_value=secret_value)
        if challenge["verifier_mode"] != "guest_code":
            raise HTTPException(
                status_code=403,
                detail="open the GPM app to confirm this attendance event",
            )
        if challenge["verifier_confirmed_at"] is not None:
            raise HTTPException(status_code=409, detail="presence is already confirmed")
        completion_code = _unique_attendance_code(
            connection,
            "completion_code_hash",
            alphabet="0123456789",
            length=6,
        )
        now = utc_now()
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
                    SET completion_code_hash = %s, verifier_confirmed_at = %s,
                        verifier_identity = 'guest:on-site'
                    WHERE challenge_id = %s
                    """,
                    (
                        _attendance_secret_hash(completion_code),
                        now,
                        challenge["challenge_id"],
                    ),
                )
            connection.commit()
        else:
            connection.execute(
                f"""
                UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME}
                SET completion_code_hash = ?, verifier_confirmed_at = ?,
                    verifier_identity = 'guest:on-site'
                WHERE challenge_id = ?
                """,
                (
                    _attendance_secret_hash(completion_code),
                    serialize_datetime(now),
                    challenge["challenge_id"],
                ),
            )
        order = read_order_in_connection(connection, challenge["order_id"])
        worker_name = _worker_name_in_connection(
            connection, challenge["worker_account_id"]
        )
    return {
        "completion_code": completion_code,
        "action": challenge["action"],
        "action_label": _attendance_action_label(challenge["action"]),
        "order_title": str((order or {}).get("title") or challenge["order_id"]),
        "worker_name": worker_name,
        "expires_at": serialize_datetime(challenge["expires_at"]),
    }


def complete_guest_attendance_by_worker(
    user: dict[str, Any], completion_code: str
) -> dict[str, Any]:
    require_role(user, "worker")
    code = completion_code.strip()
    if len(code) != 6 or not code.isdigit():
        raise HTTPException(status_code=422, detail="confirmation code must contain 6 digits")
    init_db()
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        challenge = _locked_live_attendance_challenge(connection, secret_kind="completion_code", secret_value=code)
        if challenge["verifier_mode"] != "guest_code" or challenge["verifier_confirmed_at"] is None:
            raise HTTPException(status_code=409, detail="client has not confirmed presence")
        if challenge["worker_account_id"] != str(user.get("sub") or ""):
            raise HTTPException(status_code=409, detail="confirmation belongs to another worker")
        attendance = _complete_attendance_event_in_connection(
            connection, challenge, confirmer="guest:on-site"
        )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return attendance


def _user_can_view_attendance(order: dict[str, Any], user: dict[str, Any]) -> bool:
    role = str(user.get("role") or "")
    account_id = str(user.get("sub") or "")
    if role == "client":
        return str(order.get("created_by") or "") == account_id
    if role == "worker":
        return account_id in [str(item) for item in order.get("assigned_worker_ids") or []]
    if role == "logist":
        return logist_owns_order(order, user, profile=get_account_profile(user))
    return False


def list_order_attendance(order_id: str, user: dict[str, Any]) -> dict[str, Any]:
    init_db()
    with db_connection() as connection:
        order = read_order_in_connection(connection, order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        if not _user_can_view_attendance(order, user):
            raise HTTPException(status_code=403, detail="insufficient permissions")
        assigned = [str(item) for item in order.get("assigned_worker_ids") or []]
        if str(user.get("role") or "") == "worker":
            assigned = [str(user.get("sub") or "")]
        rows = []
        for worker_account_id in assigned:
            attendance = _read_attendance_in_connection(
                connection, str(order.get("id") or order_id), worker_account_id
            ) or {
                "attendance_id": "",
                "order_id": str(order.get("id") or order_id),
                "worker_account_id": worker_account_id,
                "status": "not_started",
                "check_in_at": None,
                "check_in_confirmed_at": None,
                "check_in_confirmed_by": "",
                "check_out_at": None,
                "check_out_confirmed_at": None,
                "check_out_confirmed_by": "",
                "duration_minutes": None,
            }
            attendance["worker_name"] = _worker_name_in_connection(
                connection, worker_account_id
            )
            rows.append(attendance)
    return {
        "order_id": str(order.get("id") or order_id),
        "verifier_mode": _attendance_verifier_mode(order),
        "attendance": rows,
    }


def public_attendance_confirmation_context(
    *,
    token: str = "",
    request_code: str = "",
) -> dict[str, Any]:
    secret_kind = "token" if token.strip() else "request_code"
    secret_value = token.strip() or request_code.strip().upper()
    if not secret_value:
        raise HTTPException(status_code=422, detail="attendance token or code is required")
    init_db()
    with db_connection() as connection:
        challenge = _validate_live_attendance_challenge(
            _read_attendance_challenge(
                connection,
                secret_kind=secret_kind,
                secret_value=secret_value,
            )
        )
        order = read_order_in_connection(connection, challenge["order_id"])
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        worker_name = _worker_name_in_connection(
            connection, challenge["worker_account_id"]
        )
    return {
        "action": challenge["action"],
        "action_label": _attendance_action_label(challenge["action"]),
        "verifier_mode": challenge["verifier_mode"],
        "order_title": str(order.get("title") or challenge["order_id"]),
        "worker_name": worker_name,
        "expires_at": serialize_datetime(challenge["expires_at"]),
        **crew_confirmation.preview(challenge["challenge_id"]),
        "already_confirmed": challenge["verifier_confirmed_at"] is not None,
    }


def _attendance_html_page(
    *,
    title: str,
    content: str,
    status_code: int = 200,
) -> HTMLResponse:
    document = f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="robots" content="noindex,nofollow">
  <title>{html.escape(title)}</title>
  <style>
    body {{ margin:0; background:#f5f5f5; color:#202124; font-family:Arial,sans-serif; }}
    main {{ max-width:520px; margin:0 auto; padding:24px 16px; }}
    .card {{ background:white; border-radius:16px; padding:24px; box-shadow:0 2px 10px #00000014; }}
    h1 {{ margin:0 0 18px; font-size:24px; }}
    p {{ line-height:1.45; }}
    .meta {{ padding:12px; border-radius:10px; background:#f1f3f4; margin:12px 0; }}
    .code {{ font-size:34px; font-weight:700; letter-spacing:7px; text-align:center; margin:22px 0; }}
    button {{ width:100%; border:0; border-radius:10px; padding:14px; font-size:16px; font-weight:700; background:#d71920; color:white; }}
    input {{ box-sizing:border-box; width:100%; border:1px solid #c9cdd2; border-radius:10px; padding:14px; font-size:20px; letter-spacing:3px; text-transform:uppercase; margin:10px 0 14px; }}
    .muted {{ color:#686d73; font-size:14px; }}
  </style>
</head>
<body><main><section class="card">{content}</section></main></body>
</html>"""
    return HTMLResponse(
        document,
        status_code=status_code,
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        },
    )


def _attendance_error_page(error: HTTPException) -> HTMLResponse:
    messages = {
        403: "Эту отметку необходимо подтвердить в приложении GPM.",
        404: "Код подтверждения не найден.",
        409: "Эта отметка уже подтверждена.",
        410: "Срок действия истек. Попросите грузчика создать новый код.",
        422: "Введите корректный код.",
    }
    message = messages.get(error.status_code, "Не удалось подтвердить отметку.")
    return _attendance_html_page(
        title="Подтверждение недоступно",
        status_code=error.status_code,
        content=(
            "<h1>Подтверждение недоступно</h1>"
            f"<p>{html.escape(message)}</p>"
            '<p class="muted">Закройте страницу и повторите попытку.</p>'
        ),
    )


def _attendance_confirmation_form(context: dict[str, Any], action_url: str) -> str:
    action_label = _attendance_action_label(context["action"])
    confirmed_label = "Уход подтвержден" if context["action"] == "check_out" else "Приход подтвержден"
    if context["verifier_mode"] != "guest_code":
        return (
            "<h1>Откройте приложение GPM</h1>"
            "<p>Эта заявка создана клиентом GPM. Подтвердите отметку "
            "через сканер в приложении.</p>"
        )
    if context["already_confirmed"]:
        return (
            f"<h1>{confirmed_label}</h1>"
            "<p>Код уже был выдан грузчику. Повторное подтверждение невозможно.</p>"
        )
    return f"""
      <h1>Подтвердить {action_label}</h1>
      <div class="meta"><strong>{html.escape(context['order_title'])}</strong><br>
      Исполнитель: {html.escape(context['worker_name'])}</div>
      <p>Убедитесь, что этот исполнитель действительно находится рядом с вами.</p>
      {crew_confirmation.guest_list_html(context)}
      <form method="post" action="{html.escape(action_url, quote=True)}">
        <button type="submit">Подтвердить {action_label}</button>
      </form>
      <p class="muted">После подтверждения появится одноразовый шестизначный код. Сообщите его исполнителю. Запрос действует 1 минуту.</p>
    """


def _attendance_completion_code_page(result: dict[str, Any]) -> HTMLResponse:
    confirmed_label = "Уход подтвержден" if result["action"] == "check_out" else "Приход подтвержден"
    return _attendance_html_page(
        title=confirmed_label,
        content=f"""
          <h1>{confirmed_label}</h1>
          <div class="meta"><strong>{html.escape(result['order_title'])}</strong><br>
          Исполнитель: {html.escape(result['worker_name'])}<br>
          Действие: {html.escape(result['action_label'])}</div>
          <p>Сообщите этот код исполнителю:</p>
          <div class="code">{html.escape(result['completion_code'])}</div>
          <p class="muted">Код одноразовый и действует в пределах одной минуты с момента создания запроса.</p>
        """,
    )


def normalized_phone_identity(value: Any) -> str:
    from app.phone_numbers import normalize_russian_phone
    try:
        return normalize_russian_phone(value)[2:]
    except ValueError:
        return ""


def normalized_city_identity(value: Any) -> str:
    city = " ".join(str(value or "").casefold().replace("ё", "е").split())
    for prefix in ("город ", "г. ", "г "):
        if city.startswith(prefix):
            city = city[len(prefix) :]
            break
    return city.strip(" .,\t\r\n")


def city_from_address(value: Any) -> str:
    first_part = str(value or "").split(",", 1)[0].strip()
    normalized_first_part = first_part.casefold().replace("ё", "е")
    for prefix in ("город ", "г. ", "г "):
        if normalized_first_part.startswith(prefix):
            return first_part[len(prefix) :].strip(" .\t\r\n")
    return ""


def order_city_identity(order: dict[str, Any]) -> str:
    return normalized_city_identity(
        order.get("city") or city_from_address(order.get("address"))
    )


def worker_profile_cities(profile: dict[str, Any] | None) -> set[str]:
    if profile is None:
        return set()
    raw_cities = profile.get("cities")
    if isinstance(raw_cities, list):
        values = raw_cities
    else:
        values = [profile.get("city")]
    return {
        normalized
        for value in values
        if (normalized := normalized_city_identity(value))
    }


def worker_matches_nationality_requirement(
    order: dict[str, Any],
    profile: dict[str, Any] | None,
) -> bool:
    requirement = order.get("national")
    if requirement is None:
        requirement = order.get("nationality")
    normalized = str(requirement or "").strip().lower()
    if requirement is True or normalized in {"yes", "ru", "rf", "russian"}:
        return (
            profile is not None
            and profile.get("nationality_recorded") is not False
            and profile.get("nationality") is True
        )
    # Only Russian citizenship can be required. Legacy no/non_ru means that
    # Russian citizenship is not required, without rewriting stored orders.
    return True


def worker_can_discover_order(
    order: dict[str, Any], profile: dict[str, Any] | None
) -> bool:
    if order.get("moderation_parent_id") or order_lifecycle.paused(order):
        return False
    if str(order.get("status") or "").upper() != "PROCESSED":
        return False
    order_city = order_city_identity(order)
    return bool(
        order_city
        and order_city in worker_profile_cities(profile)
        and worker_matches_nationality_requirement(order, profile)
    )


def logist_owns_order(
    order: dict[str, Any],
    user: dict[str, Any],
    *,
    profile: dict[str, Any] | None = None,
) -> bool:
    account_id = str(user.get("sub") or "")
    if logist_admin.is_admin_actor(user, profile):
        return True
    routed_account_id = str(order.get("logist_account_id") or "")
    if routed_account_id:
        return routed_account_id == account_id
    if (
        str(order.get("created_by_role") or "") == "logist"
        and str(order.get("created_by") or "") == account_id
    ):
        return True
    routed_phone = normalized_phone_identity(order.get("logist_phone"))
    current_phone = normalized_phone_identity((profile or {}).get("phone"))
    return bool(routed_phone and current_phone and routed_phone == current_phone)


def _active_logist_ids_for_phone(connection: Any, target_phone: str) -> list[str]:
    sqlite = _is_sqlite_connection(connection)
    phone = (
        "CASE WHEN json_valid(p.data) THEN json_extract(p.data, '$.phone') END"
        if sqlite else "p.data->>'phone'"
    )
    query = f"""
        SELECT a.account_id, {phone}
        FROM {ACCOUNTS_TABLE_NAME} a
        LEFT JOIN {PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
        WHERE a.role = 'logist' AND a.is_active = TRUE
    """
    if sqlite:
        rows = connection.execute(query).fetchall()
    else:
        with connection.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()
    return [
        str(account_id)
        for account_id, value in rows
        if normalized_phone_identity(value) == target_phone
    ]


def resolve_active_logist_account_id(logist_phone: Any) -> str:
    target_phone = normalized_phone_identity(logist_phone)
    if len(target_phone) != 10:
        raise ValueError("logist_phone must contain a valid Russian phone number")
    init_db()
    with db_connection() as connection:
        matches = _active_logist_ids_for_phone(connection, target_phone)
    if not matches:
        raise ValueError("logist_phone does not match an active GPM logist")
    if len(matches) > 1:
        raise ValueError("logist_phone matches more than one active GPM logist")
    return matches[0]


def require_role(user: dict[str, Any], *allowed_roles: str) -> None:
    if user.get("role") not in allowed_roles:
        raise HTTPException(status_code=403, detail="insufficient permissions")


def require_company_logist(user: dict[str, Any]) -> None:
    require_role(user, "logist")
    if get_account_profile(user).get("is_gpm_company_logist") is not True:
        raise HTTPException(status_code=403, detail="Раздел доступен только логистам Джи Пи Эм")


def validate_order_patch(
    order: dict[str, Any],
    patch: dict[str, Any],
    *,
    actor: dict[str, Any] | None,
    integration: bool,
    actor_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    allowed_fields = (
        WORKFLOW_FIELDS | ORDER_DRAFT_EDITABLE_FIELDS
        if integration
        else {"status"} | ORDER_DRAFT_EDITABLE_FIELDS
    )
    unknown_fields = set(patch) - allowed_fields
    if unknown_fields:
        raise HTTPException(
            status_code=422,
            detail=f"unsupported fields: {', '.join(sorted(unknown_fields))}",
        )

    normalized: dict[str, Any] = {}
    draft_fields = set(patch) & ORDER_DRAFT_EDITABLE_FIELDS
    current_status = str(order.get("status") or "").strip().upper()
    if draft_fields and current_status in {"CONVERTED", "JUNK"}:
        raise HTTPException(
            status_code=409,
            detail="closed order cannot be edited",
        )
    if (
        integration and draft_fields and current_status != "NEW"
        and order.get("source") in {"external", "crm"}
        and order.get("source_instance") != CRM_SYNC_INSTANCE
    ):
        raise HTTPException(status_code=409, detail="active CRM editing is enabled only for the test CRM")

    text_fields = {
        "title": (200, True),
        "description": (800, False),
        "address": (500, True),
        "city": (120, True),
        "metro": (120, False),
        "worker_category": (80, True),
        "shift_description": (800, False),
        "additional_info": (2000, False),
    }
    for field, (max_length, required) in text_fields.items():
        if field in patch:
            try:
                normalized[field] = bounded_text(
                    patch[field],
                    field,
                    max_length=max_length,
                    required=required,
                )
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error

    integer_fields = {
        "workers_count": (1, 100),
        "hours": (1, 24),
        "min_time": (1, 24),
    }
    for field, (minimum, maximum) in integer_fields.items():
        if field in patch:
            try:
                normalized[field] = bounded_integer(
                    patch[field],
                    field,
                    minimum=minimum,
                    maximum=maximum,
                )
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error

    if "workers_count" in normalized and normalized["workers_count"] < len(order.get("assigned_worker_ids") or []):
        raise HTTPException(status_code=409, detail="worker count cannot be lower than assigned workers")

    for field in (
        "price_per_hour",
        "price_regular",
        "price_state",
        "individual_price",
        "legal_price",
    ):
        if field in patch:
            if patch[field] in (None, ""):
                normalized[field] = None
                continue
            try:
                normalized[field] = bounded_integer(
                    patch[field],
                    field,
                    minimum=0,
                    maximum=1_000_000_000,
                )
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error

    if "scheduled_at" in patch:
        try:
            scheduled_at = bounded_text(
                patch["scheduled_at"],
                "scheduled_at",
                max_length=80,
                required=True,
            )
            parsed_schedule = datetime.fromisoformat(
                scheduled_at.replace("Z", "+00:00")
            )
            if parsed_schedule.tzinfo is None:
                raise ValueError("scheduled_at must include a timezone")
            if integration:
                seconds_until_start = (
                    parsed_schedule.astimezone(timezone.utc) - datetime.now(timezone.utc)
                ).total_seconds()
                if current_status == "NEW" and seconds_until_start < 30 * 60:
                    raise ValueError("scheduled_at must be at least 30 minutes ahead")
                if seconds_until_start > 366 * 24 * 60 * 60:
                    raise ValueError("scheduled_at must be within one year")
            elif current_status == "NEW":
                _validate_app_order_start(parsed_schedule)
            normalized["scheduled_at"] = scheduled_at
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    if "national" in patch:
        national = str(patch["national"] or "").strip().lower()
        if national not in {"yes", "no", "every"}:
            raise HTTPException(status_code=422, detail="invalid national value")
        normalized["national"] = national
        normalized["nationality"] = (
            "ru" if national == "yes" else "non_ru" if national == "no" else "any"
        )

    if "work_mode" in patch:
        work_mode = str(patch["work_mode"] or "").strip().lower()
        if work_mode not in {"rate", "shift"}:
            raise HTTPException(status_code=422, detail="invalid work_mode")
        normalized["work_mode"] = work_mode

    if "address" in normalized and normalized["address"] != order.get("address"):
        normalized.update(
            {
                "address_street": normalized["address"],
                "address_number": "0",
                "address_lat": 0,
                "address_lon": 0,
            }
        )

    if "status" in patch:
        status = str(patch["status"] or "").strip().upper()
        if status not in ORDER_STATUSES:
            raise HTTPException(status_code=422, detail="invalid order status")
        allowed_targets = ALLOWED_STATUS_TRANSITIONS.get(current_status, set())
        if status != current_status and status not in allowed_targets:
            raise HTTPException(status_code=409, detail="invalid order status transition")
        normalized["status"] = status

    if integration and "assigned_worker_ids" in patch:
        worker_ids = patch["assigned_worker_ids"]
        if not isinstance(worker_ids, list) or len(worker_ids) > 100:
            raise HTTPException(status_code=422, detail="invalid assigned_worker_ids")
        normalized["assigned_worker_ids"] = [
            str(worker_id)[:120]
            for worker_id in worker_ids
            if str(worker_id).strip()
        ]

    if integration and "applications" in patch:
        applications = patch["applications"]
        if not isinstance(applications, list) or len(applications) > 100:
            raise HTTPException(status_code=422, detail="invalid applications")
        if not all(isinstance(item, dict) for item in applications):
            raise HTTPException(status_code=422, detail="invalid applications")
        normalized["applications"] = applications

    if actor is not None:
        role = str(actor.get("role") or "")
        username = str(actor.get("sub") or "")
        target_status = normalized.get("status")
        if role == "logist":
            if not logist_owns_order(order, actor, profile=actor_profile):
                raise HTTPException(status_code=403, detail="insufficient permissions")
            if set(patch) & LOGIST_RESTRICTED_DRAFT_FIELDS:
                raise HTTPException(status_code=403, detail="insufficient permissions")
        elif role == "client":
            owns_order = order.get("created_by") == username
            allowed_transition = (
                current_status == "NEW"
                and (target_status in {"PROCESSED", "JUNK"} or bool(draft_fields))
            ) or (
                current_status == "DONE_PENDING"
                and target_status in {"CONVERTED", "IN_PROCESS"}
            ) or (
                current_status == "CONVERTED"
                and target_status == "CONVERTED"
                and set(patch) == {"status"}
            )
            if draft_fields and current_status != "NEW":
                raise HTTPException(status_code=403, detail="insufficient permissions")
            if not owns_order or not allowed_transition:
                raise HTTPException(status_code=403, detail="insufficient permissions")
        elif role == "worker":
            raise HTTPException(status_code=403, detail="worker completion requires confirmed attendance")
        else:
            raise HTTPException(status_code=403, detail="insufficient permissions")

    if draft_fields or normalized.get("status") == "PROCESSED":
        try:
            require_performer_rate({**order, **normalized})
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    return normalized


def allocate_order_number(connection: Any) -> str:
    """Atomically assign the next `APP-NNNNNN` order number.

    Must run inside the caller's already-locked transaction (see
    `persist_published_order`) so concurrent callers can't allocate the same
    counter value.
    """
    if is_postgres_enabled():
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {ORDER_NUMBER_SEQUENCE_TABLE_NAME} (id, counter)
                VALUES (1, 1)
                ON CONFLICT (id) DO UPDATE
                SET counter = {ORDER_NUMBER_SEQUENCE_TABLE_NAME}.counter + 1
                RETURNING counter
                """
            )
            counter = cursor.fetchone()[0]
    else:
        connection.execute(
            f"""
            INSERT INTO {ORDER_NUMBER_SEQUENCE_TABLE_NAME} (id, counter)
            VALUES (1, 1)
            ON CONFLICT(id) DO UPDATE SET counter = counter + 1
            """
        )
        counter = connection.execute(
            f"SELECT counter FROM {ORDER_NUMBER_SEQUENCE_TABLE_NAME} WHERE id = 1"
        ).fetchone()[0]
    return f"APP-{counter:06d}"


def allocate_actor_code(connection: Any, role: str) -> int:
    """Atomically assign the next per-role actor code (the "1" in L1/C1).

    Must run inside the caller's already-locked transaction, same as
    `allocate_order_number`.
    """
    if is_postgres_enabled():
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {ACTOR_CODE_SEQUENCE_TABLE_NAME} (role, counter)
                VALUES (%s, 1)
                ON CONFLICT (role) DO UPDATE
                SET counter = {ACTOR_CODE_SEQUENCE_TABLE_NAME}.counter + 1
                RETURNING counter
                """,
                (role,),
            )
            return int(cursor.fetchone()[0])
    connection.execute(
        f"""
        INSERT INTO {ACTOR_CODE_SEQUENCE_TABLE_NAME} (role, counter)
        VALUES (?, 1)
        ON CONFLICT(role) DO UPDATE SET counter = counter + 1
        """,
        (role,),
    )
    return int(
        connection.execute(
            f"SELECT counter FROM {ACTOR_CODE_SEQUENCE_TABLE_NAME} WHERE role = ?",
            (role,),
        ).fetchone()[0]
    )


def get_actor_code(connection: Any, account_id: str) -> int | None:
    """Look up an account's permanent actor code, if one has been assigned."""
    if is_postgres_enabled():
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT actor_code FROM {ACTOR_CODES_TABLE_NAME} WHERE account_id = %s",
                (account_id,),
            )
            row = cursor.fetchone()
    else:
        row = connection.execute(
            f"SELECT actor_code FROM {ACTOR_CODES_TABLE_NAME} WHERE account_id = ?",
            (account_id,),
        ).fetchone()
    return int(row[0]) if row is not None else None


def ensure_actor_code(connection: Any, account_id: str, role: str) -> int:
    """Get an account's actor code, assigning one if it doesn't have one yet.

    Idempotent get-or-assign so the same function serves both live
    registration (`redeem_account_invitation`) and the one-time backfill
    script for pre-existing accounts.
    """
    existing = get_actor_code(connection, account_id)
    if existing is not None:
        return existing
    code = allocate_actor_code(connection, role)
    if is_postgres_enabled():
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {ACTOR_CODES_TABLE_NAME} (account_id, role, actor_code)
                VALUES (%s, %s, %s)
                """,
                (account_id, role, code),
            )
    else:
        connection.execute(
            f"""
            INSERT INTO {ACTOR_CODES_TABLE_NAME} (account_id, role, actor_code)
            VALUES (?, ?, ?)
            """,
            (account_id, role, code),
        )
    return code


def allocate_actor_daily_order_number(connection: Any, account_id: str, role: str) -> str:
    """Assign the next `{L|C}{code}-DDMMYY-N` order number for this actor.

    `N` resets to 1 every calendar day in Europe/Moscow time, scoped to this
    one account. Falls back to the legacy global `APP-NNNNNN` counter if the
    account has no actor code yet (role isn't client/logist, or it predates
    the one-time backfill). Must run inside the caller's already-locked
    transaction, same as `allocate_order_number`.
    """
    code = get_actor_code(connection, account_id)
    if code is None:
        return allocate_order_number(connection)
    now_msk = datetime.now(MOSCOW_TZ)
    order_date = now_msk.strftime("%Y-%m-%d")
    date_label = now_msk.strftime("%d%m%y")
    if is_postgres_enabled():
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME} (account_id, order_date, counter)
                VALUES (%s, %s, 1)
                ON CONFLICT (account_id, order_date) DO UPDATE
                SET counter = {ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME}.counter + 1
                RETURNING counter
                """,
                (account_id, order_date),
            )
            counter = cursor.fetchone()[0]
    else:
        connection.execute(
            f"""
            INSERT INTO {ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME} (account_id, order_date, counter)
            VALUES (?, ?, 1)
            ON CONFLICT(account_id, order_date) DO UPDATE SET counter = counter + 1
            """,
            (account_id, order_date),
        )
        counter = connection.execute(
            f"""
            SELECT counter FROM {ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME}
            WHERE account_id = ? AND order_date = ?
            """,
            (account_id, order_date),
        ).fetchone()[0]
    prefix = ORDER_NUMBER_ACTOR_ROLES.get(role, "")
    return f"{prefix}{code}-{date_label}-{counter}"


def persist_published_order(
    incoming: dict[str, Any],
    *,
    actor: dict[str, Any] | None,
    preserve_existing_content: bool = False,
    strict_crm_owner: bool = False,
) -> dict[str, Any]:
    init_db()
    with db_connection() as connection:
        if not is_postgres_enabled():
            connection.execute("BEGIN IMMEDIATE")
        if actor is not None:
            role = str(actor.get("role") or "")
            account_id = str(actor.get("sub") or "")
            if role in ORDER_NUMBER_ACTOR_ROLES and account_id:
                order_number = allocate_actor_daily_order_number(connection, account_id, role)
            else:
                order_number = allocate_order_number(connection)
            # `id` must stay in lockstep with `external_order_id` — it's the
            # same value under a different key (see normalize_external_order)
            # and callers key later lookups (e.g. patch_order_atomically) off
            # `id`.
            incoming = {
                **incoming,
                "external_order_id": order_number,
                "id": order_number,
                "title": f"Заявка № {order_number}",
            }
        existing = read_order_in_connection(
            connection,
            incoming["external_order_id"],
            for_update=True,
        )
        if existing is None:
            owner, limit = logist_admin.lock_new_order_policy(connection, incoming)
            if owner is not None:
                # A concurrent retry may have inserted the order while we
                # waited for the owner lock. Existing orders are not capped.
                existing = read_order_in_connection(
                    connection, incoming["external_order_id"], for_update=True,
                )
                if existing is None:
                    logist_admin.require_capacity(connection, owner, limit, incoming)
        if actor is not None and existing is not None:
            raise HTTPException(status_code=409, detail="order number already exists")
        if strict_crm_owner and existing is not None and existing.get("logist_account_id") != incoming.get("logist_account_id"):
            raise HTTPException(status_code=409, detail="Заявка уже закреплена за другим логистом")
        if preserve_existing_content and existing is not None:
            if (
                existing.get("source") not in {"external", "crm"}
                or existing.get("source_system") != "workstaff"
                or incoming.get("source_instance") != CRM_SYNC_INSTANCE
                or existing.get("logist_account_id") != incoming.get("logist_account_id")
            ):
                raise HTTPException(status_code=409, detail="cannot link an unrelated CRM order")
            # Explicit test-CRM republication can link a legacy order, but must
            # not erase edits already made in the app before its first sync.
            incoming = {**incoming, **{
                key: existing[key] for key in CRM_SYNC_FIELDS if key in existing
            }}
            incoming["nationality"] = (
                "ru" if incoming.get("national") == "yes"
                else "non_ru" if incoming.get("national") == "no" else "any"
            )
        if existing:
            order_lifecycle.require_active(existing)
        order = merge_existing_workflow_state(incoming, existing)
        if existing is None and logist_alerts.is_ts(order):
            logist_alerts.enqueue(order, "crm_order", str(order["id"]))
        write_order_in_connection(connection, order)
        if is_postgres_enabled():
            connection.commit()
    return order


def attendance_already_started(connection, order):
    order_id = str(order["id"])
    return any(order.get(field) for field in ("worker_hours", "started_at", "work_started_at")) or bool(
        crew_storage.one(
            connection, f"SELECT 1 FROM {ATTENDANCE_TABLE_NAME} WHERE order_id=? LIMIT 1", (order_id,),
        )
    )


def cancellation_needs_review(connection, order):
    if (order.get("status") == "CONVERTED"
            or attendance_already_started(connection, order)
            or any(order.get(key) for key in ("paid_at", "completed_at", "client_paid",
                                               "accruals", "payouts", "worker_payments"))):
        return True
    return bool(crew_storage.one(connection, f"""
        SELECT 1 FROM {crew_storage.MEMBERS} WHERE order_id=?
        AND status IN ('collected', 'awaiting_confirmation', 'pending_review', 'confirmed') LIMIT 1
        """, (str(order["id"]),)))


def register_worker_terms_edit(connection, order, patch) -> bool:
    previous = order_changes.altered_terms(order, patch)
    if not previous or order.get("status") == "NEW":
        return False
    order_id = str(order["id"])
    now = crew_storage.stamp()
    active_collection = crew_storage.one(
        connection,
        f"""SELECT 1 FROM {crew_storage.SESSIONS} WHERE order_id=?
            AND status IN ('collecting','awaiting_confirmation')
            AND (expires_at>? OR client_confirmed_at IS NOT NULL) LIMIT 1""",
        (order_id, now),
    )
    pending_check_in = crew_storage.one(
        connection,
        f"SELECT 1 FROM {crew_storage.MEMBERS} WHERE order_id=? AND status='pending_review' LIMIT 1",
        (order_id,),
    )
    if (order.get("status") not in order_changes.ACTIVE
            or active_collection or pending_check_in or attendance_already_started(connection, order)):
        raise HTTPException(409, "Условия заявки можно изменить до начала работ и сбора отметок")
    order_changes.record(order, previous, patch, changed_at=now)
    crew_storage.query(
        connection,
        f"""UPDATE {ATTENDANCE_CHALLENGES_TABLE_NAME} SET expires_at=?
            WHERE order_id=? AND used_at IS NULL AND expires_at>?""",
        (now, order_id, now),
    )
    crew_storage.query(
        connection,
        f"UPDATE {crew_storage.MEMBERS} SET status='expired' WHERE order_id=? AND status='issued'",
        (order_id,),
    )
    return True


def enqueue_order_edit(background_tasks: BackgroundTasks | None, order: dict[str, Any]) -> None:
    """Queue only the committed published revision, never a moderation copy."""
    if background_tasks is not None:
        background_tasks.add_task(order_push.notify_order_edit, str(order["id"]), order_changes.revision(order))


def patch_order_atomically(
    order_id: str,
    patch: dict[str, Any],
    *,
    actor: dict[str, Any] | None,
    integration: bool,
    background_tasks: BackgroundTasks | None = None,
) -> dict[str, Any]:
    init_db()
    actor_profile = None
    cancelled_workers = []
    if actor is not None and str(actor.get("role") or "") == "logist":
        actor_profile = get_account_profile(actor)
        # Match the existing CRM-only publication permission. Check the
        # authenticated role before either normal or moderation-copy edits;
        # status-only moderation and trusted CRM writes remain unchanged.
        if (
            not integration
            and actor_profile.get("is_gpm_company_logist") is True
            and set(patch) & ORDER_DRAFT_EDITABLE_FIELDS
        ):
            raise HTTPException(403, "Логисты Джи Пи Эм редактируют заявки только в CRM")
    if order_id.startswith("gpm-review-"):
        from app.order_resubmission import patch_copy
        return patch_copy(order_id, patch, actor=actor, integration=integration,
                          background_tasks=background_tasks)
    with db_connection() as connection:
        if not is_postgres_enabled():
            connection.execute("BEGIN IMMEDIATE")
        order = read_order_in_connection(connection, order_id, for_update=True)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        order_lifecycle.require_active(order)
        normalized_patch = validate_order_patch(
            order,
            patch,
            actor=actor,
            actor_profile=actor_profile,
            integration=integration,
        )
        if not normalized_patch:
            raise HTTPException(status_code=422, detail="empty order patch")
        current_status = str(order.get("status") or "").upper()
        target_status = str(normalized_patch.get("status") or "").upper()
        if target_status == "JUNK" and current_status != "JUNK":
            # NEW -> JUNK is a publication decision, never a CRM cancellation.
            if current_status != "NEW":
                if (order.get("source_instance") == CRM_SYNC_INSTANCE or
                        (actor_profile and actor_profile.get("is_gpm_company_logist")
                         and not logist_admin.is_admin_actor(actor, actor_profile))):
                    raise HTTPException(403, "Заявку компании можно отменить только в CRM")
                if cancellation_needs_review(connection, order):
                    raise HTTPException(409, "Есть отметки или начисления. Требуется ручное согласование")
                cancelled_workers = crew_storage.assigned(order)
        if actor is not None and not integration and current_status == "NEW" and target_status == "PROCESSED":
            logist_admin.require_action(connection, actor, "can_publish_orders")
        if (
            target_status == "CONVERTED" and current_status != "CONVERTED"
            and worker_ratings.workers_without_review({**order, **normalized_patch})
        ):
            raise HTTPException(
                status_code=409,
                detail="Поставьте оценки всем назначенным исполнителям перед приемкой работы",
            )
        closes_recruitment = (
            actor is not None
            and current_status == "PROCESSED"
            and target_status == "IN_PROCESS"
        )
        terms_changed = (
            actor is not None and actor.get("role") == "logist"
            and register_worker_terms_edit(connection, order, normalized_patch)
        )
        if target_status in {"DONE_PENDING", "CONVERTED"} and target_status != current_status:
            for worker_id in crew_storage.assigned(order):
                if order_changes.notice(order, worker_id):
                    raise HTTPException(409, "Назначенные исполнители еще не ответили на изменения")
                assignment_confirmation.require_confirmed(order, worker_id)
        rejected_pending_count = 0
        if closes_recruitment:
            if not order.get("assigned_worker_ids"):
                raise HTTPException(
                    status_code=409,
                    detail="assign at least one worker before closing recruitment",
                )
            normalized_patch.pop("status", None)
            rejected_pending_count = close_recruitment_in_order(
                order,
                actor_id=str(actor.get("sub") or ""),
            )
        order.update(normalized_patch)
        write_order_in_connection(connection, order)
        edited_fields = sorted(
            set(normalized_patch) & ORDER_DRAFT_EDITABLE_FIELDS
        )
        if actor is not None and edited_fields:
            record_audit_event_in_connection(
                connection,
                event_type="order_draft_updated",
                outcome="success",
                actor_account_id=str(actor.get("sub") or ""),
                actor_username=str(actor.get("username") or ""),
                target_type="order",
                target_id=str(order.get("id") or order_id),
                details={"fields": edited_fields},
            )
        if actor is not None and target_status and target_status != current_status:
            record_audit_event_in_connection(
                connection, event_type="order_status_changed", outcome="success",
                actor_account_id=str(actor.get("sub") or ""),
                actor_username=str(actor.get("username") or ""),
                target_type="order", target_id=str(order.get("id") or order_id),
                details={"previous_status": current_status, "status": str(order.get("status") or "")},
            )
        if closes_recruitment:
            record_audit_event_in_connection(
                connection,
                event_type="order_recruitment_closed",
                outcome="success",
                actor_account_id=str(actor.get("sub") or ""),
                actor_username=str(actor.get("username") or ""),
                target_type="order",
                target_id=str(order.get("id") or order_id),
                details={
                    "assigned_count": len(order.get("assigned_worker_ids") or []),
                    "required_count": int(order.get("workers_count") or 1),
                    "rejected_pending_count": rejected_pending_count,
                    "reason": "closed_by_owner",
                },
            )
        if is_postgres_enabled():
            connection.commit()
    if background_tasks is not None:
        if cancelled_workers:
            background_tasks.add_task(order_push.notify_order_cancelled, str(order["id"]), cancelled_workers)
        elif terms_changed:
            enqueue_order_edit(background_tasks, order)
    return order


def crm_sync_snapshot(order: dict[str, Any]) -> dict[str, Any]:
    if order.get("moderation_parent_id"):
        raise HTTPException(status_code=409, detail="moderation copy is not a published CRM link")
    if order.get("source") not in {"external", "crm"} or order.get("source_system") != "workstaff":
        raise HTTPException(status_code=409, detail="order is not from Workstaff CRM")
    if order.get("source_instance") != CRM_SYNC_INSTANCE:
        raise HTTPException(status_code=409, detail="order is not linked to test CRM")
    fields = {field: order.get(field) for field in sorted(CRM_SYNC_FIELDS)}
    # Compare content rather than lifecycle: attendance must not create false
    # editing conflicts. The revision is opaque to the CRM client.
    revision = hashlib.sha256(json.dumps(
        fields, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    return {
        "protocol": CRM_SYNC_PROTOCOL,
        "lifecycle": order_lifecycle.snapshot(order),
        "source_instance": CRM_SYNC_INSTANCE,
        "order_id": str(order["external_order_id"]),
        "status": order.get("status"),
        "publication_review_hold": bool(order.get("publication_review_hold")),
        "logist_account_id": str(order.get("logist_account_id") or ""),
        "fields": fields,
        "revision": revision,
    }


def read_crm_sync_snapshot(order_id: str) -> dict[str, Any]:
    order = get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    return crm_sync_snapshot(order)


def clean_crm_sync_patch(order, patch):
    normalized = validate_order_patch(
        order, {key: value for key, value in patch.items() if key not in CRM_SYNC_GEO_FIELDS},
        actor=None, integration=True,
    )
    if order.get("status") in {"CONVERTED", "JUNK"}:
        raise HTTPException(status_code=409, detail="closed order cannot be edited")
    for field in ("address_street", "address_number"):
        if field in patch:
            try:
                normalized[field] = bounded_text(patch[field], field, max_length=500)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
    for field, limit in (("address_lat", 90), ("address_lon", 180)):
        if field in patch:
            try:
                value = float(patch[field])
                if not math.isfinite(value) or not -limit <= value <= limit:
                    raise ValueError()
            except (ValueError, TypeError):
                raise HTTPException(status_code=422, detail=f"invalid {field}")
            normalized[field] = value
    return normalized


def sync_crm_order_atomically(
    order_id: str, payload: dict[str, Any], *, background_tasks: BackgroundTasks | None = None,
) -> dict[str, Any]:
    if set(payload) != {"source_instance", "revision", "fields"}:
        raise HTTPException(status_code=422, detail="invalid CRM sync envelope")
    if payload["source_instance"] != CRM_SYNC_INSTANCE:
        raise HTTPException(status_code=403, detail="only test CRM is supported")
    patch = payload["fields"]
    if not isinstance(patch, dict) or not patch or set(patch) - CRM_SYNC_FIELDS:
        raise HTTPException(status_code=422, detail="invalid CRM sync fields")
    revision = payload["revision"]
    if not isinstance(revision, str) or len(revision) != 64:
        raise HTTPException(status_code=422, detail="invalid CRM sync revision")
    init_db()
    with db_connection() as connection:
        if not is_postgres_enabled():
            connection.execute("BEGIN IMMEDIATE")
        order = read_order_in_connection(connection, order_id, for_update=True)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        snapshot = crm_sync_snapshot(order)
        order_lifecycle.require_active(order)
        if snapshot["publication_review_hold"]:
            raise HTTPException(status_code=409, detail="published content is held for manual review")
        if not hmac.compare_digest(snapshot["revision"], revision):
            raise HTTPException(status_code=409, detail="CRM sync revision changed; retry")
        normalized = clean_crm_sync_patch(order, patch)
        terms_changed = register_worker_terms_edit(connection, order, normalized)
        order.update(normalized)
        write_order_in_connection(connection, order)
        record_audit_event_in_connection(
            connection, event_type="order_crm_synced", outcome="success",
            actor_account_id="", actor_username="workstaff-test-crm",
            target_type="order", target_id=str(order["id"]),
            details={"fields": sorted(normalized)},
        )
        if is_postgres_enabled():
            connection.commit()
    if terms_changed:
        enqueue_order_edit(background_tasks, order)
    return crm_sync_snapshot(order)


COMMON_PROFILE_FIELDS = {
    "display_name",
    "phone",
    "email",
    "telegram",
    "city",
}
ROLE_PROFILE_FIELDS = {
    "client": COMMON_PROFILE_FIELDS
    | {
        "client_type",
        "payment_type",
        "company",
        "inn",
        "kpp",
        "ogrn",
        "contact",
        "address",
        "legal_address",
        "checking_account",
        "bank",
        "bik",
        "correspondent_account",
        "documents_email",
    },
    "worker": COMMON_PROFILE_FIELDS
    | {
        "date_birth",
        "nationality",
        "cities",
        "employment_type",
        "tools",
        "address_city",
        "address_street",
        "address_house",
        "address_apartment",
        "payout_method",
        "card_last4",
        "payout_account",
        "payout_bik",
        "payout_bank_id",
        "payout_phone",
    },
    "logist": COMMON_PROFILE_FIELDS
    | {
        "department",
        "cities",
    },
}


def default_profile(user: dict[str, Any]) -> dict[str, Any]:
    username = str(user.get("username") or "Пользователь")
    role = str(user.get("role") or "")
    common: dict[str, Any] = {
        "display_name": username,
        "phone": "",
        "email": "",
        "telegram": "",
        "city": "",
    }
    if role == "client":
        return {
            **common,
            "client_type": "individual",
            "payment_type": "card",
            "company": "",
            "inn": "",
            "kpp": "",
            "ogrn": "",
            "contact": "",
            "address": "",
            "legal_address": "",
            "checking_account": "",
            "bank": "",
            "bik": "",
            "correspondent_account": "",
            "documents_email": "",
        }
    if role == "worker":
        return {
            **common,
            "date_birth": "",
            "nationality": False,
            "cities": [],
            "employment_type": "contract",
            "tools": {"straps": False, "tools": False},
            "address_city": "",
            "address_street": "",
            "address_house": "",
            "address_apartment": "",
            "payout_method": "",
            "card_last4": "",
            "payout_account": "",
            "payout_bik": "",
            "payout_bank_id": "",
            "payout_bank_name": "",
            "payout_phone": "",
            "identity_status": "not_submitted",
            "work_status": "not_submitted",
            "npd_status": "not_submitted",
            "rating": 0,
            "success_requests": 0,
            "fail_requests": 0,
        }
    return {
        **common,
        "department": "operations",
        "cities": [],
    }


def _profile_completion(profile: dict[str, Any], role: str) -> int:
    required = {
        "client": ("display_name", "phone", "email", "address"),
        "worker": (
            "display_name",
            "phone",
            "date_birth",
            "cities",
            "payout_method",
        ),
        "logist": ("display_name",),
    }.get(role, ("display_name",))
    completed = sum(bool(profile.get(field)) for field in required)
    return round(completed * 100 / len(required))


def _profile_from_row(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    raw = row[0]
    if isinstance(raw, dict):
        return dict(raw)
    try:
        decoded = json.loads(str(raw))
    except (json.JSONDecodeError, TypeError):
        return {}
    return dict(decoded) if isinstance(decoded, dict) else {}


VERIFICATION_SELECT_FIELDS = """
    submission_id, worker_account_id, verification_type, status, data,
    attachment_name, attachment_media_type, attachment_path, submitted_at,
    reviewed_at, reviewer_account_id, rejection_reason
"""


def _verification_from_row(row: Any, *, include_sensitive: bool) -> dict[str, Any]:
    raw_data = row[4]
    if isinstance(raw_data, dict):
        data = dict(raw_data)
    else:
        try:
            decoded = json.loads(str(raw_data or "{}"))
        except (json.JSONDecodeError, TypeError):
            decoded = {}
        data = dict(decoded) if isinstance(decoded, dict) else {}
    result: dict[str, Any] = {
        "submission_id": str(row[0]),
        "worker_account_id": str(row[1]),
        "verification_type": str(row[2]),
        "status": str(row[3]),
        "has_attachment": bool(row[7]),
        "attachment_name": str(row[5] or ""),
        "attachment_media_type": str(row[6] or ""),
        "submitted_at": serialize_datetime(row[8])
        if isinstance(row[8], datetime)
        else str(row[8] or ""),
        "reviewed_at": serialize_datetime(row[9])
        if isinstance(row[9], datetime)
        else str(row[9] or ""),
        "rejection_reason": str(row[11] or ""),
    }
    if include_sensitive:
        result["data"] = data
    return result


def latest_worker_verifications(account_id: str) -> dict[str, dict[str, Any]]:
    with db_connection() as connection:
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT {VERIFICATION_SELECT_FIELDS}
                    FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                    WHERE worker_account_id = %s
                    ORDER BY submitted_at DESC, submission_id DESC
                    """,
                    (account_id,),
                )
                rows = cursor.fetchall()
        else:
            rows = connection.execute(
                f"""
                SELECT {VERIFICATION_SELECT_FIELDS}
                FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                WHERE worker_account_id = ?
                ORDER BY submitted_at DESC, submission_id DESC
                """,
                (account_id,),
            ).fetchall()
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = _verification_from_row(row, include_sensitive=False)
        latest.setdefault(item["verification_type"], item)
    return latest


def _clean_verification_data(
    verification_type: str, raw_data: Any
) -> dict[str, str]:
    if verification_type not in VERIFICATION_TYPES:
        raise HTTPException(status_code=404, detail="verification type not found")
    if not isinstance(raw_data, dict):
        raise HTTPException(status_code=422, detail="data must be an object")
    try:
        if verification_type == "identity":
            allowed = {
                "full_name",
                "passport_series",
                "passport_number",
                "issued_at",
                "department_code",
                "issued_by",
            }
            unknown = set(raw_data) - allowed
            if unknown:
                raise ValueError("unsupported identity fields")
            cleaned = {
                "full_name": bounded_text(
                    raw_data.get("full_name"), "full_name", max_length=200, required=True
                ),
                "passport_series": bounded_text(
                    raw_data.get("passport_series"),
                    "passport_series",
                    max_length=4,
                    required=True,
                ),
                "passport_number": bounded_text(
                    raw_data.get("passport_number"),
                    "passport_number",
                    max_length=6,
                    required=True,
                ),
                "issued_at": bounded_text(
                    raw_data.get("issued_at"), "issued_at", max_length=10, required=True
                ),
                "department_code": bounded_text(
                    raw_data.get("department_code"),
                    "department_code",
                    max_length=7,
                    required=True,
                ),
                "issued_by": bounded_text(
                    raw_data.get("issued_by"), "issued_by", max_length=500, required=True
                ),
            }
            if not cleaned["passport_series"].isdigit() or len(cleaned["passport_series"]) != 4:
                raise ValueError("passport_series must contain 4 digits")
            if not cleaned["passport_number"].isdigit() or len(cleaned["passport_number"]) != 6:
                raise ValueError("passport_number must contain 6 digits")
            code = cleaned["department_code"]
            if len(code) == 6 and code.isdigit():
                code = f"{code[:3]}-{code[3:]}"
                cleaned["department_code"] = code
            if len(code) != 7 or code[3] != "-" or not (code[:3] + code[4:]).isdigit():
                raise ValueError("department_code must use 000-000 format")
            issued_at = cleaned["issued_at"]
            try:
                datetime.strptime(issued_at, "%d.%m.%Y")
            except ValueError as error:
                raise ValueError("issued_at must use DD.MM.YYYY format") from error
            return cleaned

        unknown = set(raw_data) - {"inn"}
        if unknown:
            raise ValueError("unsupported npd fields")
        inn = bounded_text(raw_data.get("inn"), "inn", max_length=12, required=True)
        if len(inn) != 12 or not inn.isdigit():
            raise ValueError("inn must contain 12 digits")
        return {"inn": inn}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _decode_verification_attachment(
    verification_type: str, raw_attachment: Any
) -> tuple[str, str, bytes] | None:
    if raw_attachment is None and verification_type == "npd":
        return None
    if not isinstance(raw_attachment, dict):
        raise HTTPException(status_code=422, detail="passport photo is required")
    try:
        name = Path(
            bounded_text(
                raw_attachment.get("filename"),
                "filename",
                max_length=200,
                required=True,
            )
        ).name
        media_type = bounded_text(
            raw_attachment.get("media_type"),
            "media_type",
            max_length=50,
            required=True,
        ).lower()
        encoded = bounded_text(
            raw_attachment.get("base64"),
            "base64",
            max_length=MAX_VERIFICATION_REQUEST_BYTES,
            required=True,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if media_type not in VERIFICATION_ATTACHMENT_MEDIA_TYPES:
        raise HTTPException(status_code=422, detail="only JPEG and PNG images are allowed")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail="attachment is not valid base64") from error
    if not content or len(content) > MAX_VERIFICATION_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="attachment exceeds 8 MB")
    if media_type == "image/jpeg" and not content.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=422, detail="attachment is not a JPEG image")
    if media_type == "image/png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=422, detail="attachment is not a PNG image")
    return name, media_type, content


def _write_private_attachment(
    submission_id: str, media_type: str, content: bytes
) -> Path:
    upload_dir = private_upload_dir().resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    try:
        upload_dir.chmod(0o700)
    except OSError:
        pass
    path = upload_dir / f"{submission_id}{VERIFICATION_ATTACHMENT_MEDIA_TYPES[media_type]}"
    with path.open("xb") as file:
        file.write(content)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def submit_worker_verification(
    user: dict[str, Any], verification_type: str, payload: dict[str, Any]
) -> dict[str, Any]:
    require_role(user, "worker")
    init_db()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="payload must be an object")
    cleaned_data = _clean_verification_data(verification_type, payload.get("data"))
    attachment = _decode_verification_attachment(
        verification_type, payload.get("attachment")
    )
    submission_id = str(uuid4())
    attachment_name = ""
    attachment_media_type = ""
    attachment_path: Path | None = None
    if attachment is not None:
        attachment_name, attachment_media_type, content = attachment
        attachment_path = _write_private_attachment(
            submission_id, attachment_media_type, content
        )
    account_id = str(user.get("sub") or "")
    values = (
        submission_id,
        account_id,
        verification_type,
        json.dumps(cleaned_data, ensure_ascii=False),
        attachment_name or None,
        attachment_media_type or None,
        str(attachment_path) if attachment_path else None,
        serialize_datetime(utc_now()),
    )
    try:
        with db_connection() as connection:
            if not _is_sqlite_connection(connection):
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"""
                        UPDATE {WORKER_VERIFICATIONS_TABLE_NAME}
                        SET status = 'rejected', reviewed_at = NOW(),
                            rejection_reason = 'Заменено новой заявкой'
                        WHERE worker_account_id = %s AND verification_type = %s
                          AND status = 'pending'
                        """,
                        (account_id, verification_type),
                    )
                    cursor.execute(
                        f"""
                        INSERT INTO {WORKER_VERIFICATIONS_TABLE_NAME}(
                            submission_id, worker_account_id, verification_type,
                            status, data, attachment_name, attachment_media_type,
                            attachment_path, submitted_at
                        ) VALUES (%s, %s, %s, 'pending', %s::jsonb, %s, %s, %s, %s)
                        """,
                        values,
                    )
                    record_audit_event_in_connection(
                        connection,
                        event_type="worker_verification_submitted",
                        outcome="success",
                        actor_account_id=account_id,
                        actor_username=str(user.get("username") or ""),
                        target_type="worker_verification",
                        target_id=submission_id,
                        details={"verification_type": verification_type},
                    )
                connection.commit()
            else:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    f"""
                    UPDATE {WORKER_VERIFICATIONS_TABLE_NAME}
                    SET status = 'rejected', reviewed_at = CURRENT_TIMESTAMP,
                        rejection_reason = 'Заменено новой заявкой'
                    WHERE worker_account_id = ? AND verification_type = ?
                      AND status = 'pending'
                    """,
                    (account_id, verification_type),
                )
                connection.execute(
                    f"""
                    INSERT INTO {WORKER_VERIFICATIONS_TABLE_NAME}(
                        submission_id, worker_account_id, verification_type,
                        status, data, attachment_name, attachment_media_type,
                        attachment_path, submitted_at
                    ) VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                record_audit_event_in_connection(
                    connection,
                    event_type="worker_verification_submitted",
                    outcome="success",
                    actor_account_id=account_id,
                    actor_username=str(user.get("username") or ""),
                    target_type="worker_verification",
                    target_id=submission_id,
                    details={"verification_type": verification_type},
                )
    except Exception:
        if attachment_path is not None:
            attachment_path.unlink(missing_ok=True)
        raise
    return latest_worker_verifications(account_id)[verification_type]


def my_worker_verifications(user: dict[str, Any]) -> list[dict[str, Any]]:
    require_role(user, "worker")
    init_db()
    return list(latest_worker_verifications(str(user.get("sub") or "")).values())


def _worker_display_name(account_id: str) -> str:
    with db_connection() as connection:
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT a.username, p.data
                    FROM {ACCOUNTS_TABLE_NAME} a
                    LEFT JOIN {PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
                    WHERE a.account_id = %s
                    """,
                    (account_id,),
                )
                row = cursor.fetchone()
        else:
            row = connection.execute(
                f"""
                SELECT a.username, p.data
                FROM {ACCOUNTS_TABLE_NAME} a
                LEFT JOIN {PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
                WHERE a.account_id = ?
                """,
                (account_id,),
            ).fetchone()
    if row is None:
        return "Исполнитель"
    profile = _profile_from_row((row[1],))
    return str(profile.get("display_name") or row[0] or "Исполнитель")


def list_worker_verifications(user: dict[str, Any]) -> list[dict[str, Any]]:
    require_company_logist(user)
    init_db()
    with db_connection() as connection:
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT {VERIFICATION_SELECT_FIELDS}
                    FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                    WHERE status = 'pending'
                    ORDER BY submitted_at ASC
                    """
                )
                rows = cursor.fetchall()
        else:
            rows = connection.execute(
                f"""
                SELECT {VERIFICATION_SELECT_FIELDS}
                FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                WHERE status = 'pending'
                ORDER BY submitted_at ASC
                """
            ).fetchall()
    result = []
    for row in rows:
        item = _verification_from_row(row, include_sensitive=True)
        item["worker_name"] = _worker_display_name(item["worker_account_id"])
        result.append(item)
    return result


def review_worker_verification(
    user: dict[str, Any], submission_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    require_company_logist(user)
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"verified", "rejected"}:
        raise HTTPException(status_code=422, detail="status must be verified or rejected")
    try:
        reason = bounded_text(
            payload.get("rejection_reason"), "rejection_reason", max_length=500
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if status == "rejected" and not reason:
        raise HTTPException(status_code=422, detail="rejection_reason is required")
    account_id = str(user.get("sub") or "")
    with db_connection() as connection:
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE {WORKER_VERIFICATIONS_TABLE_NAME}
                    SET status = %s, reviewed_at = NOW(), reviewer_account_id = %s,
                        rejection_reason = %s
                    WHERE submission_id = %s AND status = 'pending'
                    RETURNING {VERIFICATION_SELECT_FIELDS}
                    """,
                    (status, account_id, reason or None, submission_id),
                )
                row = cursor.fetchone()
                if row is None:
                    raise HTTPException(status_code=409, detail="submission is not pending")
                record_audit_event_in_connection(
                    connection,
                    event_type="worker_verification_reviewed",
                    outcome="success",
                    actor_account_id=account_id,
                    actor_username=str(user.get("username") or ""),
                    target_type="worker_verification",
                    target_id=submission_id,
                    details={"status": status, "verification_type": str(row[2])},
                )
            connection.commit()
        else:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                f"""
                SELECT {VERIFICATION_SELECT_FIELDS}
                FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                WHERE submission_id = ? AND status = 'pending'
                """,
                (submission_id,),
            ).fetchone()
            if existing is None:
                raise HTTPException(status_code=409, detail="submission is not pending")
            connection.execute(
                f"""
                UPDATE {WORKER_VERIFICATIONS_TABLE_NAME}
                SET status = ?, reviewed_at = CURRENT_TIMESTAMP,
                    reviewer_account_id = ?, rejection_reason = ?
                WHERE submission_id = ?
                """,
                (status, account_id, reason or None, submission_id),
            )
            record_audit_event_in_connection(
                connection,
                event_type="worker_verification_reviewed",
                outcome="success",
                actor_account_id=account_id,
                actor_username=str(user.get("username") or ""),
                target_type="worker_verification",
                target_id=submission_id,
                details={"status": status, "verification_type": str(existing[2])},
            )
            row = connection.execute(
                f"""
                SELECT {VERIFICATION_SELECT_FIELDS}
                FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                WHERE submission_id = ?
                """,
                (submission_id,),
            ).fetchone()
    return _verification_from_row(row, include_sensitive=True)


def worker_verification_attachment(
    user: dict[str, Any], submission_id: str
) -> tuple[Path, str, str]:
    require_company_logist(user)
    with db_connection() as connection:
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT attachment_path, attachment_media_type, attachment_name
                    FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                    WHERE submission_id = %s
                    """,
                    (submission_id,),
                )
                row = cursor.fetchone()
        else:
            row = connection.execute(
                f"""
                SELECT attachment_path, attachment_media_type, attachment_name
                FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                WHERE submission_id = ?
                """,
                (submission_id,),
            ).fetchone()
    if row is None or not row[0]:
        raise HTTPException(status_code=404, detail="attachment not found")
    path = Path(str(row[0])).resolve()
    upload_dir = private_upload_dir().resolve()
    if not path.is_relative_to(upload_dir) or not path.is_file():
        raise HTTPException(status_code=404, detail="attachment not found")
    return path, str(row[1] or "application/octet-stream"), Path(str(row[2] or path.name)).name


def _invalidate_identity_verification_in_connection(
    connection: Any, worker_account_id: str
) -> None:
    reason = "Данные профиля изменены после отправки. Подайте паспорт повторно."
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                UPDATE {WORKER_VERIFICATIONS_TABLE_NAME}
                SET status = 'rejected', reviewed_at = NOW(), rejection_reason = %s
                WHERE submission_id = (
                    SELECT submission_id FROM {WORKER_VERIFICATIONS_TABLE_NAME}
                    WHERE worker_account_id = %s AND verification_type = 'identity'
                      AND status IN ('pending', 'verified')
                    ORDER BY submitted_at DESC, submission_id DESC LIMIT 1
                )
                """,
                (reason, worker_account_id),
            )
        return
    connection.execute(
        f"""
        UPDATE {WORKER_VERIFICATIONS_TABLE_NAME}
        SET status = 'rejected', reviewed_at = CURRENT_TIMESTAMP,
            rejection_reason = ?
        WHERE submission_id = (
            SELECT submission_id FROM {WORKER_VERIFICATIONS_TABLE_NAME}
            WHERE worker_account_id = ? AND verification_type = 'identity'
              AND status IN ('pending', 'verified')
            ORDER BY submitted_at DESC, submission_id DESC LIMIT 1
        )
        """,
        (reason, worker_account_id),
    )


def get_account_profile(user: dict[str, Any]) -> dict[str, Any]:
    account_id = str(user.get("sub") or "")
    role = str(user.get("role") or "")
    crm_id = None
    with db_connection() as connection:
        if role == "logist":
            crm_id = crm_logist_ids.for_account(connection, account_id)
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT data FROM {PROFILES_TABLE_NAME} WHERE account_id = %s",
                    (account_id,),
                )
                profile = _profile_from_row(cursor.fetchone())
        else:
            profile = _profile_from_row(
                connection.execute(
                    f"SELECT data FROM {PROFILES_TABLE_NAME} WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
            )
    result = {**default_profile(user), **profile}
    if role == "logist":
        # Neither old self-saved preferences nor trusted policy values belong
        # in an ordinary logist's editable profile response.
        for field in logist_admin.PRIVATE_PROFILE_FIELDS:
            result.pop(field, None)
        result["crm_logist_id"] = crm_id
        result["is_gpm_company_logist"] = crm_id is not None
        result["is_gpm_admin"] = logist_admin.is_admin(crm_id)
    if role == "worker":
        result["nationality_recorded"] = "nationality" in profile
        latest = latest_worker_verifications(account_id)
        for verification_type, status_field in {
            "identity": "identity_status",
            "npd": "npd_status",
        }.items():
            verification = latest.get(verification_type)
            if verification is None:
                continue
            result[status_field] = verification["status"]
            result[f"{verification_type}_submitted_at"] = verification["submitted_at"]
            result[f"{verification_type}_rejection_reason"] = verification[
                "rejection_reason"
            ]
    result.update(
        {
            "username": str(user.get("username") or ""),
            "role": role,
            "profile_completion": _profile_completion(result, role),
        }
    )
    return result


def _clean_profile_value(field: str, value: Any) -> Any:
    if field == "phone":
        from app.phone_numbers import format_russian_phone
        if value == "":
            return ""
        return format_russian_phone(value)
    if field == "nationality":
        if not isinstance(value, bool):
            raise ValueError(f"{field} must be boolean")
        return value
    if field == "cities":
        if not isinstance(value, list) or len(value) > 20:
            raise ValueError("cities must be a list")
        return [
            bounded_text(item, "city", max_length=120, required=True)
            for item in value
        ]
    if field == "tools":
        if not isinstance(value, dict):
            raise ValueError("tools must be an object")
        return {
            "straps": value.get("straps") is True,
            "tools": value.get("tools") is True,
        }
    text = bounded_text(value, field, max_length=500)
    if field == "email" and text and ("@" not in text or len(text) > 254):
        raise ValueError("email is invalid")
    if field == "documents_email" and text and "@" not in text:
        raise ValueError("documents_email is invalid")
    if field == "card_last4" and text and (len(text) != 4 or not text.isdigit()):
        raise ValueError("card_last4 is invalid")
    if field == "client_type" and text not in {"individual", "legal"}:
        raise ValueError("client_type is invalid")
    if field == "payment_type" and text not in {"card", "cash", "invoice"}:
        raise ValueError("payment_type is invalid")
    if field == "employment_type" and text not in {"contract", "state"}:
        raise ValueError("employment_type is invalid")
    if field == "payout_bank_id":
        return worker_payouts.clean_bank_id(text)
    if field == "payout_phone":
        return worker_payouts.normalize_phone(text)
    if field == "payout_method" and text not in {"", "card", "account", "sbp"}:
        raise ValueError("payout_method is invalid")
    if field == "department" and text not in {
        "operations",
        "key_accounts",
        "quality",
    }:
        raise ValueError("department is invalid")
    return text


def _read_profile_in_connection(connection: Any, account_id: str) -> dict[str, Any]:
    if _is_sqlite_connection(connection):
        row = connection.execute(
            f"SELECT data FROM {PROFILES_TABLE_NAME} WHERE account_id = ?", (account_id,),
        ).fetchone()
    else:
        with connection.cursor() as cursor:
            # A first profile may not have a row yet; serialize against its account.
            cursor.execute(
                f"SELECT account_id FROM {ACCOUNTS_TABLE_NAME} WHERE account_id = %s FOR UPDATE",
                (account_id,),
            )
            cursor.execute(
                f"SELECT data FROM {PROFILES_TABLE_NAME} WHERE account_id = %s", (account_id,),
            )
            row = cursor.fetchone()
    return _profile_from_row(row)


def _write_profile_in_connection(connection: Any, account_id: str, data: dict[str, Any]) -> None:
    serialized = json.dumps(data, ensure_ascii=False)
    if _is_sqlite_connection(connection):
        connection.execute(
            f"""INSERT INTO {PROFILES_TABLE_NAME}(account_id, data, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(account_id) DO UPDATE SET data = excluded.data,
                updated_at = CURRENT_TIMESTAMP""",
            (account_id, serialized),
        )
    else:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""INSERT INTO {PROFILES_TABLE_NAME}(account_id, data, updated_at)
                VALUES (%s, %s::jsonb, NOW())
                ON CONFLICT(account_id) DO UPDATE SET data = excluded.data,
                    updated_at = NOW()""",
                (account_id, serialized),
            )


def update_account_profile(user: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    role = str(user.get("role") or "")
    allowed = ROLE_PROFILE_FIELDS.get(role, set())
    if role == "logist" and set(patch) & (logist_admin.PRIVATE_PROFILE_FIELDS | {"is_gpm_admin"}):
        raise HTTPException(403, "Настройки логистов доступны только администратору GPM")
    if not patch or set(patch) - allowed:
        raise HTTPException(status_code=422, detail="unsupported or empty profile patch")
    try:
        cleaned = {field: _clean_profile_value(field, value) for field, value in patch.items()}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if role == "worker" and "employment_type" in cleaned:
        raise HTTPException(status_code=403, detail="employment type is managed by a logist")
    account_id = str(user.get("sub") or "")
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        stored = _read_profile_in_connection(connection, account_id)
        if role == "worker" and "nationality" in stored and "nationality" in cleaned:
            if cleaned["nationality"] != stored["nationality"]:
                raise HTTPException(status_code=403, detail="citizenship can only be changed by a logist")
        if role == "worker":
            try:
                cleaned = worker_payouts.prepare_patch(stored, cleaned)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
        invalidates_identity = role == "worker" and any(
            field in cleaned and cleaned[field] != stored.get(field)
            for field in {"display_name", "date_birth", "nationality"}
        )
        _write_profile_in_connection(connection, account_id, {**stored, **cleaned})
        if invalidates_identity:
            _invalidate_identity_verification_in_connection(connection, account_id)
        record_audit_event_in_connection(
            connection, event_type="profile_updated", outcome="success",
            actor_account_id=account_id, actor_username=str(user.get("username") or ""),
            target_type="profile", target_id=account_id, details={"fields": sorted(cleaned)},
        )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return get_account_profile(user)


def _worker_account(worker_id: str) -> dict[str, Any]:
    with db_connection() as connection:
        query = f"SELECT username FROM {ACCOUNTS_TABLE_NAME} WHERE account_id = {{}} AND role = 'worker'"
        if _is_sqlite_connection(connection):
            row = connection.execute(query.format("?"), (worker_id,)).fetchone()
        else:
            with connection.cursor() as cursor:
                cursor.execute(query.format("%s"), (worker_id,))
                row = cursor.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="worker not found")
    return {"sub": worker_id, "username": str(row[0]), "role": "worker"}


def _worker_rating_summary(worker_id: str, profile: dict[str, Any]) -> dict[str, Any]:
    from app.worker_ratings import summary
    return summary(worker_id, profile=profile)


def worker_summary(worker_id: str) -> dict[str, Any] | None:
    try:
        profile = get_account_profile(_worker_account(worker_id))
    except HTTPException as error:
        if error.status_code == 404:
            return None
        raise
    return {
        "id": worker_id,
        "display_name": profile.get("display_name"),
        "full_name": profile.get("display_name"),
        "phone_number": profile.get("phone"),
        "nationality": profile.get("nationality") if profile.get("nationality_recorded") else None,
        "cities": profile.get("cities", []),
        "identity_status": profile.get("identity_status"),
        "npd_status": profile.get("npd_status"),
        "employment_type": profile.get("employment_type"),
        "rating": profile.get("rating", 0),
        "rating_summary": _worker_rating_summary(worker_id, profile),
        "success_requests": profile.get("success_requests", 0),
        "fail_requests": profile.get("fail_requests", 0),
    }


def list_worker_profiles(
    user: dict[str, Any], *, query: str = "", offset: int = 0, limit: int = 20,
) -> dict[str, Any]:
    require_company_logist(user)
    query = query.strip()
    if len(query) > 100 or offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="invalid worker search or page")
    with db_connection() as connection:
        sqlite = _is_sqlite_connection(connection)
        placeholder = "?" if sqlite else "%s"
        if sqlite:
            connection.create_function("gpm_casefold", 1, lambda value: str(value or "").casefold())
            connection.create_function("gpm_digits", 1, lambda value: "".join(c for c in str(value or "") if c.isdigit()))
            data = "CASE WHEN json_valid(p.data) THEN p.data ELSE '{}' END"
            name = f"COALESCE(json_extract({data}, '$.display_name'), '')"
            phone = f"COALESCE(json_extract({data}, '$.phone'), '')"
            lower = "gpm_casefold"
            digits = f"gpm_digits({phone})"
            normalized = query.casefold()
        else:
            name = "COALESCE(p.data->>'display_name', '')"
            phone = "COALESCE(p.data->>'phone', '')"
            lower = "LOWER"
            digits = f"regexp_replace({phone}, '[^0-9]', '', 'g')"
            normalized = query.lower()
        where = "a.role = 'worker'"
        parameters: list[Any] = []
        if query:
            pattern = "%" + normalized.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            conditions = [
                f"{lower}({field}) LIKE {placeholder} ESCAPE '\\'"
                for field in ("a.username", name, phone)
            ]
            parameters.extend([pattern] * len(conditions))
            if all(c.isdigit() or c.isspace() or c in "+().-" for c in query):
                phone_query = "".join(c for c in query if c.isdigit())
                if phone_query:
                    conditions.append(f"{digits} LIKE {placeholder}")
                    parameters.append("%" + phone_query[-10:] + "%")
            where += " AND (" + " OR ".join(conditions) + ")"
        sql = f"""SELECT a.account_id, a.username, a.is_active, p.data
            FROM {ACCOUNTS_TABLE_NAME} a
            LEFT JOIN {PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
            WHERE {where}
            ORDER BY a.created_at DESC, a.account_id DESC
            LIMIT {placeholder} OFFSET {placeholder}"""
        parameters.extend([limit + 1, offset])
        if sqlite:
            rows = connection.execute(sql, parameters).fetchall()
        else:
            with connection.cursor() as cursor:
                cursor.execute(sql, parameters)
                rows = cursor.fetchall()
    workers = []
    for account_id, username, active, data in rows[:limit]:
        profile = _profile_from_row((data,))
        workers.append({
            "id": str(account_id),
            "display_name": str(profile.get("display_name") or username),
            "username": str(username),
            "phone_number": str(profile.get("phone") or ""),
            "nationality": profile.get("nationality"),
            "employment_type": profile.get("employment_type", "contract"),
            "is_active": bool(active),
            "rating": profile.get("rating", 0),
            "success_requests": profile.get("success_requests", 0),
            "fail_requests": profile.get("fail_requests", 0),
        })
    return {"workers": workers, "has_more": len(rows) > limit, "next_offset": offset + len(workers)}


def staff_update_worker_profile(worker_id: str, patch: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    require_company_logist(user)
    _worker_account(worker_id)
    if not patch or set(patch) - {"employment_type", "nationality"}:
        raise HTTPException(status_code=422, detail="only employment type and citizenship can be edited")
    try:
        cleaned = {field: _clean_profile_value(field, value) for field, value in patch.items()}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        stored = _read_profile_in_connection(connection, worker_id)
        if "nationality" in cleaned and stored.get("nationality") != cleaned["nationality"]:
            _invalidate_identity_verification_in_connection(connection, worker_id)
        _write_profile_in_connection(connection, worker_id, {**stored, **cleaned})
        record_audit_event_in_connection(
            connection, event_type="worker_profile_updated", outcome="success",
            actor_account_id=str(user["sub"]), actor_username=str(user.get("username") or ""),
            target_type="profile", target_id=worker_id, details={"fields": sorted(cleaned)},
        )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return worker_summary(worker_id) or {}


def _worker_application(order: dict[str, Any], account_id: str) -> dict[str, Any] | None:
    return next(
        (
            dict(item)
            for item in order.get("applications") or []
            if isinstance(item, dict)
            and str(item.get("worker_id") or "") == account_id
        ),
        None,
    )


def close_recruitment_in_order(
    order: dict[str, Any],
    *,
    actor_id: str,
) -> int:
    closed_at = serialize_datetime(utc_now())
    rejected_pending_count = 0
    applications = []
    for raw_application in order.get("applications") or []:
        if not isinstance(raw_application, dict):
            continue
        application = dict(raw_application)
        if str(application.get("status") or "").upper() == "PENDING":
            application["status"] = "REJECTED"
            application["decided_at"] = closed_at
            application["decided_by"] = actor_id
            application["decision_reason"] = "recruitment_closed"
            rejected_pending_count += 1
        applications.append(application)
    order["applications"] = applications
    order["status"] = "IN_PROCESS"
    order["recruitment_closed_at"] = closed_at
    order["recruitment_closed_by"] = actor_id
    return rejected_pending_count


def withdraw_worker_from_order(connection, order, worker_id, *, reason):
    for application in order.get("applications") or []:
        if isinstance(application, dict) and str(application.get("worker_id") or "") == worker_id:
            application.update(
                status="REJECTED",
                decided_at=serialize_datetime(utc_now()),
                decided_by=worker_id,
                decision_reason=reason,
            )
    assigned = crew_storage.assigned(order)
    if worker_id not in assigned:
        return
    assigned.remove(worker_id)
    order["assigned_worker_ids"] = assigned
    if order.get("crew_leader_account_id") == worker_id:
        order.pop("crew_leader_account_id", None)
    if order.get("status") == "IN_PROCESS" and not attendance_already_started(connection, order):
        order["status"] = "PROCESSED"
        order.pop("recruitment_closed_at", None)
        order.pop("recruitment_closed_by", None)


def decide_worker_terms_atomically(order_id, user, revision, accepted, background_tasks=None):
    require_role(user, "worker")
    account_id = str(user.get("sub") or "")
    init_db()
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        order = read_order_in_connection(connection, order_id, for_update=True)
        if order is None:
            raise HTTPException(404, "Заявка не найдена")
        notice = order_changes.notice(order, account_id)
        if notice is None or notice["revision"] != revision:
            raise HTTPException(409, "Заявка обновилась. Проверьте текущие условия")
        if accepted:
            order_lifecycle.require_active(order)
        declined_assignment = not accepted and account_id in crew_storage.assigned(order)
        if not accepted:
            withdraw_worker_from_order(connection, order, account_id, reason="order_changes_declined")
        order_changes.clear(order, account_id)
        write_order_in_connection(connection, order)
        record_audit_event_in_connection(
            connection, event_type="order_terms_decided", outcome="success",
            actor_account_id=account_id, actor_username=str(user.get("username") or ""),
            target_type="order", target_id=str(order["id"]),
            details={"revision": revision, "accepted": accepted},
        )
        if not _is_sqlite_connection(connection):
            connection.commit()
    if declined_assignment and background_tasks is not None:
        application = _worker_application(order, account_id) or {}
        background_tasks.add_task(order_push.notify_assignment_declined, str(order["id"]), account_id,
                                  "order_changes_declined", application.get("decided_at"))
    return order_for_user(order, user)


def decide_worker_assignment_atomically(order_id, user, revision, accepted, background_tasks=None, *, reason=None):
    require_role(user, "worker")
    account_id = str(user.get("sub") or "")
    decision = "CONFIRMED" if accepted else "DECLINED"
    init_db()
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        order = read_order_in_connection(connection, order_id, for_update=True)
        if order is None:
            raise HTTPException(404, "Заявка не найдена")
        application = assignment_confirmation.application_for(order, account_id) or {}
        confirmation = application.get(assignment_confirmation.FIELD) or {}
        if confirmation.get("revision") != revision:
            raise HTTPException(409, "Назначение изменилось. Откройте заявку снова")
        is_assigned = account_id in crew_storage.assigned(order)
        if assignment_confirmation.public_status(application) == decision:
            if is_assigned and order.get("status") in assignment_confirmation.ACTIVE:
                return order_for_user(order, user)
            return None
        if not is_assigned or assignment_confirmation.pending(order, account_id) is None:
            raise HTTPException(409, "Назначение уже не ждет ответа")
        if accepted:
            order_lifecycle.require_active(order)
        order_changes.require_review(order, account_id)
        if not accepted:
            if _read_attendance_in_connection(connection, str(order["id"]), account_id):
                raise HTTPException(409, "По заявке уже есть отметка. Обратитесь к логисту")
            if reason is not None:
                reason = clean_decline_reason(reason)
            withdraw_worker_from_order(connection, order, account_id, reason="assignment_declined")
            start = crew_storage.scheduled_start(order)
            at = parse_db_datetime(application["decided_at"])
            order.setdefault("_decline_history", {})[str(application["id"])] = {
                "worker_id": account_id, "reason": reason or "", "decided_at": application["decided_at"],
                "minutes_left": int((start - at).total_seconds() // 60) if start else None,
            }
            order_changes.clear(order, account_id)
        confirmation["status"] = decision
        if accepted:
            logist_alerts.enqueue(order, "worker_confirmed", revision)
        write_order_in_connection(connection, order)
        record_audit_event_in_connection(
            connection, event_type="order_assignment_decided", outcome="success",
            actor_account_id=account_id, actor_username=str(user.get("username") or ""),
            target_type="order", target_id=str(order["id"]),
            details={"revision": revision, "accepted": accepted},
        )
        if not _is_sqlite_connection(connection):
            connection.commit()
    if not accepted and background_tasks is not None:
        background_tasks.add_task(order_push.notify_assignment_declined, str(order["id"]), account_id,
                                  "assignment_declined", application.get("decided_at"))
    return order_for_user(order, user)


def apply_to_order_atomically(
    order_id: str,
    user: dict[str, Any],
    terms_revision: str | None = None,
) -> dict[str, Any]:
    require_role(user, "worker")
    account_id = str(user.get("sub") or "")
    profile = get_account_profile(user)
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        order = read_order_in_connection(connection, order_id, for_update=True)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        order_lifecycle.require_active(order)
        if str(order.get("status") or "") != "PROCESSED":
            raise HTTPException(status_code=409, detail="order is not accepting applications")
        if not worker_can_discover_order(order, profile):
            raise HTTPException(status_code=403, detail="order is unavailable for this worker")
        applications = [
            dict(item)
            for item in order.get("applications") or []
            if isinstance(item, dict)
        ]
        existing = _worker_application(order, account_id)
        if existing is None:
            current_revision = order_changes.revision(order)
            if current_revision is not None and terms_revision != current_revision:
                raise HTTPException(409, "Заявка изменилась. Откройте ее снова и проверьте условия")
            existing = {
                "id": str(uuid4()),
                "order_id": str(order.get("id") or order_id),
                "worker_id": account_id,
                "worker_name": str(user.get("username") or "Исполнитель"),
                "status": "PENDING",
                "created_at": serialize_datetime(utc_now()),
            }
            applications.append(existing)
            order["applications"] = applications
            logist_alerts.enqueue(order, "worker_applied", existing["id"])
            write_order_in_connection(connection, order)
            record_audit_event_in_connection(
                connection,
                event_type="order_application_created",
                outcome="success",
                actor_account_id=account_id,
                actor_username=str(user.get("username") or ""),
                target_type="order",
                target_id=str(order.get("id") or order_id),
            )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return existing


def decide_order_application_atomically(
    order_id: str,
    application_id: str,
    decision: str,
    user: dict[str, Any],
) -> dict[str, Any]:
    require_role(user, "logist", "client")
    role = str(user.get("role") or "")
    profile = get_account_profile(user) if role == "logist" else None
    normalized_decision = decision.strip().upper()
    if normalized_decision not in {"APPROVED", "REJECTED"}:
        raise HTTPException(status_code=422, detail="invalid application decision")
    with db_connection() as connection:
        if _is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        order = read_order_in_connection(connection, order_id, for_update=True)
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        if role == "logist":
            allowed = logist_owns_order(order, user, profile=profile)
        else:
            allowed = str(order.get("created_by") or "") == str(
                user.get("sub") or ""
            )
        if not allowed:
            raise HTTPException(status_code=403, detail="insufficient permissions")
        order_lifecycle.require_active(order)
        if order.get("status") in {"JUNK", "CONVERTED", "DONE_PENDING"}:
            raise HTTPException(409, "Набор завершен")
        applications = [
            dict(item)
            for item in order.get("applications") or []
            if isinstance(item, dict)
        ]
        application = next(
            (
                item
                for item in applications
                if str(item.get("id") or "") == application_id
            ),
            None,
        )
        if application is None:
            raise HTTPException(status_code=404, detail="application not found")
        assigned = [str(item) for item in order.get("assigned_worker_ids") or []]
        worker_id = str(application.get("worker_id") or "")
        if normalized_decision == "APPROVED":
            logist_admin.require_action(connection, user, "can_approve_workers")
            if application.get("decision_reason") == "order_changes_declined":
                raise HTTPException(409, "Исполнитель отказался от новых условий")
            if application.get("decision_reason") == "assignment_declined":
                raise HTTPException(409, "Исполнитель отказался от выхода")
            if order_changes.notice(order, worker_id):
                raise HTTPException(409, "Исполнитель еще не принял новые условия")
        if normalized_decision == "APPROVED" and worker_id not in assigned:
            workers_count = int(order.get("workers_count") or 1)
            if len(assigned) >= workers_count:
                raise HTTPException(status_code=409, detail="all worker slots are filled")
            assigned.append(worker_id)
            if order.get("status") in assignment_confirmation.ACTIVE:
                assignment_confirmation.request(application)
        application["status"] = normalized_decision
        application["decided_at"] = serialize_datetime(utc_now())
        application["decided_by"] = str(user.get("sub") or "")
        order["applications"] = applications
        order["assigned_worker_ids"] = assigned
        recruitment_closed = False
        rejected_pending_count = 0
        if normalized_decision == "APPROVED" and len(assigned) >= int(
            order.get("workers_count") or 1
        ):
            rejected_pending_count = close_recruitment_in_order(
                order,
                actor_id=str(user.get("sub") or ""),
            )
            recruitment_closed = True
        write_order_in_connection(connection, order)
        record_audit_event_in_connection(
            connection,
            event_type="order_application_decided",
            outcome="success",
            actor_account_id=str(user.get("sub") or ""),
            actor_username=str(user.get("username") or ""),
            target_type="application",
            target_id=application_id,
            details={"decision": normalized_decision},
        )
        if recruitment_closed:
            record_audit_event_in_connection(
                connection,
                event_type="order_recruitment_closed",
                outcome="success",
                actor_account_id=str(user.get("sub") or ""),
                actor_username=str(user.get("username") or ""),
                target_type="order",
                target_id=str(order.get("id") or order_id),
                details={
                    "assigned_count": len(assigned),
                    "required_count": int(order.get("workers_count") or 1),
                    "rejected_pending_count": rejected_pending_count,
                    "reason": "all_slots_filled",
                },
            )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return application


def review_order_worker_atomically(
    order_id: str, worker_id: str, result: str, user: dict[str, Any], *, reason: str = "",
) -> dict[str, Any]:
    from app.worker_ratings import submit_review
    return submit_review(order_id, worker_id, result, user, reason=reason)


def _order_amount(order: dict[str, Any], worker_id: str | None = None) -> int:
    # A worker is guaranteed at least the order's minimum payable time. Prefer
    # an explicit performer rate when one exists. A legacy order's stated total
    # budget is the fallback and is shared between worker slots.
    def _int(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    recorded_hours = (order.get("worker_hours") or {}).get(worker_id) if worker_id else None
    hours = max(
        _int(recorded_hours if recorded_hours is not None else order.get("hours")),
        _int(order.get("min_time")),
    )
    rate = (
        _int(order.get("price_per_hour"))
        or _int(order.get("price_state"))
        or _int(order.get("price_regular"))
    )
    if rate > 0:
        if order.get("work_mode") == "shift":
            return rate
        return max(0, rate * hours)

    total_budget = _int(order.get("individual_price")) or _int(
        order.get("legal_price")
    )
    workers_count = max(1, _int(order.get("workers_count")))
    return max(0, total_budget // workers_count)


def account_finance(user: dict[str, Any]) -> dict[str, Any]:
    require_role(user, "worker")
    account_id = str(user.get("sub") or "")
    assigned_orders = [
        order
        for order in list_orders()
        if account_id in [str(item) for item in order.get("assigned_worker_ids") or []]
    ]
    transactions = []
    for order in assigned_orders:
        status = str(order.get("status") or "")
        if status not in {"DONE_PENDING", "CONVERTED"}:
            continue
        amount = _order_amount(order, account_id)
        transactions.append(
            {
                "id": f"accrual-{order.get('id') or order.get('external_order_id')}",
                "order_id": str(order.get("id") or ""),
                "title": str(order.get("title") or "Выполненный заказ"),
                "amount": amount,
                "status": "available" if status == "CONVERTED" else "pending",
                "date": str(order.get("updated_at") or order.get("scheduled_at") or ""),
            }
        )
    available = sum(
        item["amount"] for item in transactions if item["status"] == "available"
    )
    pending = sum(
        item["amount"] for item in transactions if item["status"] == "pending"
    )
    return {
        "currency": "RUB",
        "available": available,
        "pending": pending,
        "total_accrued": available,
        "transactions": transactions,
        "payout": {
            "method": get_account_profile(user).get("payout_method") or "",
            "configured": bool(get_account_profile(user).get("payout_method")),
        },
    }


def account_dashboard(user: dict[str, Any]) -> dict[str, Any]:
    role = str(user.get("role") or "")
    account_id = str(user.get("sub") or "")
    all_orders = list_orders()
    profile = get_account_profile(user)
    visible_orders = orders_for_user(all_orders, user, profile=profile)
    summary: dict[str, Any]
    if role == "worker":
        applications = [
            _worker_application(order, account_id)
            for order in all_orders
        ]
        applications = [item for item in applications if item is not None]
        assigned = [
            order
            for order in all_orders
            if account_id in [str(item) for item in order.get("assigned_worker_ids") or []]
        ]
        finance = account_finance(user)
        summary = {
            "available_orders": sum(
                str(order.get("status") or "") == "PROCESSED"
                and _worker_application(order, account_id) is None
                for order in visible_orders
            ),
            "pending_applications": sum(
                str(item.get("status") or "") == "PENDING" for item in applications
            ),
            "active_orders": sum(
                str(order.get("status") or "")
                in {"PROCESSED", "IN_PROCESS", "DONE_PENDING"}
                for order in assigned
            ),
            "completed_orders": sum(
                str(order.get("status") or "") == "CONVERTED" for order in assigned
            ),
            "available_balance": finance["available"],
        }
    elif role == "client":
        summary = {
            "total_orders": len(visible_orders),
            "active_orders": sum(
                str(order.get("status") or "")
                in {"NEW", "PROCESSED", "IN_PROCESS", "DONE_PENDING"}
                for order in visible_orders
            ),
            "completed_orders": sum(
                str(order.get("status") or "") == "CONVERTED"
                for order in visible_orders
            ),
        }
    else:
        summary = {
            "total_orders": len(visible_orders),
            "new_orders": sum(
                str(order.get("status") or "") == "NEW" for order in visible_orders
            ),
            "active_orders": sum(
                str(order.get("status") or "") in {"PROCESSED", "IN_PROCESS"}
                for order in visible_orders
            ),
            "pending_applications": sum(
                str(item.get("status") or "") == "PENDING"
                for order in visible_orders
                for item in order.get("applications") or []
                if isinstance(item, dict)
            ),
        }
    next_orders = sorted(
        [
            order
            for order in visible_orders
            if str(order.get("status") or "")
            not in {"CONVERTED", "JUNK"}
        ],
        key=lambda order: str(order.get("scheduled_at") or "9999"),
    )
    return {
        "role": role,
        "username": str(user.get("username") or ""),
        "profile": profile,
        "summary": summary,
        "next_order": next_orders[0] if next_orders else None,
    }


def _chat_thread_id(order_id: str, thread_type: str) -> str:
    return f"chat-{order_id}-{thread_type}"


def _canonical_order_chat_type(order: dict[str, Any]) -> str:
    if str(order.get("created_by_role") or "") == "client":
        return "clientWorker"
    return "workerLogist"


def _is_chat_archived(row: Any, order: dict[str, Any] | None) -> bool:
    # All read/send paths must observe terminal order status immediately,
    # including when no thread-list refresh has updated the stored flag yet.
    return bool(row[3]) or str((order or {}).get("status") or "") in {"CONVERTED", "JUNK"}


def _ensure_chat_thread_in_connection(
    connection: Any,
    order: dict[str, Any],
    thread_type: str,
) -> str:
    order_id = str(order.get("id") or order.get("external_order_id") or "")
    thread_id = _chat_thread_id(order_id, thread_type)
    archived = str(order.get("status") or "") in {"CONVERTED", "JUNK"}
    created = False
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {CHAT_THREADS_TABLE_NAME}(
                    thread_id, order_id, thread_type, is_archived, requires_attention
                ) VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT(order_id, thread_type) DO UPDATE SET
                    is_archived = excluded.is_archived
                RETURNING (xmax = 0)
                """,
                (
                    thread_id,
                    order_id,
                    thread_type,
                    archived,
                    thread_type == "clientLogist",
                ),
            )
            created = bool(cursor.fetchone()[0])
    else:
        cursor = connection.execute(
            f"""
            INSERT OR IGNORE INTO {CHAT_THREADS_TABLE_NAME}(
                thread_id, order_id, thread_type, is_archived, requires_attention
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                thread_id,
                order_id,
                thread_type,
                1 if archived else 0,
                1 if thread_type == "clientLogist" else 0,
            ),
        )
        created = cursor.rowcount > 0
        connection.execute(
            f"UPDATE {CHAT_THREADS_TABLE_NAME} SET is_archived = ? WHERE thread_id = ?",
            (1 if archived else 0, thread_id),
        )
    if created:
        message_id = str(uuid4())
        message = "Чат создан для рабочих вопросов по заказу."
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO {CHAT_MESSAGES_TABLE_NAME}(
                        message_id, thread_id, sender_role, sender_name,
                        message_text, is_system
                    ) VALUES (%s, %s, 'system', 'GPM', %s, TRUE)
                    """,
                    (message_id, thread_id, message),
                )
        else:
            connection.execute(
                f"""
                INSERT INTO {CHAT_MESSAGES_TABLE_NAME}(
                    message_id, thread_id, sender_role, sender_name,
                    message_text, is_system
                ) VALUES (?, ?, 'system', 'GPM', ?, 1)
                """,
                (message_id, thread_id, message),
            )
    return thread_id


def _ensure_order_chat_threads(connection: Any, orders: list[dict[str, Any]]) -> None:
    for order in orders:
        if order.get("moderation_parent_id"):
            continue
        order_id = str(order.get("id") or order.get("external_order_id") or "")
        if not order_id:
            continue
        assigned = [str(item) for item in order.get("assigned_worker_ids") or []]
        if assigned:
            _ensure_chat_thread_in_connection(
                connection,
                order,
                _canonical_order_chat_type(order),
            )


def _read_chat_thread_in_connection(connection: Any, thread_id: str) -> Any:
    query = f"""
        SELECT thread_id, order_id, thread_type, is_archived,
               requires_attention, created_at, updated_at
        FROM {CHAT_THREADS_TABLE_NAME}
        WHERE thread_id = {{placeholder}}
    """
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(query.format(placeholder="%s"), (thread_id,))
            return cursor.fetchone()
    return connection.execute(query.format(placeholder="?"), (thread_id,)).fetchone()


def _chat_thread_access(
    connection: Any,
    row: Any,
    user: dict[str, Any],
    *,
    profile: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    if row is None:
        return False, None
    order = read_order_in_connection(connection, str(row[1]))
    if order is None:
        return False, None
    role = str(user.get("role") or "")
    account_id = str(user.get("sub") or "")
    thread_type = str(row[2])
    if thread_type != _canonical_order_chat_type(order):
        return False, order
    if role == "logist":
        return logist_owns_order(order, user, profile=profile), order
    if role == "client":
        return (
            order.get("created_by") == account_id
            and thread_type == "clientWorker",
            order,
        )
    if role == "worker":
        assigned = [str(item) for item in order.get("assigned_worker_ids") or []]
        return account_id in assigned, order
    return False, order


def _chat_participants(
    connection: Any, order: dict[str, Any], thread_type: str
) -> list[dict[str, Any]]:
    account_roles: dict[str, str] = {}
    creator_id = str(order.get("created_by") or "")
    logist_id = str(order.get("logist_account_id") or "")
    if not logist_id and order.get("created_by_role") == "logist":
        logist_id = creator_id
    if not logist_id:
        phone = normalized_phone_identity(order.get("logist_phone"))
        if phone:
            matches = _active_logist_ids_for_phone(connection, phone)
            if len(matches) == 1:
                logist_id = matches[0]
    if logist_id:
        account_roles[logist_id] = "logist"
    if thread_type == "clientWorker" and creator_id:
        account_roles[creator_id] = "client"

    assigned = crew_storage.assigned(order)
    leader_id = str(order.get("crew_leader_account_id") or "")
    if leader_id in assigned:
        account_roles.setdefault(leader_id, "worker")
    for worker_id in assigned:
        account_roles.setdefault(worker_id, "worker")
    if not account_roles:
        return []

    sqlite = _is_sqlite_connection(connection)
    if sqlite:
        display_name = (
            "CASE WHEN json_valid(p.data) THEN json_extract(p.data, '$.display_name') END"
        )
        in_roster = "a.account_id IN (SELECT value FROM json_each(?))"
    else:
        display_name = "p.data->>'display_name'"
        in_roster = "a.account_id = ANY(%s)"
    query = f"""
        SELECT a.account_id, a.role, NULLIF({display_name}, a.username)
        FROM {ACCOUNTS_TABLE_NAME} a
        LEFT JOIN {PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
        WHERE a.is_active = TRUE AND {in_roster}
    """
    ids = list(account_roles)
    if sqlite:
        rows = connection.execute(query, (json.dumps(ids),)).fetchall()
    else:
        with connection.cursor() as cursor:
            cursor.execute(query, (ids,))
            rows = cursor.fetchall()
    names = {
        str(account_id): str(name or "").strip()
        for account_id, role, name in rows
        if account_roles.get(str(account_id)) == role
    }
    return [
        {
            "name": names[account_id],
            "role": role,
            "is_leader": role == "worker" and account_id == leader_id,
        }
        for account_id, role in account_roles.items()
        if account_id in names
    ]


def _chat_thread_title(thread_type: str, order: dict[str, Any]) -> str:
    external_order_id = str(order.get("external_order_id") or "").strip()
    if str(order.get("source") or "") in {"external", "crm"} and external_order_id:
        return f"Заявка № {external_order_id}"
    return str(order.get("title") or f"Заказ № {order.get('id') or ''}")


def _messages_for_thread_in_connection(connection: Any, thread_id: str) -> list[Any]:
    query = f"""
        SELECT message_id, thread_id, sender_account_id, sender_role,
               sender_name, message_text, created_at, is_system
        FROM {CHAT_MESSAGES_TABLE_NAME}
        WHERE thread_id = {{placeholder}}
        ORDER BY created_at ASC, message_id ASC
    """
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(query.format(placeholder="%s"), (thread_id,))
            return list(cursor.fetchall())
    return list(connection.execute(query.format(placeholder="?"), (thread_id,)).fetchall())


def _chat_read_at(connection: Any, thread_id: str, account_id: str) -> datetime | None:
    if not _is_sqlite_connection(connection):
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT read_at FROM {CHAT_READS_TABLE_NAME} WHERE thread_id = %s AND account_id = %s",
                (thread_id, account_id),
            )
            row = cursor.fetchone()
    else:
        row = connection.execute(
            f"SELECT read_at FROM {CHAT_READS_TABLE_NAME} WHERE thread_id = ? AND account_id = ?",
            (thread_id, account_id),
        ).fetchone()
    return parse_db_datetime(row[0]) if row else None


def _serialize_chat_message(row: Any, account_id: str = "") -> dict[str, Any]:
    created_at = parse_db_datetime(row[6]) or utc_now()
    return {
        "id": str(row[0]),
        "thread_id": str(row[1]),
        "sender_role": str(row[3]),
        "sender_name": str(row[4]),
        "text": str(row[5]),
        "created_at": serialize_datetime(created_at),
        "is_system": bool(row[7]),
        "is_own": bool(account_id) and str(row[2] or "") == account_id,
    }


def list_account_chat_threads(user: dict[str, Any]) -> list[dict[str, Any]]:
    orders = list_orders()
    account_id = str(user.get("sub") or "")
    profile = (
        get_account_profile(user)
        if str(user.get("role") or "") == "logist"
        else None
    )
    result: list[dict[str, Any]] = []
    with db_connection() as connection:
        _ensure_order_chat_threads(connection, orders)
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT thread_id, order_id, thread_type, is_archived,
                           requires_attention, created_at, updated_at
                    FROM {CHAT_THREADS_TABLE_NAME}
                    ORDER BY updated_at DESC
                    """
                )
                rows = cursor.fetchall()
        else:
            rows = connection.execute(
                f"""
                SELECT thread_id, order_id, thread_type, is_archived,
                       requires_attention, created_at, updated_at
                FROM {CHAT_THREADS_TABLE_NAME}
                ORDER BY updated_at DESC
                """
            ).fetchall()
        for row in rows:
            allowed, order = _chat_thread_access(
                connection, row, user, profile=profile
            )
            if not allowed or order is None:
                continue
            messages = _messages_for_thread_in_connection(connection, str(row[0]))
            last_message = messages[-1] if messages else None
            read_at = _chat_read_at(connection, str(row[0]), account_id)
            unread = sum(
                (parse_db_datetime(message[6]) or utc_now()) > (read_at or datetime.min.replace(tzinfo=timezone.utc))
                and str(message[2] or "") != account_id
                for message in messages
            )
            updated_at = (
                parse_db_datetime(last_message[6])
                if last_message is not None
                else parse_db_datetime(row[6])
            ) or utc_now()
            result.append(
                {
                    "id": str(row[0]),
                    "order_id": str(row[1]),
                    "type": str(row[2]),
                    "title": _chat_thread_title(str(row[2]), order),
                    "subtitle": (
                        str(last_message[5])
                        if last_message is not None
                        else str(order.get("city") or "")
                    ),
                    "is_archived": _is_chat_archived(row, order),
                    "requires_logist_attention": bool(row[4]),
                    "unread_count": unread,
                    "updated_at": serialize_datetime(updated_at),
                }
            )
        if not _is_sqlite_connection(connection):
            connection.commit()
    result.sort(
        key=lambda thread: str(thread.get("updated_at") or ""),
        reverse=True,
    )
    return result


def get_account_chat_messages(
    thread_id: str,
    user: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    profile = (
        get_account_profile(user)
        if str(user.get("role") or "") == "logist"
        else None
    )
    with db_connection() as connection:
        row = _read_chat_thread_in_connection(connection, thread_id)
        allowed, order = _chat_thread_access(
            connection, row, user, profile=profile
        )
        if not allowed or row is None or order is None:
            raise HTTPException(status_code=404, detail="chat thread not found")
        participants = _chat_participants(connection, order, str(row[2]))
        messages = [
            _serialize_chat_message(item, str(user.get("sub") or ""))
            for item in _messages_for_thread_in_connection(connection, thread_id)
        ]
        account_id = str(user.get("sub") or "")
        read_at = messages[-1]["created_at"] if messages else serialize_datetime(utc_now())
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO {CHAT_READS_TABLE_NAME}(thread_id, account_id, read_at)
                    VALUES (%s, %s, %s)
                    ON CONFLICT(thread_id, account_id) DO UPDATE
                    SET read_at = GREATEST(gpm_app_chat_reads.read_at, EXCLUDED.read_at)
                    """,
                    (thread_id, account_id, read_at),
                )
            connection.commit()
        else:
            connection.execute(
                f"""
                INSERT INTO {CHAT_READS_TABLE_NAME}(thread_id, account_id, read_at)
                VALUES (?, ?, ?)
                ON CONFLICT(thread_id, account_id) DO UPDATE
                SET read_at = MAX(read_at, excluded.read_at)
                """,
                (thread_id, account_id, read_at),
            )
    thread = {
        "id": str(row[0]),
        "order_id": str(row[1]),
        "type": str(row[2]),
        "title": _chat_thread_title(str(row[2]), order),
        "subtitle": messages[-1]["text"] if messages else str(order.get("city") or ""),
        "is_archived": _is_chat_archived(row, order),
        "requires_logist_attention": bool(row[4]),
        "unread_count": 0,
        "participants": participants,
        "updated_at": messages[-1]["created_at"] if messages else serialize_datetime(
            parse_db_datetime(row[6]) or utc_now()
        ),
    }
    return thread, messages


def send_account_chat_message(
    thread_id: str,
    text: str,
    user: dict[str, Any],
    client_message_id: str | None = None,
) -> dict[str, Any]:
    try:
        clean_text = bounded_text(text, "message", max_length=2000, required=True)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    try:
        message_id = str(UUID(client_message_id)) if client_message_id else str(uuid4())
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(status_code=400, detail="invalid client_message_id") from error
    profile = get_account_profile(user)
    with db_connection() as connection:
        row = _read_chat_thread_in_connection(connection, thread_id)
        allowed, order = _chat_thread_access(
            connection, row, user, profile=profile
        )
        if not allowed or row is None:
            raise HTTPException(status_code=404, detail="chat thread not found")
        account_id = str(user.get("sub") or "")
        # A retry must return the original message, including after archival.
        existing = next(
            (item for item in _messages_for_thread_in_connection(connection, thread_id)
             if str(item[0]) == message_id), None
        )
        if existing is not None:
            if str(existing[2]) != account_id or str(existing[5]) != clean_text:
                raise HTTPException(status_code=409, detail="message id already used")
            return _serialize_chat_message(existing, account_id)
        if _is_chat_archived(row, order):
            raise HTTPException(status_code=409, detail="chat thread is archived")
        role = str(user.get("role") or "")
        sender_name = str(
            profile.get("display_name")
            or user.get("username")
            or "Пользователь"
        )
        created_at = serialize_datetime(utc_now())
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO {CHAT_MESSAGES_TABLE_NAME}(
                        message_id, thread_id, sender_account_id, sender_role,
                        sender_name, message_text, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT(message_id) DO NOTHING
                    """,
                    (message_id, thread_id, account_id, role, sender_name, clean_text, created_at),
                )
                inserted = cursor.rowcount > 0
                cursor.execute(
                    f"""
                    UPDATE {CHAT_THREADS_TABLE_NAME}
                    SET updated_at = NOW(),
                        requires_attention = CASE
                            WHEN %s <> 'logist' THEN TRUE
                            ELSE requires_attention
                        END
                    WHERE thread_id = %s AND %s
                    """,
                    (role, thread_id, inserted),
                )
        else:
            inserted = connection.execute(
                f"""
                INSERT INTO {CHAT_MESSAGES_TABLE_NAME}(
                    message_id, thread_id, sender_account_id, sender_role,
                    sender_name, message_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO NOTHING
                """,
                (message_id, thread_id, account_id, role, sender_name, clean_text, created_at),
            ).rowcount > 0
            connection.execute(
                f"""
                UPDATE {CHAT_THREADS_TABLE_NAME}
                SET updated_at = CURRENT_TIMESTAMP,
                    requires_attention = CASE
                        WHEN ? <> 'logist' THEN 1
                        ELSE requires_attention
                    END
                WHERE thread_id = ? AND ?
                """,
                (role, thread_id, inserted),
            )
        result = next(
            (item for item in _messages_for_thread_in_connection(connection, thread_id)
             if str(item[0]) == message_id), None
        )
        if result is None or str(result[2]) != account_id or str(result[5]) != clean_text:
            raise HTTPException(status_code=409, detail="message id already used")
        if inserted:
            record_audit_event_in_connection(
                connection,
                event_type="chat_message_sent",
                outcome="success",
                actor_account_id=account_id,
                actor_username=str(user.get("username") or ""),
                target_type="chat_thread",
                target_id=thread_id,
            )
        if not _is_sqlite_connection(connection):
            connection.commit()
    return _serialize_chat_message(result, account_id)


def set_chat_attention(
    thread_id: str,
    user: dict[str, Any],
    *,
    requires_attention: bool,
) -> None:
    profile = (
        get_account_profile(user)
        if str(user.get("role") or "") == "logist"
        else None
    )
    with db_connection() as connection:
        row = _read_chat_thread_in_connection(connection, thread_id)
        allowed, _ = _chat_thread_access(
            connection, row, user, profile=profile
        )
        if not allowed or row is None:
            raise HTTPException(status_code=404, detail="chat thread not found")
        role = str(user.get("role") or "")
        if not requires_attention and role != "logist":
            raise HTTPException(status_code=403, detail="insufficient permissions")
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE {CHAT_THREADS_TABLE_NAME} SET requires_attention = %s, updated_at = NOW() WHERE thread_id = %s",
                    (requires_attention, thread_id),
                )
            connection.commit()
        else:
            connection.execute(
                f"UPDATE {CHAT_THREADS_TABLE_NAME} SET requires_attention = ?, updated_at = CURRENT_TIMESTAMP WHERE thread_id = ?",
                (1 if requires_attention else 0, thread_id),
            )


def request_chat_support(thread_id: str, user: dict[str, Any]) -> str:
    profile = (
        get_account_profile(user)
        if str(user.get("role") or "") == "logist"
        else None
    )
    with db_connection() as connection:
        row = _read_chat_thread_in_connection(connection, thread_id)
        allowed, order = _chat_thread_access(
            connection, row, user, profile=profile
        )
        if not allowed or row is None or order is None:
            raise HTTPException(status_code=404, detail="chat thread not found")
        if str(user.get("role") or "") == "logist":
            raise HTTPException(status_code=422, detail="logist support is already present")
        if not _is_sqlite_connection(connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE {CHAT_THREADS_TABLE_NAME} SET requires_attention = TRUE, updated_at = NOW() WHERE thread_id = %s",
                    (thread_id,),
                )
            connection.commit()
        else:
            connection.execute(
                f"UPDATE {CHAT_THREADS_TABLE_NAME} SET requires_attention = 1, updated_at = CURRENT_TIMESTAMP WHERE thread_id = ?",
                (thread_id,),
            )
    return thread_id


@app.get("/attendance", response_class=HTMLResponse)
async def guest_attendance_code_form() -> HTMLResponse:
    return _attendance_html_page(
        title="Подтверждение присутствия",
        content="""
          <h1>Подтверждение присутствия</h1>
          <p>Введите восьмизначный код, который показывает исполнитель.</p>
          <form method="post" action="/attendance/confirm-code">
            <input name="request_code" minlength="8" maxlength="8" required autocomplete="one-time-code" inputmode="text">
            <button type="submit">Продолжить</button>
          </form>
          <p class="muted">Код действует 1 минуту.</p>
        """,
    )


@app.get("/attendance/confirm/{token}", response_class=HTMLResponse)
async def guest_attendance_confirmation(token: str) -> HTMLResponse:
    try:
        context = await asyncio.to_thread(
            public_attendance_confirmation_context, token=token
        )
    except HTTPException as error:
        return _attendance_error_page(error)
    return _attendance_html_page(
        title="Подтверждение присутствия",
        content=_attendance_confirmation_form(
            context, f"/attendance/confirm/{token}"
        ),
    )


@app.post("/attendance/confirm/{token}", response_class=HTMLResponse)
async def post_guest_attendance_confirmation(token: str) -> HTMLResponse:
    try:
        result = await asyncio.to_thread(guest_confirm_attendance, token=token)
    except HTTPException as error:
        return _attendance_error_page(error)
    return _attendance_completion_code_page(result)


@app.post("/attendance/confirm-code", response_class=HTMLResponse)
async def post_guest_attendance_request_code(request: Request) -> HTMLResponse:
    body = await request.body()
    if len(body) > 1024:
        return _attendance_error_page(
            HTTPException(status_code=413, detail="request is too large")
        )
    try:
        fields = parse_qs(body.decode("utf-8"), keep_blank_values=False)
        request_code = str(fields.get("request_code", [""])[0]).strip().upper()
        context = await asyncio.to_thread(
            public_attendance_confirmation_context,
            request_code=request_code,
        )
    except (UnicodeDecodeError, IndexError, HTTPException) as error:
        if isinstance(error, HTTPException):
            return _attendance_error_page(error)
        return _attendance_error_page(
            HTTPException(status_code=422, detail="invalid code")
        )
    escaped_code = html.escape(request_code, quote=True)
    confirmation_form = _attendance_confirmation_form(
        context, "/attendance/confirm-request-code"
    ).replace(
        "<button type=\"submit\">",
        f'<input type="hidden" name="request_code" value="{escaped_code}"><button type="submit">',
        1,
    )
    return _attendance_html_page(
        title="Подтверждение присутствия",
        content=confirmation_form,
    )


@app.post("/attendance/confirm-request-code", response_class=HTMLResponse)
async def confirm_guest_attendance_request_code(request: Request) -> HTMLResponse:
    body = await request.body()
    if len(body) > 1024:
        return _attendance_error_page(
            HTTPException(status_code=413, detail="request is too large")
        )
    try:
        fields = parse_qs(body.decode("utf-8"), keep_blank_values=False)
        request_code = str(fields.get("request_code", [""])[0]).strip().upper()
        result = await asyncio.to_thread(
            guest_confirm_attendance,
            request_code=request_code,
        )
    except (UnicodeDecodeError, IndexError, HTTPException) as error:
        if isinstance(error, HTTPException):
            return _attendance_error_page(error)
        return _attendance_error_page(
            HTTPException(status_code=422, detail="invalid code")
        )
    return _attendance_completion_code_page(result)


@app.on_event("startup")
async def startup() -> None:
    validate_runtime_configuration()
    await asyncio.to_thread(init_db)
    if is_production_environment() and not await asyncio.to_thread(
        database_has_active_accounts
    ):
        raise RuntimeError("at least one active DB-backed app account is required")
    if order_push._directory() is not None:
        app.state.alert_task = asyncio.create_task(logist_alerts.run())


@app.on_event("shutdown")
async def stop_alerts():
    task = getattr(app.state, "alert_task", None)
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@app.get("/health")
async def health() -> dict[str, str]:
    try:
        storage = await asyncio.to_thread(check_database_health)
    except Exception as error:
        raise HTTPException(status_code=503, detail="database unavailable") from error
    return {
        "status": "ok",
        "storage": storage,
    }


@app.post("/app-api/auth/register")
async def register_with_invitation(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    invitation = str(payload.get("invitation") or "").strip()
    password = str(payload.get("password") or "")
    password_confirmation = str(payload.get("password_confirmation") or "")
    expected_role = str(payload.get("role") or "").strip().lower() or None
    if not invitation or not password:
        raise HTTPException(status_code=400, detail="invitation and password are required")
    if (
        len(invitation) > 200
        or len(password) > MAX_PASSWORD_LENGTH
        or len(password_confirmation) > MAX_PASSWORD_LENGTH
    ):
        raise HTTPException(status_code=400, detail="invalid registration payload")
    if password != password_confirmation:
        raise HTTPException(status_code=400, detail="passwords do not match")
    audit_details = {
        "remote_ip": request.client.host if request.client else None,
        "user_agent": (request.headers.get("user-agent") or "")[:256],
    }
    account = await asyncio.to_thread(
        redeem_account_invitation,
        invitation,
        password,
        expected_role=expected_role,
        nationality=payload.get("nationality"),
        require_worker_nationality=True,
        audit_details=audit_details,
    )
    return {
        "success": True,
        "username": account["username"],
        "role": account["role"],
    }


@app.post("/app-api/auth/login")
async def login(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    if not username or not password:
        raise HTTPException(status_code=400, detail="login and password are required")
    audit_details = {
        "remote_ip": request.client.host if request.client else None,
        "user_agent": (request.headers.get("user-agent") or "")[:256],
    }
    account = await asyncio.to_thread(
        check_app_credentials,
        username,
        password,
        audit_details=audit_details,
    )
    role = account["role"]

    return {
        "access_token": account["access_token"],
        "token_type": "bearer",
        "role": role,
        "username": account["username"],
    }


@app.post("/app-api/auth/logout")
async def logout(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, bool]:
    user = await authenticated_user(authorization)
    audit_details = {
        "remote_ip": request.client.host if request.client else None,
        "user_agent": (request.headers.get("user-agent") or "")[:256],
    }
    await asyncio.to_thread(revoke_session, user, audit_details=audit_details)
    return {"success": True}


@app.get("/app-api/me")
async def me(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    return {
        "username": str(user.get("username") or ""),
        "role": str(user.get("role") or ""),
    }


@app.get("/app-api/logist/workers")
async def get_workers_for_staff(
    response: Response,
    authorization: str | None = Header(default=None),
    q: str = Query(default="", max_length=100),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    return await asyncio.to_thread(list_worker_profiles, user, query=q, offset=offset, limit=limit)


@app.get("/app-api/logist/workers/{worker_id}")
async def get_worker_profile_for_staff(
    worker_id: str, response: Response, authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    await asyncio.to_thread(require_company_logist, user)
    summary = await asyncio.to_thread(worker_summary, worker_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="worker not found")
    summary["declines"] = await asyncio.to_thread(worker_decline_history, worker_id, user)
    return {"profile": summary}


@app.patch("/app-api/logist/workers/{worker_id}")
async def patch_worker_profile_for_staff(worker_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    require_role(user, "logist")
    patch = await bounded_json_payload(request, max_bytes=4096)
    profile = await asyncio.to_thread(staff_update_worker_profile, worker_id, patch, user)
    return {"profile": profile}


@app.get("/app-api/admin/logists")
async def get_admin_logists(
    response: Response, authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    return {"logists": await asyncio.to_thread(logist_admin.list_logists, user)}


@app.patch("/app-api/admin/logists/{crm_id}")
async def patch_admin_logist(
    crm_id: int, request: Request, response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    patch = await bounded_json_payload(request, max_bytes=2048)
    policy = await asyncio.to_thread(logist_admin.update_policy, user, crm_id, patch)
    return {"success": True, "policy": policy}


@app.get("/app-api/me/profile")
async def my_profile(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    return {"profile": await asyncio.to_thread(get_account_profile, user)}


@app.patch("/app-api/me/profile")
async def patch_my_profile(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    try:
        patch = await request.json()
        if not isinstance(patch, dict):
            raise ValueError("payload must be an object")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    profile = await asyncio.to_thread(update_account_profile, user, patch)
    return {"success": True, "profile": profile}


async def bounded_json_payload(request: Request, *, max_bytes: int) -> dict[str, Any]:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(status_code=413, detail="request is too large")
        except ValueError as error:
            raise HTTPException(status_code=400, detail="invalid content-length") from error
    body = await request.body()
    if len(body) > max_bytes:
        raise HTTPException(status_code=413, detail="request is too large")
    try:
        payload = json.loads(body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(status_code=400, detail="invalid JSON") from error
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="payload must be an object")
    return payload


@app.get("/app-api/me/verifications")
async def get_my_verifications(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    submissions = await asyncio.to_thread(my_worker_verifications, user)
    return {"submissions": submissions}


@app.post("/app-api/me/verifications/{verification_type}")
async def post_my_verification(
    verification_type: str,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    payload = await bounded_json_payload(
        request, max_bytes=MAX_VERIFICATION_REQUEST_BYTES
    )
    submission = await asyncio.to_thread(
        submit_worker_verification, user, verification_type, payload
    )
    if verification_type == "identity" and submission.get("status") == "pending":
        background_tasks.add_task(order_push.notify_verification_submitted, submission["submission_id"])
    return {"success": True, "submission": submission}


@app.get("/app-api/logist/worker-verifications")
async def get_worker_verification_queue(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    submissions = await asyncio.to_thread(list_worker_verifications, user)
    return {"submissions": submissions}


@app.patch("/app-api/logist/worker-verifications/{submission_id}")
async def patch_worker_verification(
    submission_id: str,
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    payload = await bounded_json_payload(request, max_bytes=4096)
    submission = await asyncio.to_thread(
        review_worker_verification, user, submission_id, payload
    )
    return {"success": True, "submission": submission}


@app.get("/app-api/logist/worker-verifications/{submission_id}/attachment")
async def get_worker_verification_attachment(
    submission_id: str,
    authorization: str | None = Header(default=None),
) -> FileResponse:
    user = await authenticated_user(authorization)
    path, media_type, filename = await asyncio.to_thread(
        worker_verification_attachment, user, submission_id
    )
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/app-api/me/dashboard")
async def my_dashboard(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    return await asyncio.to_thread(account_dashboard, user)


@app.get("/app-api/me/finance")
async def my_finance(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    return await asyncio.to_thread(account_finance, user)


@app.get("/app-api/me/chats")
async def my_chat_threads(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    return {"threads": await asyncio.to_thread(list_account_chat_threads, user)}


@app.get("/app-api/me/chats/{thread_id:path}")
async def my_chat_messages(
    thread_id: str,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    thread, messages = await asyncio.to_thread(
        get_account_chat_messages,
        thread_id,
        user,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"thread": thread, "messages": messages}


@app.post("/app-api/me/chats/{thread_id:path}/messages")
async def post_my_chat_message(
    thread_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    message = await asyncio.to_thread(
        send_account_chat_message,
        thread_id,
        str(payload.get("text") or ""),
        user,
        payload.get("client_message_id"),
    )
    return {"success": True, "message": message}


@app.post("/app-api/me/chats/{thread_id:path}/support")
async def request_my_chat_support(
    thread_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    support_thread_id = await asyncio.to_thread(request_chat_support, thread_id, user)
    return {"success": True, "support_thread_id": support_thread_id}


@app.patch("/app-api/me/chats/{thread_id:path}/attention")
async def patch_my_chat_attention(
    thread_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, bool]:
    user = await authenticated_user(authorization)
    try:
        payload = await request.json()
        if not isinstance(payload, dict) or not isinstance(
            payload.get("requires_attention"), bool
        ):
            raise ValueError("requires_attention must be boolean")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    await asyncio.to_thread(
        set_chat_attention,
        thread_id,
        user,
        requires_attention=payload["requires_attention"],
    )
    return {"success": True}


@app.post("/app-api/me/address-suggestions")
async def address_suggestions(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, list[dict[str, Any]]]:
    await authenticated_user(authorization)
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    query = str(payload.get("query") or "").strip()
    city = str(payload.get("city") or "").strip()
    if len(query) < 3:
        return {"suggestions": []}
    if len(query) > 300 or len(city) > 120:
        raise HTTPException(status_code=400, detail="address query is too long")

    suggestions = await asyncio.to_thread(fetch_address_suggestions, query, city)
    return {"suggestions": suggestions}


@app.get("/app-api/me/orders")
async def get_my_orders(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, list[dict[str, Any]]]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    orders = await asyncio.to_thread(list_orders)
    profile = None
    if user.get("role") in {"logist", "worker"}:
        profile = await asyncio.to_thread(get_account_profile, user)
    visible = orders_for_user(orders, user, profile=profile)
    if user.get("role") in {"logist", "client"}:
        include_staff_details = (
            user.get("role") == "logist"
            and (profile or {}).get("is_gpm_company_logist") is True
        )
        visible = await asyncio.to_thread(
            enrich_order_worker_profiles, visible, include_staff_details=include_staff_details,
        )
    return {"orders": visible}


@app.post("/app-api/me/order-reviews/{order_id:path}")
async def review_my_order_worker(
    order_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    require_role(user, "logist", "client")
    payload = await bounded_json_payload(request, max_bytes=2048)
    if not {"worker_id", "result"} <= set(payload) or set(payload) - {"worker_id", "result", "reason"}:
        raise HTTPException(status_code=422, detail="worker_id and result are required")
    try:
        worker_id = bounded_text(payload["worker_id"], "worker_id", max_length=120, required=True)
        result = bounded_text(payload["result"], "result", max_length=30, required=True)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    reviewed = await asyncio.to_thread(review_order_worker_atomically, order_id, worker_id, result, user, reason=payload.get("reason", ""))
    reviewed["order"] = order_for_user(reviewed["order"], user)
    if user.get("role") == "client":
        reviewed["review"] = {"result": reviewed["review"]["result"]}
    return {"success": True, **reviewed}


@app.get("/app-api/me/order-attendance/{order_id:path}")
async def get_my_order_attendance(
    order_id: str,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    return await asyncio.to_thread(list_order_attendance, order_id, user)


@app.post("/app-api/me/order-attendance/{order_id:path}/challenge")
async def create_my_attendance_challenge(
    order_id: str,
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    if is_production_environment():
        public_api_url = get_setting(
            "GPM_APP_PUBLIC_API_URL", "https://app-api.gpmbot.ru"
        ) or "https://app-api.gpmbot.ru"
    else:
        public_api_url = str(request.base_url).rstrip("/")
    challenge = await asyncio.to_thread(
        create_attendance_challenge,
        order_id,
        user,
        public_api_url=public_api_url,
    )
    return {"success": True, "challenge": challenge}


@app.post("/app-api/me/attendance/preview")
async def preview_my_attendance_scan(
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    payload = await bounded_json_payload(request, max_bytes=2048)
    preview = await asyncio.to_thread(
        preview_attendance_for_client,
        user,
        token=str(payload.get("token") or ""),
        request_code=str(payload.get("request_code") or ""),
    )
    return {"preview": preview}


@app.post("/app-api/me/attendance/confirm")
async def confirm_my_attendance_scan(
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    payload = await bounded_json_payload(request, max_bytes=2048)
    attendance = await asyncio.to_thread(
        confirm_attendance_by_client,
        user,
        token=str(payload.get("token") or ""),
        request_code=str(payload.get("request_code") or ""),
    )
    return {"success": True, "attendance": attendance}


@app.post("/app-api/me/attendance/complete")
async def complete_my_guest_attendance(
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await authenticated_user(authorization)
    payload = await bounded_json_payload(request, max_bytes=1024)
    attendance = await asyncio.to_thread(
        complete_guest_attendance_by_worker,
        user,
        str(payload.get("confirmation_code") or ""),
    )
    return {"success": True, "attendance": attendance}


def clean_decline_reason(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 500
            or any(ord(char) < 32 and char not in "\r\n\t" for char in value)):
        raise HTTPException(422, "Напишите причину отказа, до 500 символов")
    return " ".join(value.split())


@app.post("/app-api/me/order-assignment/{order_id:path}")
async def decide_my_order_assignment(
    order_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    payload = await bounded_json_payload(request, max_bytes=8192)
    revision = payload.get("revision")
    accepted = payload.get("accepted")
    reason = clean_decline_reason(payload.get("reason")) if accepted is False else None
    expected = {"revision", "accepted"} if accepted else {"revision", "accepted", "reason"}
    if set(payload) != expected or not isinstance(revision, str) or not isinstance(accepted, bool):
        raise HTTPException(422, "Укажите версию назначения и решение")
    order = await asyncio.to_thread(
        decide_worker_assignment_atomically, order_id, user, revision, accepted, background_tasks, reason=reason,
    )
    return {"success": True, "order": order}


@app.post("/app-api/me/order-changes/{order_id:path}")
async def decide_my_order_terms(
    order_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    payload = await bounded_json_payload(request, max_bytes=1024)
    revision = payload.get("revision")
    accepted = payload.get("accepted")
    if set(payload) != {"revision", "accepted"} or not isinstance(revision, str) or not isinstance(accepted, bool):
        raise HTTPException(422, "Укажите версию заявки и решение")
    order = await asyncio.to_thread(
        decide_worker_terms_atomically, order_id, user, revision, accepted, background_tasks,
    )
    return {"success": True, "order": order}


@app.post("/app-api/me/orders/{order_id:path}/applications")
async def create_my_order_application(
    order_id: str,
    terms_revision: str | None = None,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    application = await asyncio.to_thread(apply_to_order_atomically, order_id, user, terms_revision)
    return {"success": True, "application": order_application_view(application)}


@app.patch("/app-api/me/orders/{order_id:path}/applications/{application_id}")
async def decide_my_order_application(
    order_id: str,
    application_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        decision = str(payload.get("decision") or "")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    application = await asyncio.to_thread(
        decide_order_application_atomically,
        order_id,
        application_id,
        decision,
        user,
    )
    return {"success": True, "application": order_application_view(application)}


@app.post("/app-api/me/orders")
async def publish_my_order(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    require_role(user, "client", "logist")
    if user.get("role") == "logist":
        profile = await asyncio.to_thread(get_account_profile, user)
        if profile["is_gpm_company_logist"]:
            raise HTTPException(
                status_code=403,
                detail="Логисты Джи Пи Эм создают заявки в CRM",
            )
    return await publish_order_payload(request, actor=user)


@app.post("/app-api/orders")
async def publish_order(
    request: Request,
    x_gpm_app_token: str | None = Header(default=None),
) -> dict[str, Any]:
    check_token(x_gpm_app_token)
    return await publish_order_payload(request, integration=True)


async def publish_order_payload(
    request: Request,
    *,
    actor: dict[str, Any] | None = None,
    integration: bool = False,
) -> dict[str, Any]:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        payload = dict(payload)
        strict_crm_owner = False
        preserve_existing_content = integration and payload.get("preserve_existing_content") is True
        if actor is not None:
            payload["source"] = "manual"
            payload["source_system"] = "gpm-app"
        elif integration:
            payload.setdefault("source", "external")
        order = normalize_external_order(
            payload,
            created_by=str(actor.get("sub") or "") if actor else None,
            created_by_role=str(actor.get("role") or "") if actor else None,
            require_order_number=actor is None,
        )
        if integration:
            if payload.get("logist_crm_id") not in (None, ""):
                if payload.get("source_instance") != CRM_SYNC_INSTANCE:
                    raise ValueError("ID логиста доступен только для тестовой CRM")
                if str(payload.get("logist_phone") or "").strip():
                    raise ValueError("Укажите ID логиста или телефон, а не оба поля")
                recipient = await asyncio.to_thread(resolve_company_logist_recipient, payload["logist_crm_id"])
                order["logist_account_id"] = recipient["account_id"]
                strict_crm_owner = True
            else:
                order["logist_account_id"] = await asyncio.to_thread(
                    resolve_active_logist_account_id,
                    order.get("logist_phone"),
                )
        elif actor is not None and str(actor.get("role") or "") == "logist":
            order["logist_account_id"] = str(actor.get("sub") or "")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    order = await asyncio.to_thread(
        persist_published_order,
        order,
        actor=actor,
        preserve_existing_content=preserve_existing_content,
        strict_crm_owner=strict_crm_owner,
    )

    response_order = order_for_user(order, actor) if actor else shared_order(order)
    return {
        "success": True,
        "order_number": order["external_order_id"],
        "order": response_order,
    }


@app.get("/app-api/orders")
async def get_orders(
    x_gpm_app_token: str | None = Header(default=None),
) -> dict[str, list[dict[str, Any]]]:
    check_token(x_gpm_app_token)
    return {"orders": [shared_order(item) for item in await asyncio.to_thread(list_orders)]}


@app.get("/app-api/integration/order-sync/{order_id:path}")
async def get_crm_sync_order(
    order_id: str,
    response: Response,
    x_gpm_app_token: str | None = Header(default=None),
) -> dict[str, Any]:
    check_token(x_gpm_app_token)
    response.headers["Cache-Control"] = "no-store"
    return await asyncio.to_thread(read_crm_sync_snapshot, order_id)


@app.patch("/app-api/integration/order-sync/{order_id:path}")
async def update_crm_sync_order(
    order_id: str,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    x_gpm_app_token: str | None = Header(default=None),
) -> dict[str, Any]:
    check_token(x_gpm_app_token)
    response.headers["Cache-Control"] = "no-store"
    payload = await bounded_json_payload(request, max_bytes=16384)
    return await asyncio.to_thread(
        sync_crm_order_atomically, order_id, payload, background_tasks=background_tasks,
    )


@app.patch("/app-api/orders/{order_id:path}")
async def update_order(
    order_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    x_gpm_app_token: str | None = Header(default=None),
) -> dict[str, Any]:
    check_token(x_gpm_app_token)
    return await update_order_payload(order_id, request, integration=True, background_tasks=background_tasks)


@app.patch("/app-api/me/orders/{order_id:path}")
async def update_my_order(
    order_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user = await authenticated_user(authorization)
    return await update_order_payload(order_id, request, actor=user, background_tasks=background_tasks)


async def update_order_payload(
    order_id: str,
    request: Request,
    *,
    actor: dict[str, Any] | None = None,
    integration: bool = False,
    background_tasks: BackgroundTasks | None = None,
) -> dict[str, Any]:
    try:
        patch = await request.json()
        if not isinstance(patch, dict):
            raise ValueError("payload must be an object")
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    order = await asyncio.to_thread(
        patch_order_atomically,
        order_id,
        patch,
        actor=actor,
        integration=integration,
        background_tasks=background_tasks,
    )
    return {
        "success": True,
        "order": order_for_user(order, actor) if actor else shared_order(order),
    }


from app.worker_ratings import register_routes as _register_rating_routes
_register_rating_routes(app)

from app.registration_preview import register_routes as _register_preview_routes
_register_preview_routes(app)


def resolve_company_logist_recipient(crm_id: Any) -> dict[str, Any]:
    init_db()
    with db_connection() as connection:
        return crm_logist_ids.resolve(connection, crm_id)


@app.get("/app-api/integration/crm-logists/{crm_id}")
async def get_company_logist_recipient(
    crm_id: str,
    response: Response,
    x_gpm_app_token: str | None = Header(default=None),
) -> dict[str, Any]:
    check_token(x_gpm_app_token)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await asyncio.to_thread(resolve_company_logist_recipient, crm_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


# Owner-approved crew attendance routes; feature activation is explicit.
crew_routes.register(app)
order_push.register(app)
order_lifecycle.register(app)


# Test-only registration exchange with TS; laboratory identities never authenticate.
from app.registration_preview_crm import register_routes as _register_preview_crm_routes
_register_preview_crm_routes(app)


from app.order_resubmission import register_routes as _register_order_resubmission_routes
_register_order_resubmission_routes(app)
