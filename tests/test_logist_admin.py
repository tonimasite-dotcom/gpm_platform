import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from unittest.mock import patch

from fastapi import HTTPException

from app import app_orders_api as api, crm_logist_ids as ids, logist_admin
from tests import test_tester_feedback as feedback
from tests.test_app_orders_api import sample_payload


class LogistAdminTests(unittest.TestCase):
    actor = feedback.TesterFeedbackTests.actor
    active_order = feedback.TesterFeedbackTests.active_order

    def setUp(self):
        feedback.TesterFeedbackTests.setUp(self)
        self.staff = self.actor("logist", "company-staff")
        self.external = self.actor("logist", "independent-logist")
        with api.db_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self.admin_id = ids.grant(connection, self.logist["sub"], assigned_by="test")["crm_logist_id"]
            self.staff_id = ids.grant(connection, self.staff["sub"], assigned_by="test")["crm_logist_id"]
        configuration = patch.dict(os.environ, {logist_admin.SETTING: str(self.admin_id)})
        configuration.start()
        self.addCleanup(configuration.stop)

    def test_only_configured_active_company_account_is_admin(self):
        self.assertTrue(api.get_account_profile(self.logist)["is_gpm_admin"])
        self.assertFalse(api.get_account_profile(self.staff)["is_gpm_admin"])
        self.assertFalse(api.get_account_profile(self.external)["is_gpm_admin"])
        with api.db_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            stored = api._read_profile_in_connection(connection, self.staff["sub"])
            api._write_profile_in_connection(connection, self.staff["sub"], {
                **stored, "access_level": "admin", "is_gpm_admin": True,
                "max_orders": 25, "can_publish_orders": False,
            })
        profile = api.get_account_profile(self.staff)
        self.assertFalse(profile["is_gpm_admin"])
        self.assertFalse(logist_admin.PRIVATE_PROFILE_FIELDS & set(profile))
        for actor in (self.staff, self.external, self.client, self.worker):
            with self.assertRaises(HTTPException) as caught:
                logist_admin.list_logists(actor)
            self.assertEqual(caught.exception.status_code, 403)
            with self.assertRaises(HTTPException) as caught:
                logist_admin.update_policy(actor, self.staff_id, {"max_orders": 1})
            self.assertEqual(caught.exception.status_code, 403)
        for key in ("access_level", "max_orders", "can_publish_orders", "can_approve_workers",
                    "notify_new_orders", "is_gpm_admin", logist_admin.POLICY_KEY):
            with self.assertRaises(HTTPException) as caught:
                api.update_account_profile(self.staff, {key: "synthetic"})
            self.assertEqual(caught.exception.status_code, 403)
        self.assertIsNone(self.staff_policy()["max_orders"])
        self.assertTrue(self.staff_policy()["can_publish_orders"])
        with patch.dict(os.environ, {logist_admin.SETTING: "invalid"}):
            self.assertFalse(api.get_account_profile(self.logist)["is_gpm_admin"])

    def staff_policy(self):
        return next(row for row in logist_admin.list_logists(self.logist)
                    if row["crm_logist_id"] == self.staff_id)

    def test_admin_can_change_policy_but_not_admin_assignment_or_self(self):
        api.update_account_profile(self.staff, {"display_name": "Synthetic staff"})
        self.assertIsNone(self.staff_policy()["max_orders"])
        self.assertEqual(len(logist_admin.list_logists(self.logist)), 2)
        for patch_fields in ({"access_level": "admin"}, {"is_gpm_admin": True},
                             {"max_orders": True}, {"max_orders": 0}):
            with self.assertRaises(HTTPException) as caught:
                logist_admin.update_policy(self.logist, self.staff_id, patch_fields)
            self.assertEqual(caught.exception.status_code, 422)
        with self.assertRaises(HTTPException) as caught:
            logist_admin.update_policy(self.logist, self.admin_id, {"max_orders": 1})
        self.assertEqual(caught.exception.status_code, 403)
        policy = logist_admin.update_policy(self.logist, self.staff_id, {
            "max_orders": 5, "can_publish_orders": False, "can_approve_workers": False,
            "notify_new_orders": False,
        })
        self.assertEqual(policy["max_orders"], 5)
        self.assertFalse(policy["can_publish_orders"])
        self.assertEqual(api.get_account_profile(self.staff)["display_name"], "Synthetic staff")
        api.update_account_profile(self.staff, {"cities": ["Москва"]})
        self.assertEqual(self.staff_policy()["max_orders"], 5)
        self.assertFalse(self.staff_policy()["can_approve_workers"])
        self.assertFalse(logist_admin.PRIVATE_PROFILE_FIELDS & set(api.get_account_profile(self.staff)))
        self.assertIsNone(logist_admin.update_policy(self.logist, self.staff_id, {"max_orders": None})["max_orders"])

    def test_admin_views_all_orders_and_other_roles_keep_scope(self):
        orders = [self.active_order(owner=owner) for owner in
                  (self.logist, self.staff, self.external, self.client)]
        for actor, indices in ((self.logist, (0, 1, 2, 3)), (self.staff, (1,)), (self.external, (2,)),
                               (self.client, (3,))):
            self.assertCountEqual(
                [row["id"] for row in api.orders_for_user(orders, actor, profile=api.get_account_profile(actor))],
                [orders[index]["id"] for index in indices],
            )
        for index in (1, 2, 3):
            self.assertEqual(api.patch_order_atomically(orders[index]["id"], {"status": "JUNK"},
                                                       actor=self.logist, integration=False)["status"], "JUNK")

    def incoming(self, number):
        payload = sample_payload()
        payload["order_data"]["order_number"] = number
        order = api.normalize_external_order(payload)
        order.update(logist_account_id=self.staff["sub"], source="external",
                     source_system="workstaff", source_instance=api.CRM_SYNC_INSTANCE)
        return order

    def test_policy_limit_counts_only_new_active_orders_and_allows_existing(self):
        first = self.incoming("LIMIT-1")
        api.persist_published_order(first, actor=None, strict_crm_owner=True)
        second = self.incoming("LIMIT-2")
        api.persist_published_order(second, actor=None, strict_crm_owner=True)
        logist_admin.update_policy(self.logist, self.staff_id, {"max_orders": 1})
        self.assertEqual(api.persist_published_order(first, actor=None, strict_crm_owner=True)["id"], first["id"])
        third = self.incoming("LIMIT-3")
        with self.assertRaises(HTTPException) as caught:
            api.persist_published_order(third, actor=None, strict_crm_owner=True)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIsNone(api.get_order(third["id"]))
        for order in (first, second):
            api.patch_order_atomically(order["id"], {"status": "JUNK"}, actor=self.staff, integration=False)
        review = self.incoming("LIMIT-REVIEW")
        review.update(moderation_parent_id=first["id"], moderation_state="pending")
        api.save_order(review)
        self.assertEqual(api.persist_published_order(third, actor=None, strict_crm_owner=True)["id"], third["id"])
        logist_admin.update_policy(self.logist, self.staff_id, {"max_orders": None})
        api.persist_published_order(self.incoming("LIMIT-4"), actor=None, strict_crm_owner=True)

    def assert_limit_serialized(self):
        logist_admin.update_policy(self.logist, self.staff_id, {"max_orders": 1})
        barrier = Barrier(2)
        def submit(number):
            barrier.wait(timeout=15)
            try:
                api.persist_published_order(self.incoming(number), actor=None, strict_crm_owner=True)
                return 200
            except HTTPException as error:
                return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(submit, ("CONCURRENT-1", "CONCURRENT-2"))), [200, 409])

    def test_only_new_crm_notification_follows_flag_and_other_events_stay_personal(self):
        from app import logist_alerts as alerts
        def events(order):
            with api.db_connection() as connection:
                return [(kind, who) for kind, who, _ in alerts.events(connection, order, api.utc_now())]

        incoming = self.incoming("TS-EVENTS")
        account = self.staff["sub"]
        saved = api.persist_published_order(incoming, actor=None, strict_crm_owner=True)
        again = api.persist_published_order(incoming, actor=None, strict_crm_owner=True)
        self.assertEqual(len(again["_alert_events"]), 1)
        self.assertEqual(events(saved), [("crm_order", account)])
        logist_admin.update_policy(self.logist, self.staff_id, {"notify_new_orders": False})
        self.assertEqual(events(saved), [])
        saved.update(status="PROCESSED", scheduled_at="", applications=[{"id": "a", "status": "PENDING"}])
        alerts.enqueue(saved, "worker_applied", "a")
        self.assertEqual(events(saved), [("worker_applied", account)])
        saved["assigned_worker_ids"] = ["w"]
        saved["applications"][0].update(status="APPROVED", worker_id="w",
            assignment_confirmation={"status": "CONFIRMED", "revision": "confirmed-one"})
        alerts.enqueue(saved, "worker_confirmed", "confirmed-one")
        self.assertEqual(events(saved), [("worker_confirmed", account)])
        self.assertFalse(events({**saved, "moderation_parent_id": "parent"}))
        self.assertFalse(events({**saved, "status": "JUNK"}))
        saved["logist_account_id"] = ""
        self.assertEqual(events(saved), [("owner_missing", self.logist["sub"])])

    def test_alert_windows_and_pending_attendance_do_not_accuse_a_worker(self):
        from datetime import timedelta
        from app import logist_alerts as alerts
        start = api.utc_now()
        order = self.incoming("TS-DEADLINES")
        order.update(status="PROCESSED", scheduled_at=api.serialize_datetime(start),
                     workers_count=2, assigned_worker_ids=["w"], applications=[{
                         "worker_id": "w", "status": "APPROVED",
                         "assignment_confirmation": {"revision": "r", "status": "PENDING"},
                     }])

        def kinds(minutes):
            with api.db_connection() as connection:
                found = list(alerts.events(connection, order, start - timedelta(minutes=minutes)))
            self.assertTrue(all(who == self.logist["sub"] for _, who, _ in found))
            return [kind for kind, _, _ in found]

        self.assertEqual(kinds(121), [])
        self.assertEqual(kinds(120), ["crew_short"])
        self.assertEqual(kinds(31), ["crew_short"])
        self.assertEqual(kinds(30), ["crew_short", "unconfirmed"])
        order["workers_count"] = 1
        self.assertEqual(kinds(30), ["unconfirmed"])
        order["applications"][0]["assignment_confirmation"]["status"] = "CONFIRMED"
        self.assertEqual(kinds(30), [])
        self.assertEqual(kinds(0), ["checkin_missing"])
        with patch.object(alerts, "_arrived", return_value={"w"}):
            self.assertEqual(kinds(0), [])
        self.assertEqual(kinds(-20), [])
        order["status"] = "CONVERTED"
        self.assertEqual(kinds(0), [])

    def test_real_alert_cycle_deduplicates_and_routes_to_current_staff_session(self):
        from app import logist_alerts as alerts, order_push as push
        from tests.test_order_push import subscription
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            push.prepare(directory)
            for actor in (self.staff, self.logist):
                push._subscribe(directory, {**actor, "sid": actor["sub"]},
                                subscription("https://fcm.googleapis.com/fcm/send/" + actor["sub"]), owner=True)
            api.persist_published_order(self.incoming("TS-PUSH"), actor=None, strict_crm_owner=True)
            with (patch.object(push, "_active_assignment_owner_session", return_value=True),
                  patch.object(push, "_send") as send):
                alerts.tick(directory)
                alerts.tick(directory)
                send.assert_called_once()
                self.assertEqual(send.call_args.args[2]["account_id"], self.staff["sub"])

    def test_php_transport_and_gpm_api_agree_on_routing_request_and_receipt(self):
        import json
        import shutil
        import subprocess
        from pathlib import Path
        php = shutil.which("php")
        if not php:
            self.skipTest("PHP CLI required for transport test")
        script = Path(__file__).resolve().parents[1] / "integrations/workstaff-test-crm/tests/routing_transport.php"
        order = api.persist_published_order(self.incoming("TS/234"), actor=None, strict_crm_owner=True)
        oid = order["id"]
        snapshot = api.read_crm_sync_snapshot(oid)
        with subprocess.Popen([php, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8") as process:
            try:
                process.stdin.write(json.dumps(snapshot) + "\n")
                process.stdin.flush()
                envelope = json.loads(process.stdout.readline())
                self.assertEqual(envelope["path"], "/app-api/integration/order-routing/TS%2F234")
                receipt = api.crm_order_routing.receive(oid, envelope["body"])
                self.assertEqual(receipt["incident"], "sync_error")
                process.stdin.write(json.dumps(receipt) + "\n")
                process.stdin.flush()
                self.assertEqual(json.loads(process.stdout.readline()), receipt)
                self.assertEqual(process.wait(timeout=10), 0)
            finally:
                if process.poll() is None:
                    process.kill()

    def test_sync_alerts_and_ownership_changes_require_matching_ts_version(self):
        order = api.persist_published_order(self.incoming("ROUTE-2"), actor=None, strict_crm_owner=True)
        oid = order["id"]
        routing = api.crm_order_routing
        error = dict(source_instance=api.CRM_SYNC_INSTANCE, action="sync_error", event="d"*32,
                     version=routing.snapshot(order)["version"])
        for bad in ({"source_instance": "unrelated"}, {"action": "owner", "new_crm_id": 999999},
                    {"version": "0"*64}, {"action": "unsupported"}, {"action": "owner", "new_crm_id": True}):
            with self.assertRaises(HTTPException):
                routing.receive(oid, {**error, **bad})
        receipt = routing.receive(oid, error)
        self.assertEqual(receipt, routing.receive(oid, error))
        with self.assertRaises(HTTPException):
            routing.receive(oid, {**error, "event": "c"*32, "action": "owner", "new_crm_id": self.admin_id})
        stored = api.get_order(oid)
        self.assertEqual(stored["logist_account_id"], self.staff["sub"])
        with api.db_connection() as connection:
            events = list(api.logist_alerts.events(connection, stored, api.utc_now()))
        self.assertIn(("sync_error", self.logist["sub"], error["event"]), events)
        self.assertNotIn("_sync_incident", api.shared_order(stored))
        cleared = routing.receive(oid, {**error, "action": "sync_ok", "version": receipt["version"], "event": "f"*32})
        self.assertIsNone(cleared["incident"])

    def test_reassignment_revokes_old_access_and_does_not_send_a_second_crm_push(self):
        order = api.persist_published_order(self.incoming("ROUTE-1"), actor=None, strict_crm_owner=True)
        new_owner = self.actor("logist", "new-staff")
        with api.db_connection() as connection:
            number = ids.grant(connection, new_owner["sub"], assigned_by="test")["crm_logist_id"]
        change = dict(source_instance=api.CRM_SYNC_INSTANCE, action="owner", event="c"*32,
                      new_crm_id=number, version=api.crm_order_routing.snapshot(order)["version"])
        api.crm_order_routing.receive(order["id"], change)
        updated = api.get_order(order["id"])
        self.assertFalse(api.logist_owns_order(updated, self.staff, profile=api.get_account_profile(self.staff)))
        self.assertTrue(api.logist_owns_order(updated, new_owner, profile=api.get_account_profile(new_owner)))
        with api.db_connection() as connection:
            events = list(api.logist_alerts.events(connection, updated, api.utc_now()))
        self.assertEqual(events, [("owner_changed", new_owner["sub"], change["event"])])

    def test_limit_serialized_in_sqlite(self):
        self.assert_limit_serialized()

    @unittest.skipUnless(feedback.TEST_POSTGRES_URL, "PostgreSQL only configured in backend CI")
    def test_limit_serialized_in_postgres(self):
        schema = "gpm_admin_" + uuid4().hex
        with api.psycopg2.connect(feedback.TEST_POSTGRES_URL) as connection:
            with connection.cursor() as cursor:
                cursor.execute(f'CREATE SCHEMA "{schema}"')
        connection.close()
        def cleanup_schema():
            with api.psycopg2.connect(feedback.TEST_POSTGRES_URL) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')
            connection.close()
        self.addCleanup(cleanup_schema)
        dsn = api.psycopg2.extensions.make_dsn(feedback.TEST_POSTGRES_URL, options=f"-csearch_path={schema}")
        with patch.dict(os.environ, {"GPM_APP_DATABASE_URL": dsn, "GPM_APP_JWT_SECRET": "x"*32}, clear=True):
            api.init_db()
            self.logist = self.actor("logist", "pg-admin")
            self.staff = self.actor("logist", "pg-staff")
            with api.db_connection() as connection:
                self.admin_id = ids.grant(connection, self.logist["sub"], assigned_by="test")["crm_logist_id"]
                self.staff_id = ids.grant(connection, self.staff["sub"], assigned_by="test")["crm_logist_id"]
                connection.commit()
            with patch.dict(os.environ, {logist_admin.SETTING: str(self.admin_id)}):
                self.assert_limit_serialized()

    def test_admin_flags_restrict_publication_and_approval_without_changing_crm_only_rules(self):
        order = self.incoming("FLAGS-1")
        api.persist_published_order(order, actor=None, strict_crm_owner=True)
        logist_admin.update_policy(self.logist, self.staff_id, {
            "can_publish_orders": False, "can_approve_workers": False,
        })
        with self.assertRaises(HTTPException) as caught:
            api.patch_order_atomically(order["id"], {"status": "PROCESSED"}, actor=self.staff, integration=False)
        self.assertEqual(caught.exception.status_code, 403)
        published = api.patch_order_atomically(order["id"], {"status": "PROCESSED"},
                                               actor=self.logist, integration=False)
        self.assertEqual(published["status"], "PROCESSED")
        published["applications"] = [{"id": "test-application", "worker_id": self.worker["sub"], "status": "PENDING"}]
        api.save_order(published)
        with self.assertRaises(HTTPException) as caught:
            api.decide_order_application_atomically(order["id"], "test-application", "APPROVED", self.staff)
        self.assertEqual(caught.exception.status_code, 403)
        result = api.decide_order_application_atomically(order["id"], "test-application", "APPROVED", self.logist)
        self.assertEqual(result["status"], "APPROVED")
        with self.assertRaises(HTTPException) as caught:
            api.patch_order_atomically(order["id"], {"description": "Changed"}, actor=self.logist, integration=False)
        self.assertEqual(caught.exception.status_code, 403)
