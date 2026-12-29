"""Two workers with different hours, using the existing isolated GPM fixture."""
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch

from app import app_orders_api as api, crew_confirmation, crew_flow
from tests import test_crew_attendance as fixture


class ShiftMinimum(unittest.TestCase):
    postgres = False
    db = fixture.CrewAttendanceTests.db
    setUp = fixture.CrewAttendanceTests.setUp
    tearDown = fixture.CrewAttendanceTests.tearDown
    error = fixture.CrewAttendanceTests.error

    def mark(self, action, when, workers):
        number = self.order["id"]
        with patch.object(api, "utc_now", return_value=when):
            session = crew_flow.start(number, self.leader, action, None)
            if self.member in workers:
                proof = crew_flow.presence(number, self.member, None, action)
                crew_flow.scan(session["session_id"], self.leader, proof["confirmation_url"], None)
            qr = crew_flow.freeze(session["session_id"], self.leader, "https://example.test")
            self.assertEqual(qr["participants"], len(workers))
            guest = api.guest_confirm_attendance(token=qr["confirmation_url"].rsplit("/", 1)[1])
            receipt = api.complete_guest_attendance_by_worker(self.leader, guest["completion_code"])
            self.assertEqual(receipt["pending_review"], len(workers))
            pending = crew_flow.state(number, self.logist)["proofs"]
            self.assertEqual({p["worker_account_id"] for p in pending}, {w["sub"] for w in workers})
            for proof in pending:
                crew_confirmation.review(proof["evidence_id"], self.logist, "approve", "Synthetic shift")

    def test_one_hour_and_five_hours(self):
        number = self.order["id"]
        start = datetime(2026, 12, 27, 22, tzinfo=timezone.utc)
        self.order.update(source="crm", source_system="workstaff", source_instance=api.CRM_SYNC_INSTANCE,
                          created_by_role="logist", created_by="logist", scheduled_at=start.isoformat(),
                          status="IN_PROCESS", price_per_hour=650, work_mode="rate", min_time=4)
        with self.db() as conn:
            api.write_order_in_connection(conn, self.order)
        self.mark("check_in", start, [self.leader, self.member])
        self.mark("check_out", start + timedelta(hours=1), [self.leader])
        self.assertEqual(api.get_order(number)["status"], "IN_PROCESS")
        self.assertFalse(api.account_finance(self.member)["transactions"])
        self.assertFalse(api.account_finance(self.leader)["transactions"])
        self.mark("check_out", start + timedelta(hours=5), [self.member])
        done = api.get_order(number)
        self.assertEqual(done["status"], "DONE_PENDING")
        self.assertEqual(done["worker_hours"], {"leader": 1, "member": 5})
        rows = api.list_order_attendance(number, self.logist)["attendance"]
        self.assertEqual({r["worker_account_id"]: r["duration_minutes"] for r in rows},
                         {"leader": 60, "member": 300})
        self.error(409, api.patch_order_atomically, number, {"status": "CONVERTED"},
                   actor=self.logist, integration=False)
        for w in (self.leader, self.member):
            api.review_order_worker_atomically(number, w["sub"], "success", self.logist)
        accepted = api.patch_order_atomically(number, {"status": "CONVERTED"},
                                              actor=self.logist, integration=False)
        self.assertEqual(accepted["status"], "CONVERTED")
        for worker, expected in [(self.leader, 2600), (self.member, 3250)]:
            receipts = api.account_finance(worker)["transactions"]
            self.assertEqual([(r["order_id"], r["amount"], r["status"]) for r in receipts],
                             [(number, expected, "available")])


@unittest.skipUnless(os.environ.get("GPM_TEST_POSTGRES_URL"), "Requires local PostgreSQL")
class PostgresShiftMinimum(ShiftMinimum):
    postgres = True
