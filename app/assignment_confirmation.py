"""Invitation to confirm attendance after an application is accepted."""

from uuid import uuid4

from fastapi import HTTPException


FIELD = "assignment_confirmation"
ACTIVE = {"PROCESSED", "IN_PROCESS"}


def request(application):
    application[FIELD] = {"revision": uuid4().hex, "status": "PENDING"}


def application_for(order, worker_id):
    return next(
        (application for application in order.get("applications") or []
         if isinstance(application, dict) and str(application.get("worker_id") or "") == worker_id),
        None,
    )


def public_status(application):
    if application.get("status") == "APPROVED" or application.get("decision_reason") == "assignment_declined":
        return (application.get(FIELD) or {}).get("status")
    return None


def pending(order, worker_id):
    if order.get("status") not in ACTIVE:
        return None
    application = application_for(order, worker_id)
    if application and application.get("status") == "APPROVED" and public_status(application) == "PENDING":
        return application[FIELD]
    return None


def require_confirmed(order, worker_id):
    if pending(order, worker_id):
        raise HTTPException(409, "Сначала подтвердите выход на заявку")
