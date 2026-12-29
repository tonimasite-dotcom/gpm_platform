"""Send document status snapshots for workers with an existing TS assignment link.

The default mode reads the GPM database and prints counts. Sending is opt-in
and uses the dedicated TS verification credential.
"""
import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re
from urllib import error, request

from app import crew_storage
from app.phone_numbers import normalize_russian_phone


TOKEN_SETTING = "GPM_TS_WORKER_VERIFICATION_TOKEN"
RECEIVER_PATH = "/api/integrations/gpm/worker-verification"
PROOF_CONTEXT = "gpm-ts-worker-verification-v1"
STATUSES = {"not_submitted", "pending", "verified", "rejected"}
MAX_INTEGER = 9007199254740991
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class Snapshot:
    worker_id: int
    profile_id: str
    phone: str = field(repr=False)
    revision: int
    identity_status: str
    npd_status: str

    def event(self, token: str) -> dict:
        proof_message = "\n".join(
            (PROOF_CONTEXT, self.profile_id, str(self.worker_id), self.phone)
        )
        return {
            "profile_id": self.profile_id,
            "link": {
                "worker_id": self.worker_id,
                "phone_proof": hmac.new(
                    token.encode("ascii"), proof_message.encode("ascii"), hashlib.sha256
                ).hexdigest(),
            },
            "verification": {
                "revision": self.revision,
                "identity_status": self.identity_status,
                "npd_status": self.npd_status,
            },
        }


def normalize_phone(value):
    try:
        return normalize_russian_phone(value)
    except ValueError:
        if not isinstance(value, str) or len(value) > 64:
            return None
        number = re.sub(r"[()\s-]", "", value)
        return number if re.fullmatch(r"\+[1-9][0-9]{7,14}", number) else None


def read_snapshots(connection, worker_id=None):
    """Read only the linked account, full phone, and verification state fields."""
    api = crew_storage.api()
    phone = "json_extract(p.data, '$.phone')" if api._is_sqlite_connection(connection) else "p.data->>'phone'"
    active_phones = crew_storage.query(
        connection,
        f"""SELECT a.account_id, {phone} AS phone
            FROM {api.ACCOUNTS_TABLE_NAME} a
            JOIN {api.PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
            WHERE a.role = 'worker' AND a.is_active = TRUE""",
    )
    phones = {row["account_id"]: normalize_phone(row["phone"]) for row in active_phones}
    phone_counts = Counter(number for number in phones.values() if number is not None)

    restriction = " AND l.crm_worker_id = ?" if worker_id is not None else ""
    parameters = (api.CRM_SYNC_INSTANCE,) if worker_id is None else (api.CRM_SYNC_INSTANCE, str(worker_id))
    rows = crew_storage.query(
        connection,
        f"""WITH linked AS (
                SELECT l.crm_worker_id, l.worker_account_id, l.linked_at, p.updated_at
                FROM {crew_storage.LINKS} l
                JOIN {api.ACCOUNTS_TABLE_NAME} a ON a.account_id = l.worker_account_id
                JOIN {api.PROFILES_TABLE_NAME} p ON p.account_id = a.account_id
                WHERE l.source_instance = ? AND a.role = 'worker' AND a.is_active = TRUE {restriction}
            ), ranked AS (
                SELECT v.worker_account_id, v.verification_type, v.status, v.submitted_at, v.reviewed_at,
                    ROW_NUMBER() OVER (
                        PARTITION BY v.worker_account_id, v.verification_type
                        ORDER BY v.submitted_at DESC, v.submission_id DESC
                    ) AS position
                FROM {api.WORKER_VERIFICATIONS_TABLE_NAME} v
                JOIN linked l ON l.worker_account_id = v.worker_account_id
                WHERE v.verification_type IN ('identity', 'npd')
            )
            SELECT l.crm_worker_id, l.worker_account_id, l.linked_at, l.updated_at,
                i.status AS identity_status, i.submitted_at AS identity_submitted, i.reviewed_at AS identity_reviewed,
                n.status AS npd_status, n.submitted_at AS npd_submitted, n.reviewed_at AS npd_reviewed
            FROM linked l
            LEFT JOIN ranked i ON i.worker_account_id = l.worker_account_id
                AND i.verification_type = 'identity' AND i.position = 1
            LEFT JOIN ranked n ON n.worker_account_id = l.worker_account_id
                AND n.verification_type = 'npd' AND n.position = 1
            ORDER BY l.crm_worker_id""",
        parameters,
    )
    candidates = []
    skipped = Counter()
    timestamp_names = ("linked_at", "updated_at", "identity_submitted", "identity_reviewed",
                       "npd_submitted", "npd_reviewed")
    for row in rows:
        number = phones.get(row["worker_account_id"])
        if not number or phone_counts[number] != 1:
            skipped["phone_unavailable_or_ambiguous"] += 1
            continue
        if not re.fullmatch(r"[1-9][0-9]{0,15}", row["crm_worker_id"]) or int(row["crm_worker_id"]) > MAX_INTEGER:
            skipped["invalid_worker_id"] += 1
            continue
        identity = row["identity_status"] or "not_submitted"
        npd = row["npd_status"] or "not_submitted"
        dates = [api.parse_db_datetime(row[name]) for name in timestamp_names if row[name] is not None]
        if identity not in STATUSES or npd not in STATUSES or not dates or None in dates:
            skipped["invalid_snapshot"] += 1
            continue
        revision = (max(dates) - EPOCH) // timedelta(microseconds=1)
        if not 0 < revision <= MAX_INTEGER:
            skipped["invalid_snapshot"] += 1
            continue
        profile_id = "gpm_" + hashlib.sha256(row["worker_account_id"].encode("utf-8")).hexdigest()
        candidates.append(Snapshot(int(row["crm_worker_id"]), profile_id, number, revision, identity, npd))
    return candidates, skipped


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DeliveryError(Exception):
    pass


