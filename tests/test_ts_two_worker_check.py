"""Exercise the same phases against disposable SQLite and PostgreSQL fixtures."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import os
import time
import unittest
from unittest.mock import patch

from app import app_orders_api as api, crew_leader_sync, crew_storage as storage
from app import crm_approved_workers_pilot as feed
from scripts import ts_two_worker_check as check
from tests import test_crew_attendance as fixture


class TimedCrew(unittest.TestCase):
    postgres = False
    db = fixture.CrewAttendanceTests.db
    tearDown = fixture.CrewAttendanceTests.tearDown

    def setUp(self):
        fixture.CrewAttendanceTests.setUp(self)
        os.environ[feed.LIVE_FLAG] = "true"
        self.start = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=1)
        self.case = check.Case("900/26", self.start, self.logist, (self.leader, self.member), ("101", "102"))
        number = self.case.number
        self.order.update(id=number, external_order_id=number, source="crm", source_system="workstaff",
                          source_instance=api.CRM_SYNC_INSTANCE, created_by_role="logist", created_by="logist",
                          scheduled_at=self.start.isoformat(), description=check.MARKER + number + ".",
                          status="NEW", assigned_worker_ids=[], price_per_hour=650, work_mode="rate",
                          city="Москва", min_time=4, address_number="1", address="Москва, Тестовая улица, 1")
        self.order.pop("crew_leader_account_id")
        self.order.pop("attendance_policy")
        with self.db() as conn:
            api.crm_logist_ids.grant(conn, "logist", assigned_by="synthetic")
            for worker, card in zip(self.case.workers, self.case.cards):
                api._write_profile_in_connection(conn, worker["sub"], {"cities": ["Москва"], "phone": "+700000000" + card[-2:]})
                storage.query(conn, f"""INSERT INTO {storage.LINKS}
                    (source_instance,crm_worker_id,worker_account_id,linked_by,linked_at)
                    VALUES (?,?,?,?,?)""", (api.CRM_SYNC_INSTANCE, card, worker["sub"], "logist", storage.stamp()))
            api.write_order_in_connection(conn, self.order)

    def test_two_workers(self):
        report = StringIO()
        with redirect_stdout(report), check.bounded_database():
            check.run_phase(self.case, "inspect")
            check.run_phase(self.case, "assign")
            # The isolated bridge calls the same handler as the minute sync in TS.
            payload = {"operation": "leader", "source_instance": api.CRM_SYNC_INSTANCE,
                       "sender_crm_id": "1", "leader": None}
            self.assertFalse(crew_leader_sync.sync(self.case.number, payload)["ready"])
            with self.assertRaisesRegex(check.StopCheck, "ts_leader_timeout"):
                check.wait_for_leader(self.case, seconds=0.1)
            payload["leader"] = {"crm_worker_id": self.case.cards[0], "phone": "+70000000001"}
            self.assertTrue(crew_leader_sync.sync(self.case.number, payload)["ready"])
            check.run_phase(self.case, "leader")
            for phase, hours in (("arrival", 0), ("short_exit", 1), ("long_exit", 5)):
                with patch.object(api, "utc_now", return_value=self.start + timedelta(hours=hours)):
                    check.run_phase(self.case, phase)
            check.run_phase(self.case, "accept")
            with check.bounded_database(read_only=True):
                check.run_phase(self.case, "verify")
        self.assertIn("step=arrival.guest_code event=ok", report.getvalue())
        self.assertIn("step=finance.available.long event=ok", report.getvalue())
        self.assertNotIn(self.case.number, report.getvalue())
        self.assertNotIn("Москва", report.getvalue())
        self.assertEqual(api.get_order(self.case.number)["status"], "CONVERTED")

    def test_city_mismatch_stops_before_publication(self):
        with self.db() as conn:
            api._write_profile_in_connection(conn, "member", {"cities": ["Synthetic region"]})
        report = StringIO()
        with redirect_stdout(report), self.assertRaisesRegex(check.StopCheck, "city_mismatch"):
            check.run_phase(self.case, "assign")
        self.assertIn("step=eligibility.long event=failed", report.getvalue())
        self.assertNotIn("Synthetic region", report.getvalue())
        self.assertEqual(api.get_order(self.case.number)["status"], "NEW")
        self.assertEqual(api.get_account_profile(self.member)["cities"], ["Synthetic region"])

    def test_past_and_reserved_orders_do_not_publish(self):
        with patch.object(api, "utc_now", return_value=self.start + timedelta(minutes=5)):
            with self.assertRaisesRegex(check.StopCheck, "start_too_close_or_past"):
                check.assign(self.case)
        with self.assertRaisesRegex(check.StopCheck, "fresh_number_required"):
            check.load_case("007/26", self.start)
        self.assertEqual(api.get_order(self.case.number)["status"], "NEW")

    def test_failure_logs_only_safe_code(self):
        report = StringIO()
        with redirect_stdout(report), self.assertRaises(ValueError):
            with check.step("probe"):
                raise ValueError("private diagnostic")
        self.assertNotIn("private diagnostic", report.getvalue())
        self.assertIn("event=failed", report.getvalue())

    def test_timeout(self):
        report = StringIO()
        with redirect_stdout(report), self.assertRaises(TimeoutError):
            with check.step("probe", seconds=0.05):
                time.sleep(2)
        self.assertIn("reason=step_timeout", report.getvalue())

    def test_bounded_leader_wait(self):
        check.assign(self.case)
        with self.assertRaisesRegex(check.StopCheck, "ts_leader_timeout"):
            check.wait_for_leader(self.case, seconds=0.1)
        self.assertEqual(api.get_order(self.case.number)["status"], "IN_PROCESS")


@unittest.skipUnless(os.environ.get("GPM_TEST_POSTGRES_URL"), "Requires isolated PostgreSQL")
class PostgresTimedCrew(TimedCrew):
    postgres = True

    def temporary_case(self):
        with self.db() as conn:
            api._write_profile_in_connection(conn, "member", {"cities": ["GPM QA 19af8c47"], "phone": "+70000000002"})
            order = api.read_order_in_connection(conn, self.case.number)
            order["status"] = "PROCESSED"
            api.write_order_in_connection(conn, order)
            return order

    def test_temporary_city_and_application_commit_together(self):
        order = self.temporary_case()
        with check.bounded_database():
            check.apply_with_temporary_city(self.case, order)
        self.assertEqual(api.get_account_profile(self.member)["cities"], ["GPM QA 19af8c47"])
        self.assertEqual(len(check.read_order(self.case.number)["applications"]), 1)

    def test_rollback_after_api_requests_commit(self):
        order = self.temporary_case()
        original = api.apply_to_order_atomically

        def fail_after_write(*args, **kwargs):
            original(*args, **kwargs)
            raise TimeoutError()

        with check.bounded_database(), patch.object(api, "apply_to_order_atomically", fail_after_write):
            with self.assertRaises(TimeoutError):
                check.apply_with_temporary_city(self.case, order)
        self.assertEqual(api.get_account_profile(self.member)["cities"], ["GPM QA 19af8c47"])
        self.assertFalse(check.read_order(self.case.number).get("applications"))

    def test_temporary_city_scenario(self):
        self.temporary_case()
        with self.db() as conn:
            api.write_order_in_connection(conn, self.order)
        with check.bounded_database():
            check.assign(self.case, temporary_city=True)
            crew_leader_sync.sync(self.case.number, {"operation": "leader", "source_instance": api.CRM_SYNC_INSTANCE,
                "sender_crm_id": "1", "leader": {"crm_worker_id": self.case.cards[0], "phone": "+70000000001"}})
            check.simulate_approved_test(self.case)
        self.assertEqual(api.get_account_profile(self.member)["cities"], ["GPM QA 19af8c47"])
        self.assertEqual(check.read_order(self.case.number)["status"], "CONVERTED")

    def test_locked_worker_stops_with_a_bounded_wait(self):
        with api.db_connection() as blocker, blocker.cursor() as cursor:
            cursor.execute("SELECT account_id FROM gpm_app_accounts WHERE account_id=%s FOR UPDATE", ("member",))
            with check.bounded_database(), api.db_connection() as conn:
                report = StringIO()
                with redirect_stdout(report), self.assertRaises(api.psycopg2.Error) as failure:
                    with check.step("probe.lock", seconds=6):
                        api._read_profile_in_connection(conn, "member")
                self.assertEqual(failure.exception.pgcode, "55P03")
                self.assertIn("reason=sql_55P03", report.getvalue())
            blocker.rollback()

    def test_transaction_limits(self):
        with check.bounded_database(read_only=True), api.db_connection() as conn, conn.cursor() as cur:
            cur.execute("SHOW transaction_read_only")
            self.assertEqual(cur.fetchone()[0], "on")
            cur.execute("SHOW lock_timeout")
            self.assertEqual(cur.fetchone()[0], "2500ms")
            cur.execute("SHOW statement_timeout")
            self.assertEqual(cur.fetchone()[0], "8s")
        self.assertTrue(self.schema.startswith("crew_test_"))
