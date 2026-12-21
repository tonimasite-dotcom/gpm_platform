"""Single configured GPM company administrator and private per-logist policy.

The administrator is a trusted, active company routing ID from server runtime
configuration, never a self-editable name, phone, profile flag, or JWT claim.
Existing user-entered profile settings are not administrative policy.
"""
import os

from fastapi import HTTPException

from app import crew_storage, crm_logist_ids as ids

SETTING = "GPM_APP_ADMIN_LOGIST_CRM_ID"
POLICY_KEY = "_gpm_logist_policy"
MANAGED_FIELDS = {
    "max_orders",
    "can_publish_orders",
    "can_approve_workers",
    "notify_new_orders",
}
PRIVATE_PROFILE_FIELDS = MANAGED_FIELDS | {"access_level", POLICY_KEY}
ACTIVE_ORDERS = {"NEW", "PROCESSED", "IN_PROCESS", "DONE_PENDING"}
DEFAULT_POLICY = {
    "max_orders": None,
    "can_publish_orders": True,
    "can_approve_workers": True,
    "notify_new_orders": True,
}


def api():
    return crew_storage.api()


def configured_id():
    value = os.environ.get(SETTING, "")
    if not value:
        return None
    try:
        return ids.parse_id(value)
    except ValueError:
        # Invalid configuration must never grant administrative access.
        return None


def is_admin(crm_id):
    expected = configured_id()
    return expected is not None and crm_id == expected


def require_admin(connection, user):
    if user.get("role") != "logist":
        raise HTTPException(403, "Доступно только администратору GPM")
    if not is_admin(ids.for_account(connection, str(user.get("sub") or ""))):
        raise HTTPException(403, "Доступно только администратору GPM")


def verify_configured_admin():
    """Deployment preflight, read-only; never print identities."""
    code = configured_id()
    if code is None:
        raise RuntimeError("The company administrator CRM ID is missing or invalid")
    with api().db_connection() as connection:
        try:
            ids.resolve(connection, code)
        except ValueError:
            raise RuntimeError("The configured GPM administrator is not an active company logist") from None
    print("Configured company administrator verified")


def policy_from_profile(profile):
    raw = profile.get(POLICY_KEY)
    if not isinstance(raw, dict):
        return dict(DEFAULT_POLICY)
    limit = raw.get("max_orders")
    if type(limit) is not int or not 1 <= limit <= 1000000:
        limit = None
    return {
        "max_orders": limit,
        **{key: raw.get(key) if type(raw.get(key)) is bool else DEFAULT_POLICY[key]
           for key in MANAGED_FIELDS - {"max_orders"}},
    }


def _read_policy(connection, account_id):
    service = api()
    row = crew_storage.one(
        connection,
        f"SELECT data FROM {service.PROFILES_TABLE_NAME} WHERE account_id=?",
        (account_id,),
    )
    return policy_from_profile(service._profile_from_row((row["data"],) if row else None))


def _normalize_patch(patch):
    if not isinstance(patch, dict) or not patch or set(patch) - MANAGED_FIELDS:
        raise HTTPException(422, "Недопустимые настройки логиста")
    cleaned = {}
    for key, value in patch.items():
        if key == "max_orders":
            if value is not None and (type(value) is not int or not 1 <= value <= 1000000):
                raise HTTPException(422, "Лимит должен быть целым положительным числом или без ограничений")
        elif type(value) is not bool:
            raise HTTPException(422, "Настройка должна быть логическим значением")
        cleaned[key] = value
    return cleaned


def list_logists(user):
    service = api()
    with service.db_connection() as connection:
        require_admin(connection, user)
        rows = crew_storage.query(connection, f"""
            SELECT c.crm_id, a.username, p.data
            FROM {ids.MEMBERS} c
            JOIN {service.ACCOUNTS_TABLE_NAME} a ON a.account_id=c.account_id
            LEFT JOIN {service.PROFILES_TABLE_NAME} p ON p.account_id=c.account_id
            WHERE c.enabled=TRUE AND a.is_active=TRUE AND a.role='logist'
            ORDER BY c.crm_id
        """)
        result = []
        for row in rows:
            profile = service._profile_from_row((row["data"],))
            crm_id = int(row["crm_id"])
            result.append({
                "crm_logist_id": crm_id,
                "display_name": str(profile.get("display_name") or row["username"]),
                "is_gpm_admin": is_admin(crm_id),
                **policy_from_profile(profile),
            })
        return result


