"""Synthetic SQLite/PostgreSQL -> GPM -> PHP contract. No CRM or HTTP server."""
import asyncio
import copy
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import patch

from fastapi import HTTPException, Request, Response

from app import app_orders_api as api, crew_flow, crew_leader_sync, crew_storage as s
from app import shift_reconciliation as shift
from tests import test_worker_journey as journey


PHP = shutil.which("php")
ADAPTER = Path(__file__).parents[1] / "integrations/workstaff-test-crm/shift-reconciliation"


def run_php(script, body, *args, facts=None):
    data = json.dumps(body)
    if facts is not None:
        data += "\n" + json.dumps(facts)
    result = subprocess.run([PHP, str(ADAPTER / script), *args], input=data, timeout=10,
                            capture_output=True, text=True, check=True)
    if result.stderr:
        raise AssertionError(result.stderr[:500])
    return json.loads(result.stdout)


def compare(ts, gpm, facts=None):
    return run_php("test_reconciliation.php", dict(ts=ts, gpm=gpm, facts=facts))


class ShiftReconciliation(unittest.TestCase):
    postgres = False
    db = journey.WorkerJourney.db
    geo = journey.WorkerJourney.geo
    setUp = journey.WorkerJourney.setUp
    tearDown = journey.WorkerJourney.tearDown
    register = journey.WorkerJourney.register
    approve = journey.WorkerJourney.approve
    snapshot = journey.WorkerJourney.snapshot
    link = journey.WorkerJourney.link
    change_status = journey.WorkerJourney.change_status
    batch = journey.fixtures.CrewAttendanceTests.batch

    def report(self):
        return shift.snapshot(self.oid, self.sender)

    def save(self, **patches):
        with self.db() as conn:
            order = api.read_order_in_connection(conn, self.oid)
            api.write_order_in_connection(conn, {**order, **patches})

    def mark(self, when, action):
        with patch.object(api, "utc_now", return_value=when):
            geo = self.geo(measured_at=api.serialize_datetime(when))
            qr = crew_flow.presence(self.oid, self.worker, geo, action)
            token = qr["confirmation_url"].rsplit("/", 1)[-1]
            code = api.guest_confirm_attendance(token=token)["completion_code"]
            api.complete_guest_attendance_by_worker(self.worker, code)

    def test_from_approval_to_accepted_finance_and_replay(self):
        self.register()
        start = api.utc_now().replace(microsecond=0) + timedelta(days=1)
        self.approve(starts_at=start)
        os.environ[shift.ORDER_SETTING] = self.oid
        self.assertEqual(self.report()["unmatched"], 1)
        self.link()
        self.assertIn("assignment_pending", self.report()["rows"][0]["issues"])
        api.decide_worker_assignment_atomically(self.oid, self.worker, self.revision, accepted=True)
        crew_leader_sync.sync(self.oid, {**self.sender, "operation": "leader",
                                       "leader": {"crm_worker_id": "101", "phone": "89990000001"}})
        self.mark(start, "check_in")
        row = self.report()["rows"][0]
        self.assertIsNone(row["amount_rub"])
        self.assertIn("missing_check_out", row["issues"])
        self.mark(start + timedelta(hours=1, seconds=1), "check_out")
        before = self.report()
        self.assertEqual(before["status"], "DONE_PENDING")
        row = before["rows"][0]
        self.assertEqual((row["duration_minutes"], row["rounded_hours"], row["payable_hours"]), (60, 2, 4))
        self.assertEqual(row["amount_rub"], 2400)
        self.assertFalse(row["rated"])
        self.assertEqual(row["amount_rub"], api.account_finance(self.worker)["pending"])
        with self.assertRaises(HTTPException):
            self.change_status("CONVERTED")
        api.review_order_worker_atomically(self.oid, self.worker_id, "excellent", self.logist)
        self.change_status("CONVERTED")
        order = api.get_order(self.oid)
        doc = self.report()
        self.assertEqual(doc["status"], "CONVERTED")
        self.assertTrue(doc["rows"][0]["rated"])
        self.assertEqual(doc["rows"][0]["amount_rub"], api.account_finance(self.worker)["available"])
        self.assertEqual(doc, self.report())
        self.assertEqual(order, api.get_order(self.oid))
        self.assertEqual(len(api.account_finance(self.worker)["transactions"]), 1)
        for private in [self.worker_id, "phone", "address", "location", "passport", "review_reason", "excellent"]:
            self.assertNotIn(private, json.dumps(doc))
        if PHP:
            ts = dict(order_id=self.oid, sender_crm_id="1", status="in_progress",
                      scheduled_at=api.serialize_datetime(start), slots=1, rate=600, planned_hours=4,
                      min_hours=4, rows=[dict(crm_worker_id="101", revision=self.revision)])
            self.assertEqual(compare(ts, before)["result"], "pending")
            self.assertEqual(compare(ts, doc)["issues"], ["closure_mismatch"])
            ts["status"] = "completed"
            self.assertEqual(compare(ts, doc)["compared_total_rub"], 2400)
            self.assertEqual(compare(ts, doc)["ts_extract"], "not_checked")

        self.save(worker_hours={self.worker_id: 1})
        self.assertIn("recorded_hours_mismatch", self.report()["rows"][0]["issues"])
        self.assertIsNone(self.report()["rows"][0]["amount_rub"])
        self.save(worker_hours={self.worker_id: 2}, work_mode="shift")
        self.assertEqual(self.report()["rows"][0]["amount_rub"], 600)
        self.assertIsNone(self.report()["rows"][0]["payable_hours"])
        self.save(price_per_hour=None, price_regular=None, price_state=None, individual_price=9999)
        self.assertIn("unverified_terms", self.report()["issues"])
        self.assertIsNone(self.report()["rows"][0]["amount_rub"])

    def crew(self):
        self.oid = self.order["id"]
        os.environ[shift.ORDER_SETTING] = self.oid
        self.sender = dict(source_instance=api.CRM_SYNC_INSTANCE, sender_crm_id="#1")
        apps = []
        with self.db() as c:
            api.crm_logist_ids.grant(c, "logist", assigned_by="synthetic")
            api.crm_logist_ids.grant(c, "stranger", assigned_by="synthetic")
            for n, worker in enumerate(("leader", "member"), 1):
                s.query(c, f"""INSERT INTO {s.LINKS}
                    (source_instance,crm_worker_id,worker_account_id,linked_by) VALUES (?,?,?,?)""",
                        (api.CRM_SYNC_INSTANCE, str(100 + n), worker, "logist"))
                apps.append(dict(worker_id=worker, status="APPROVED",
                                 assignment_confirmation=dict(revision=str(n) * 32, status="CONFIRMED")))
        self.save(source="crm", source_instance=api.CRM_SYNC_INSTANCE, source_system="workstaff",
                  work_mode="rate", applications=apps)

    def test_crew_review_and_no_substitution_of_planned_hours(self):
        self.crew()
        _, _, token = self.batch(bad=True)
        api.confirm_attendance_by_client(self.client, token=token)
        leader, member = self.report()["rows"]
        self.assertIn("attendance_review", member["issues"])
        self.assertNotIn("attendance_review", leader["issues"])
        with self.assertRaises(HTTPException) as blocked:
            self.save(status="CONVERTED")
        self.assertEqual(blocked.exception.status_code, 409)
        # Compare a legacy shift, from before the crew completion guard.
        self.save(status="CONVERTED", attendance_policy=None)
        for row in self.report()["rows"]:
            self.assertIn("rating_missing", row["issues"])
            self.assertIsNone(row["amount_rub"])
        self.save(assigned_worker_ids=["member"])
        self.assertIn("unassigned_attendance", self.report()["issues"])

    def test_single_scope_token_owner_source_and_pending_terms(self):
        self.crew()
        del os.environ[shift.ORDER_SETTING]
        with self.assertRaises(HTTPException):
            self.report()
        os.environ[shift.ORDER_SETTING] = self.oid
        for changes in (dict(sender_crm_id="#2"), dict(source_instance="https://invalid.example"),
                        dict(sender_crm_id=True), dict(write=True)):
            with self.assertRaises(HTTPException):
                shift.snapshot(self.oid, {**self.sender, **changes})
        with self.assertRaises(HTTPException):
            shift.snapshot("other", self.sender)
        for key, value in (("moderation_parent_id", "copy"), ("publication_review_hold", True),
                           ("source", "manual"), ("status", "NEW"), ("id", "other")):
            old = api.get_order(self.oid).get(key)
            self.save(**{key: value})
            with self.assertRaises(HTTPException):
                self.report()
            self.save(**{key: old})
        self.save(worker_terms_state={"batches": [{"workers": ["member"], "before": {"hours": 1}}]})
        self.assertIn("terms_history_invalid", self.report()["rows"][1]["issues"])
        order = api.get_order(self.oid)
        order.pop(api.order_changes.STATE, None)
        api.order_changes.record(order, {"hours": 1}, {})
        self.save(worker_terms_state=order[api.order_changes.STATE])
        self.assertIn("terms_pending", self.report()["rows"][1]["issues"])
        route = next(r.endpoint for r in api.app.routes if r.name == "ts_shift_reconciliation")
        os.environ["GPM_APP_API_TOKEN"] = secrets.token_hex(32)

        async def receive():
            return {"type": "http.request", "body": json.dumps(self.sender).encode()}

        req = Request({"type": "http", "headers": []}, receive)
        resp = Response()
        with self.assertRaises(HTTPException) as bad:
            asyncio.run(route(self.oid, req, resp, None))
        self.assertEqual(bad.exception.status_code, 401)
        self.assertEqual(asyncio.run(route(self.oid, req, resp, os.environ["GPM_APP_API_TOKEN"])), self.report())
        self.assertEqual(resp.headers["cache-control"], "no-store")
        self.save(external_order_id="other")
        with self.assertRaises(HTTPException) as ambiguous:
            self.report()
        self.assertEqual(ambiguous.exception.status_code, 409)


