"""Isolated API contract tests; the TS fixture never connects to real CRM."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from app import app_orders_api as api, crew_storage as s, crm_approved_workers_pilot as pilot
import test_crew_attendance as fixtures


class ApprovedWorkersPilotTests(unittest.TestCase):
    postgres = False
    db = fixtures.CrewAttendanceTests.db
    error = fixtures.CrewAttendanceTests.error

    def setUp(self):
        fixtures.CrewAttendanceTests.setUp(self)
        self.flag = patch.dict(os.environ, {pilot.FLAG: "true", "GPM_APP_ENV": "test"})
        self.flag.start()
        self.body = {"operation": pilot.OPERATION, "source_instance": api.CRM_SYNC_INSTANCE, "sender_crm_id": "#1"}
        with self.db() as c:
            order = api.read_order_in_connection(c, self.order["id"])
            order.update(source="crm", source_system="workstaff", source_instance=api.CRM_SYNC_INSTANCE,
                         created_by_role="logist", created_by="logist", assigned_worker_ids=[],
                         applications=[{"id": "a1", "worker_id": "leader", "status": "PENDING"},
                                       {"id": "a2", "worker_id": "member", "status": "PENDING"}])
            api.write_order_in_connection(c, order)
            api.crm_logist_ids.grant(c, "logist", assigned_by="synthetic")
            api.crm_logist_ids.grant(c, "stranger", assigned_by="synthetic")
            # This is an already verified explicit link in the synthetic database,
            # not a registration-preview profile ID or automatic phone association.
            s.query(c, f"""INSERT INTO {s.LINKS}
                (source_instance,crm_worker_id,worker_account_id,linked_by) VALUES (?,?,?,?)""",
                (api.CRM_SYNC_INSTANCE, "101", "leader", "logist"))

    def tearDown(self):
        self.flag.stop()
        fixtures.CrewAttendanceTests.tearDown(self)

    def transfer(self):
        return pilot.snapshot(self.order["id"], self.body)

    def approved(self):
        api.decide_order_application_atomically(self.order["id"], "a1", "APPROVED", self.logist)

    def update_order(self, **changes):
        with self.db() as c:
            order = api.read_order_in_connection(c, self.order["id"])
            order.update(changes)
            api.write_order_in_connection(c, order)

    def insert_verification(self, id_, kind, status, submitted, reviewed=None):
        with self.db() as c:
            s.query(c, f"""INSERT INTO {api.WORKER_VERIFICATIONS_TABLE_NAME}
                (submission_id, worker_account_id, verification_type, status, submitted_at, reviewed_at)
                VALUES (?,?,?,?,?,?)""", (id_, "leader", kind, status, submitted, reviewed))

    def test_only_approved_and_assigned_export_before_worker_confirmation(self):
        self.assertEqual(self.transfer()["rows"], [])
        self.approved()
        order = api.get_order(self.order["id"])
        self.assertEqual(order["applications"][0]["assignment_confirmation"]["status"], "PENDING")
        before = self.transfer()
        self.assertTrue(before["eligible"])
        self.assertEqual(before["rows"], [{"crm_worker_id": "101", "verifications": {}}])
        self.assertEqual(before, self.transfer())
        self.assertEqual(api.get_order(self.order["id"]), order)
        # Later confirmation is not needed, and an unlinked accepted worker
        # must not be sent with an invented CRM identity.
        api.decide_order_application_atomically(self.order["id"], "a2", "APPROVED", self.logist)
        self.assertEqual(self.transfer()["deferred_count"], 1)
        self.assertEqual(self.transfer()["rows"], before["rows"])
        self.update_order(assigned_worker_ids=["member"])
        self.assertEqual(self.transfer()["rows"], [])

    def test_legacy_roster_without_approved_application_is_not_imported(self):
        self.update_order(assigned_worker_ids=["leader"])
        self.assertEqual(self.transfer()["rows"], [])

    def test_separate_owner_source_and_feature_guards(self):
        self.approved()
        self.error(403, pilot.snapshot, self.order["id"], {**self.body, "sender_crm_id": "#2"})
        self.error(403, pilot.snapshot, self.order["id"], {**self.body, "source_instance": "https://example.invalid"})
        self.error(422, pilot.snapshot, self.order["id"], {**self.body, "include_documents": True})
        with patch.dict(os.environ, {pilot.FLAG: "false"}):
            self.error(503, self.transfer)
        with patch.dict(os.environ, {"GPM_APP_ENV": "production"}):
            self.error(503, self.transfer)
        self.update_order(moderation_parent_id="synthetic-parent")
        self.error(409, self.transfer)

    def test_closed_hold_and_inactive_workers_are_protected(self):
        self.approved()
        self.update_order(publication_review_hold=True)
        self.assertFalse(self.transfer()["eligible"])
        self.assertEqual(self.transfer()["rows"], [])
        self.update_order(publication_review_hold=False, status="JUNK")
        self.assertFalse(self.transfer()["eligible"])
        self.update_order(status="PROCESSED")
        with self.db() as c:
            s.query(c, f"UPDATE {api.ACCOUNTS_TABLE_NAME} SET is_active=FALSE WHERE account_id=?", ("leader",))
        self.assertEqual(self.transfer()["deferred_count"], 1)
        self.assertEqual(self.transfer()["rows"], [])

    def test_statuses_from_current_submissions_and_cross_language_contract(self):
        self.approved()
        self.insert_verification("identity-old", "identity", "verified", "2026-01-01T10:00:00+00:00", "2026-01-01T11:00:00+00:00")
        self.insert_verification("identity-new", "identity", "pending", "2026-01-02T10:00:00+00:00")
        self.insert_verification("npd-current", "npd", "verified", "2026-01-02T12:00:00+00:00", "2026-01-02T13:00:00+00:00")
        result = self.transfer()
        row = result["rows"][0]
        self.assertEqual(set(row), {"crm_worker_id", "verifications"})
        self.assertEqual(row["verifications"]["identity"]["status"], "pending")
        self.assertEqual(row["verifications"]["identity"]["submission_id"], "identity-new")
        self.assertEqual(row["verifications"]["npd"]["status"], "verified")
        self.assertEqual(set(row["verifications"]["npd"]), {"status", "submission_id", "submitted_at", "reviewed_at"})
        php = shutil.which("php")
        if php:
            runner = Path(__file__).resolve().parents[1] / "integrations/workstaff-test-crm/assignment-sync/test_contract.php"
            run = subprocess.run([php, str(runner), "--from-gpm"], input=json.dumps(result),
                                 capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("Python-to-PHP contract passed", run.stdout)

    def test_explicit_worker_link_enables_deferred_assignment_without_rebinding(self):
        from app import crew_confirmation as confirmation
        api.decide_order_application_atomically(self.order["id"], "a2", "APPROVED", self.logist)
        self.assertEqual(self.transfer()["deferred_count"], 1)
        link = {"source_instance": api.CRM_SYNC_INSTANCE, "sender_crm_id": "#1",
                "worker_account_id": "member", "crm_worker_id": "102"}
        confirmation.link_worker(self.order["id"], link)
        self.assertEqual(self.transfer()["deferred_count"], 0)
        self.assertEqual(self.transfer()["rows"], [{"crm_worker_id": "102", "verifications": {}}])
        confirmation.link_worker(self.order["id"], link)
        self.error(409, confirmation.link_worker, self.order["id"], {**link, "crm_worker_id": "101"})
        self.assertEqual(self.transfer()["rows"], [{"crm_worker_id": "102", "verifications": {}}])

    def test_live_assignment_keeps_order_owner_and_requires_its_enable_flag(self):
        self.approved()
        body = {**self.body, "operation": pilot.LIVE_OPERATION}
        with patch.object(api, "is_production_environment", return_value=True):
            self.error(503, pilot.live_snapshot, self.order["id"], body)
            with patch.dict(os.environ, {pilot.LIVE_FLAG: "true"}):
                live = pilot.live_snapshot(self.order["id"], body)
                self.assertEqual([row["crm_worker_id"] for row in live["rows"]], ["101"])
                self.error(403, pilot.live_snapshot, self.order["id"], {**body, "sender_crm_id": "2"})
                self.error(503, pilot.snapshot, self.order["id"], self.body)

    def test_linked_worker_statuses_are_paginated_and_do_not_expose_phones(self):
        payload = {"source_instance": api.CRM_SYNC_INSTANCE, "cursor": ""}
        self.error(503, pilot.worker_statuses, payload, "synthetic-key")
        with patch.dict(os.environ, {pilot.LIVE_FLAG: "true"}):
            self.error(403, pilot.worker_statuses, {**payload, "source_instance": "https://example.invalid"}, "synthetic-key")
            self.error(422, pilot.worker_statuses, {**payload, "cursor": "bad"}, "synthetic-key")
            with patch.object(pilot, "_worker_phones", return_value={"leader": "+12025550183"}):
                snapshot = pilot.worker_statuses(payload, "synthetic-key")
                self.assertEqual(snapshot["protocol"], pilot.STATUS_PROTOCOL)
                self.assertEqual(snapshot["next_cursor"], "")
                self.assertEqual([row["crm_worker_id"] for row in snapshot["rows"]], ["101"])
                self.assertEqual(set(snapshot["rows"][0]), {"crm_worker_id", "profile_id", "phone_proof", "verifications"})
                self.assertNotIn("+12025550183", json.dumps(snapshot))
            with patch.object(pilot, "_worker_phones", return_value={"leader": "+12025550183", "member": "+12025550183"}):
                self.assertEqual(pilot.worker_statuses(payload, "synthetic-key")["rows"], [])

    def test_refused_or_removed_worker_not_sent(self):
        self.approved()
        order = api.get_order(self.order["id"])
        revision = order["applications"][0]["assignment_confirmation"]["revision"]
        api.decide_worker_assignment_atomically(self.order["id"], self.leader, revision, False)
        self.assertEqual(self.transfer()["rows"], [])


@unittest.skipUnless(os.environ.get("GPM_TEST_POSTGRES_URL"), "isolated PostgreSQL fixture not configured")
class ApprovedWorkersPilotPostgresTests(ApprovedWorkersPilotTests):
    postgres = True