def send_snapshot(snapshot: Snapshot, token: str, open_url) -> str:
    if re.fullmatch(r"[a-f0-9]{64}", token) is None:
        raise DeliveryError("dedicated TS verification credential is required")
    target = crew_storage.api().CRM_SYNC_INSTANCE + RECEIVER_PATH
    event = request.Request(
        target,
        data=json.dumps(snapshot.event(token), separators=(",", ":")).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "Accept": "application/json"},
        method="POST",
    )
    try:
        with open_url(event, timeout=5) as response:
            result = json.loads(response.read(4096))
    except error.HTTPError as failure:
        status = failure.code
        failure.close()
        if status in {404, 409}:
            return "link_not_accepted"
        raise DeliveryError("TS verification receiver rejected the request") from None
    except (OSError, ValueError):
        raise DeliveryError("TS verification receiver unavailable") from None
    if (
        not isinstance(result, dict)
        or result.get("result") not in {"updated", "unchanged", "stale"}
        or type(result.get("worker_id")) is not int
        or result["worker_id"] != snapshot.worker_id
    ):
        raise DeliveryError("TS did not acknowledge the expected worker")
    return result["result"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker-id", type=int, help="Limit the run to one TS worker")
    parser.add_argument("--send", action="store_true", help="Send to the TS receiver")
    args = parser.parse_args()
    if args.worker_id is not None and not 0 < args.worker_id <= MAX_INTEGER:
        parser.error("invalid TS worker ID")

    api = crew_storage.api()
    token = str(api.get_setting(TOKEN_SETTING, "") or "")
    if not api.is_postgres_enabled():
        parser.error("a GPM PostgreSQL connection is required")
    if args.send and (not api.is_production_environment() or re.fullmatch(r"[a-f0-9]{64}", token) is None):
        parser.error("sending requires production GPM and the dedicated TS credential")

    with api.db_connection() as connection:
        connection.set_session(readonly=True, isolation_level="REPEATABLE READ")
        candidates, skipped = read_snapshots(connection, args.worker_id)

    counts = Counter({"eligible": len(candidates), **skipped})
    if args.send:
        opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
        for snapshot in candidates:
            try:
                counts[send_snapshot(snapshot, token, opener.open)] += 1
            except DeliveryError:
                counts["delivery_error"] += 1
        counts["sent"] = counts["updated"] + counts["unchanged"] + counts["stale"]
    print(json.dumps(counts, sort_keys=True))
    return int(bool(counts["delivery_error"] or counts["link_not_accepted"]))


if __name__ == "__main__":
    raise SystemExit(main())
