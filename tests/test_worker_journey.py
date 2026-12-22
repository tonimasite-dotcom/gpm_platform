"""One synthetic TS order from invitation to acceptance, plus the refusal path.

Use the existing CI-only account, geolocation and database fixtures. No phone,
remote CRM, live data, device subscription or notification service is involved.
"""
import base64
import os
import secrets
import unittest

from fastapi import HTTPException

from app import app_orders_api as api, crew_confirmation, crew_flow, crew_leader_sync
from app import crm_approved_workers_pilot as feed
from tests import test_crew_attendance as fixtures
from tests.test_app_orders_api import sample_payload


class WorkerJourney(unittest.TestCase):
    postgres = False
    db = fixtures.CrewAttendanceTests.db
    geo = fixtures.CrewAttendanceTests.geo
    setUp = fixtures.CrewAttendanceTests.setUp
    tearDown = fixtures.CrewAttendanceTests.tearDown

    def register(self):
        os.environ[feed.LIVE_FLAG] = "true"
        os.environ["GPM_APP_PRIVATE_UPLOAD_DIR"] = self.temp.name + "/uploads"
        with self.db() as conn:
            api.crm_logist_ids.grant(conn, "logist", assigned_by="synthetic")
        invitation = api.create_account_invitation("journey-worker", "worker", created_by="synthetic")
        password = secrets.token_urlsafe(27)
        account = api.redeem_account_invitation(
            invitation["token"], password, expected_role="worker"
        )
        login = api.check_app_credentials("journey-worker", password)
        self.worker = api.current_user("Bearer " + login["access_token"])
        self.worker_id = self.worker["sub"]
        self.assertEqual(self.worker_id, account["account_id"])
        self.assertEqual(self.worker["role"], "worker")
        api.update_account_profile(self.worker, {
            "display_name": "Синтетический Исполнитель", "phone": "+7 (999) 000-00-01",
            "date_birth": "01.01.1990", "cities": ["Санкт-Петербург"],
            "payout_method": "card", "card_last4": "1234",
        })
        evidence = {
            "identity": {
                "data": {
                    "full_name": "Синтетический Исполнитель", "passport_series": "0000",
                    "passport_number": "000000", "issued_at": "01.01.2020",
                    "department_code": "000-000", "issued_by": "Синтетическое подразделение",
                },
                "attachment": {
                    "filename": "test.jpg", "media_type": "image/jpeg",
                    "base64": base64.b64encode(b"\xff\xd8\xffsynthetic-fixture").decode("ascii"),
                },
            },
            "npd": {"data": {"inn": "000000000000"}},
        }
        for kind, body in evidence.items():
            item = api.submit_worker_verification(self.worker, kind, body)
            self.assertEqual(item["status"], "pending")
            api.review_worker_verification(self.logist, item["submission_id"], {"status": "verified"})
            self.assertEqual(api.get_account_profile(self.worker)[kind + "_status"], "verified")

    def change_status(self, status):
        return api.patch_order_atomically(
            self.oid, {"status": status}, actor=self.logist, integration=False
        )

    def snapshot(self):
        return feed.live_snapshot(self.oid, {**self.sender, "operation": feed.LIVE_OPERATION})

    def approve(self):
        self.sender = {"source_instance": api.CRM_SYNC_INSTANCE, "sender_crm_id": "#1"}
        body = sample_payload(source="crm")
        body.update(city="Санкт-Петербург", source_instance=api.CRM_SYNC_INSTANCE,
                    source_system="workstaff", logist_crm_id="#1")
        body["order_data"]["loaders"]["loader_count"] = 1
        body["order_data"]["info"].update(address_lat=59.93, address_lon=30.31)
        order = api.normalize_external_order(body)
        order["logist_account_id"] = api.resolve_company_logist_recipient("#1")["account_id"]
        saved = api.persist_published_order(order, actor=None, strict_crm_owner=True)
        self.oid = saved["id"]
        self.assertEqual(saved["status"], "NEW")
        self.change_status("PROCESSED")
        current = api.get_order(self.oid)
        item = api.apply_to_order_atomically(
            self.oid, self.worker, terms_revision=api.order_changes.revision(current)
        )
        self.assertEqual(item["status"], "PENDING")
        self.assertEqual(self.snapshot()["rows"], [])
        approved = api.decide_order_application_atomically(
            self.oid, item["id"], "APPROVED", self.logist
        )
        self.revision = approved["assignment_confirmation"]["revision"]
        self.assertEqual(approved["assignment_confirmation"]["status"], "PENDING")
        self.assertEqual(api.get_order(self.oid)["assigned_worker_ids"], [self.worker_id])
        self.assertEqual(self.snapshot()["deferred_count"], 1)
        self.assertEqual(self.snapshot()["rows"], [])

    def link(self):
        link = {**self.sender, "crm_worker_id": "101", "worker_account_id": self.worker_id}
        for _ in range(2):
            self.assertTrue(crew_confirmation.link_worker(self.oid, link)["success"])
        current = self.snapshot()
        self.assertEqual(current["deferred_count"], 0)
        self.assertEqual([row["crm_worker_id"] for row in current["rows"]], ["101"])
        for kind in ("identity", "npd"):
            self.assertEqual(current["rows"][0]["verifications"][kind]["status"], "verified")
        self.assertEqual(self.snapshot(), current)

    def test_registration_to_rating_and_acceptance(self):
        self.register()
        self.approve()
        api.decide_worker_assignment_atomically(self.oid, self.worker, self.revision, accepted=True)
        result = crew_leader_sync.sync(self.oid, {
            **self.sender, "operation": "leader",
            "leader": {"crm_worker_id": "101", "phone": "89990000001"},
        })
        self.assertTrue(result["ready"])
        # Even a successful unique brigadier phone match is not a permanent link.
        self.assertEqual(self.snapshot()["deferred_count"], 1)
        self.link()
        for action in ("check_in", "check_out"):
            qr = crew_flow.presence(self.oid, self.worker, self.geo(), action)
            token = qr["confirmation_url"].rsplit("/", 1)[-1]
            code = api.guest_confirm_attendance(token=token)["completion_code"]
            api.complete_guest_attendance_by_worker(self.worker, code)
            with self.assertRaises(HTTPException) as repeat:
                api.complete_guest_attendance_by_worker(self.worker, code)
            self.assertEqual(repeat.exception.status_code, 409)
        rows = api.list_order_attendance(self.oid, self.worker)["attendance"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["check_in_at"] and rows[0]["check_out_at"])
        self.change_status("DONE_PENDING")
        with self.assertRaises(HTTPException) as missing_rating:
            self.change_status("CONVERTED")
        self.assertEqual(missing_rating.exception.status_code, 409)
        self.assertIn("оценки", missing_rating.exception.detail)
        self.assertEqual(api.get_order(self.oid)["status"], "DONE_PENDING")
        api.review_order_worker_atomically(self.oid, self.worker_id, "excellent", self.logist)
        self.change_status("CONVERTED")
        self.assertEqual(api.get_order(self.oid)["status"], "CONVERTED")

    def test_decline_removes_approved_worker_from_gpm_feed(self):
        self.register()
        self.approve()
        self.link()
        api.decide_worker_assignment_atomically(self.oid, self.worker, self.revision, accepted=False)
        after = api.get_order(self.oid)
        self.assertEqual(after["assigned_worker_ids"], [])
        self.assertEqual(after["status"], "PROCESSED")
        self.assertEqual(self.snapshot()["rows"], [])
        self.assertEqual(self.snapshot()["deferred_count"], 0)
        self.assertTrue(self.snapshot()["eligible"])


@unittest.skipUnless(os.getenv("GPM_TEST_POSTGRES_URL"), "isolated PostgreSQL CI only")
class PostgresWorkerJourney(WorkerJourney):
    postgres = True