def update_policy(user, crm_id, patch):
    service = api()
    with service.db_connection() as connection:
        if service._is_sqlite_connection(connection):
            connection.execute("BEGIN IMMEDIATE")
        require_admin(connection, user)
        cleaned = _normalize_patch(patch)
        try:
            target = ids.resolve(connection, crm_id)
        except ValueError:
            raise HTTPException(404, "Активный логист GPM не найден") from None
        if is_admin(target["crm_logist_id"]):
            raise HTTPException(403, "Права администратора нельзя менять через приложение")
        account_id = target["account_id"]
        # The existing profile row helper serializes updates with self-profile
        # writes without altering identity, contacts, CRM IDs or credentials.
        stored = service._read_profile_in_connection(connection, account_id)
        new_policy = {**policy_from_profile(stored), **cleaned}
        service._write_profile_in_connection(connection, account_id, {**stored, POLICY_KEY: new_policy})
        service.record_audit_event_in_connection(
            connection, event_type="logist_policy_updated", outcome="success",
            actor_account_id=str(user["sub"]), actor_username=str(user.get("username") or ""),
            target_type="account", target_id=account_id, details={"fields": sorted(cleaned)},
        )
        connection.commit()
        return new_policy


def is_admin_actor(user, profile):
    """Verify the trusted profile's administrator claim against active membership."""
    if user.get("role") != "logist" or (profile or {}).get("is_gpm_admin") is not True:
        return False
    with api().db_connection() as connection:
        return is_admin(ids.for_account(connection, str(user.get("sub") or "")))


def require_action(connection, user, field):
    if user.get("role") != "logist":
        return
    account_id = str(user.get("sub") or "")
    crm_id = ids.for_account(connection, account_id)
    if crm_id is None or is_admin(crm_id):
        return
    if not _read_policy(connection, account_id)[field]:
        raise HTTPException(403, "Действие ограничено администратором GPM")

def lock_new_order_policy(connection, order):
    """Serialize new company publications with administrative policy writes."""
    owner = str(order.get("logist_account_id") or "")
    if not owner and order.get("created_by_role") == "logist":
        owner = str(order.get("created_by") or "")
    if not owner:
        return None, None
    crm_id = ids.for_account(connection, owner)
    if crm_id is None or is_admin(crm_id):
        return None, None
    # Locks the account row in PostgreSQL; SQLite holds BEGIN IMMEDIATE.
    # This serializes all simultaneous new publications for this owner.
    profile = api()._read_profile_in_connection(connection, owner)
    return owner, policy_from_profile(profile)["max_orders"]


def require_capacity(connection, owner, limit, order):
    if owner is None or limit is None or order.get("status") not in ACTIVE_ORDERS:
        return
    service = api()
    def value(key):
        return f"json_extract(data, '$.{key}')" if service._is_sqlite_connection(connection) else f"data->>'{key}'"
    routed = value("logist_account_id")
    creator = value("created_by")
    creator_role = value("created_by_role")
    parent = value("moderation_parent_id")
    status = value("status")
    row = crew_storage.one(connection, f"""
        SELECT COUNT(*) AS count FROM {service.TABLE_NAME}
        WHERE COALESCE({parent}, '')=''
          AND {status} IN ('NEW','PROCESSED','IN_PROCESS','DONE_PENDING')
          AND ({routed}=? OR (COALESCE({routed}, '')='' AND {creator_role}='logist' AND {creator}=?))
    """, (owner, owner))
    if int(row["count"]) >= limit:
        raise HTTPException(409, "Достигнут лимит активных заявок логиста")
