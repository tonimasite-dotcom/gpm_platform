"""Track which workers still need to review a published order edit."""

from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from fastapi import HTTPException


STATE = "worker_terms_state"
ACTIVE = {"PROCESSED", "IN_PROCESS"}
FIELDS = (
    "title", "description", "scheduled_at", "city", "address", "metro",
    "workers_count", "work_mode", "hours", "min_time", "shift_description",
    "performer_rate", "national", "worker_category", "additional_info",
)
RATE_FIELDS = ("price_per_hour", "price_state", "price_regular")


def terms(order):
    values = {field: order.get(field) for field in FIELDS}
    values["performer_rate"] = next(
        (int(order[field]) for field in RATE_FIELDS
         if str(order.get(field) or "").isdigit() and int(order[field]) > 0),
        None,
    )
    try:
        date = datetime.fromisoformat(str(values["scheduled_at"]).replace("Z", "+00:00"))
        values["scheduled_at"] = date.isoformat()
    except ValueError:
        pass
    return {field: (None if value == "" else value) for field, value in values.items()}


def altered_terms(order, patch):
    before = terms(order)
    after = terms({**order, **patch})
    return {field: before[field] for field in FIELDS if before[field] != after[field]}


def audience(order):
    ids = {str(worker_id) for worker_id in order.get("assigned_worker_ids") or []}
    ids.update(
        str(application.get("worker_id") or "")
        for application in order.get("applications") or []
        if isinstance(application, dict) and application.get("status") in {"PENDING", "APPROVED"}
    )
    return ids - {""}


def record(order, previous, patch, *, changed_at=None):
    """Keep the original terms for workers who have yet to make a decision."""
    current = terms({**order, **patch})
    state = order.get(STATE) or {}
    batches = []
    workers = audience(order)
    for batch in state.get("batches", []):
        ids = set(batch["workers"])
        workers.difference_update(ids)
        before = {**previous, **batch["before"]}
        before = {field: value for field, value in before.items() if value != current[field]}
        if before:
            batches.append({"workers": sorted(ids), "before": before})
    if workers:
        batches.append({"workers": sorted(workers), "before": previous})
    order[STATE] = {
        "generation": uuid4().hex, "batches": batches,
        "changed_at": changed_at or datetime.now(timezone.utc).isoformat(),
    }


def changed_at(order):
    """Expose the actual last published edit, not a workflow write or draft edit."""
    if order.get("status") == "NEW" or order.get("moderation_parent_id"):
        return None
    return (order.get(STATE) or {}).get("changed_at")


def revision(order, *, current=None):
    state = order.get(STATE)
    if not state:
        return None
    if current is None:
        current = terms(order)
    serialized = json.dumps([state["generation"], current], sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(serialized.encode()).hexdigest()


def notice(order, worker_id):
    if order.get("status") not in ACTIVE:
        return None
    for batch in (order.get(STATE) or {}).get("batches", []):
        if worker_id not in batch["workers"]:
            continue
        current = terms(order)
        diff = [
            {"field": field, "before": batch["before"][field], "after": current[field]}
            for field in FIELDS
            if field in batch["before"] and batch["before"][field] != current[field]
        ]
        if diff:
            return {"revision": revision(order, current=current), "changes": diff}
    return None


def clear(order, worker_id):
    state = order.get(STATE) or {}
    for batch in state.get("batches", []):
        if worker_id in batch["workers"]:
            batch["workers"].remove(worker_id)
    if state:
        state["batches"] = [batch for batch in state["batches"] if batch["workers"]]


def require_review(order, worker_id):
    if notice(order, worker_id):
        raise HTTPException(409, "Сначала примите изменения в заявке")