@unittest.skipUnless(os.getenv("GPM_TEST_POSTGRES_URL"), "isolated PostgreSQL CI only")
class PostgresShiftReconciliation(ShiftReconciliation):
    postgres = True


@unittest.skipUnless(PHP, "the PHP CLI is required for the TS comparison")
class ShiftContract(unittest.TestCase):
    def setUp(self):
        self.ts = dict(order_id="SYNTHETIC/SHIFT", sender_crm_id="1", status="completed", slots=2,
                       scheduled_at="2026-12-24T11:00:00+03:00", rate=600, min_hours=4, planned_hours=8,
                       rows=[dict(crm_worker_id=str(100 + n), revision=str(n) * 32) for n in (1, 2)])
        common = dict(order_id=self.ts["order_id"], source_instance=api.CRM_SYNC_INSTANCE,
                      sender_crm_id="1", mode="rate")
        self.gpm = dict(**common, protocol=shift.PROTOCOL, slots=2, rate=600, min_hours=4, planned_hours=8,
                        scheduled_at="2026-12-24T08:00:00Z", status="CONVERTED", unmatched=0, issues=[], rows=[])
        self.facts = dict(**common, accepted=True, rows=[])
        for n, (end, minutes, rounded, payable) in enumerate([("09:00:01", 60, 2, 4), ("13:00:00", 300, 5, 5)]):
            fact = dict(**self.ts["rows"][n], check_in="2026-12-24T08:00:00Z",
                        check_out="2026-12-24T" + end + "Z", payable_hours=payable, amount_rub=600 * payable)
            self.facts["rows"].append(fact)
            self.gpm["rows"].append(dict(**fact, duration_minutes=minutes, rounded_hours=rounded, rated=True, issues=[]))

    def test_two_workers_and_flat_shift(self):
        self.facts["rows"].reverse()
        result = compare(self.ts, self.gpm, self.facts)
        self.assertEqual(result["ts_extract"], "matched")
        self.assertEqual(result["compared_total_rub"], 5400)
        self.assertEqual(result, compare(self.ts, self.gpm, self.facts))
        for doc in (self.gpm, self.facts):
            doc["mode"] = "shift"
            for row in doc["rows"]:
                row.update(payable_hours=None, amount_rub=600)
        self.assertEqual(compare(self.ts, self.gpm, self.facts)["compared_total_rub"], 1200)

    def test_discrepancies_suppress_entire_total(self):
        cases = [
            ("ts", "rate", 650), ("ts", "min_hours", 2), ("ts", "planned_hours", 7),
            ("ts", "scheduled_at", "2026-12-24T09:00:00Z"), ("ts", "rows", self.ts["rows"][:1]),
            ("ts", "revision", None), ("ts", "revision", "a" * 32), ("facts", "accepted", False),
            ("facts", "amount_rub", 2300), ("facts", "payable_hours", 2), ("facts", "mode", "shift"),
            ("facts", "check_out", "2026-12-24T09:00:00Z"), ("facts", "revision", "b" * 32),
            ("gpm", "rounded_hours", 1), ("gpm", "unmatched", 1), ("gpm", "rated", False),
            ("gpm", "duration_minutes", 59), ("gpm", "check_out", "2026-12-24T08:00:00Z"),
            ("gpm", "check_in", None), ("gpm", "issues", ["unassigned_attendance"]),
        ]
        for source, field, value in cases:
            with self.subTest(source=source, field=field):
                docs = copy.deepcopy(dict(ts=self.ts, gpm=self.gpm, facts=self.facts))
                target = docs[source]
                if field not in target:
                    target = target["rows"][0]
                target[field] = value
                result = compare(**docs)
                self.assertEqual(result["result"], "review")
                self.assertIsNone(result["compared_total_rub"])

    def test_manual_command_and_ts_transport(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "app/gpm-app-sync/7.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(order_id=7, order_number=self.ts["order_id"])))
            for case, code, calls in (("ready", 0, 1), ("disabled", 1, 0), ("scope", 1, 0),
                                      ("offline", 1, 1), ("changed", 1, 1), ("mismatch", 2, 1)):
                with self.subTest(case=case):
                    facts = copy.deepcopy(self.facts)
                    if case == "mismatch":
                        facts["rows"][0]["amount_rub"] += 1
                    result = run_php("test_command.php", dict(case=case, gpm=self.gpm), temp, facts=facts)
                    self.assertEqual((result["code"], result["calls"]), (code, calls))
                    if case == "ready":
                        self.assertEqual(result["result"]["compared_total_rub"], 5400)
                    elif code == 1:
                        self.assertEqual(result["result"], "blocked")

    def test_validation_fails_closed(self):
        for source, key, value in [
            ("facts", "order_id", "OTHER"), ("gpm", "sender_crm_id", "2"),
            ("gpm", "source_instance", "https://invalid.example"), ("gpm", "protocol", "obsolete"),
            ("gpm", "rows", self.gpm["rows"] * 2), ("ts", "rows", self.ts["rows"] * 2),
            ("facts", "rows", self.facts["rows"] * 2), ("facts", "phone", "unexpected"),
            ("gpm", "rate", "600"), ("gpm", "mode", []),
            ("facts", "rows", [dict(self.facts["rows"][0], amount_rub="2400")]),
        ]:
            docs = copy.deepcopy(dict(ts=self.ts, gpm=self.gpm, facts=self.facts))
            docs[source][key] = value
            self.assertEqual(compare(**docs), {"invalid": True})
