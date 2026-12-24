"""One synthetic TS order from invitation to acceptance, plus the refusal path.

Use the existing CI-only account, geolocation and database fixtures. No phone,
remote CRM, live data, device subscription or notification service is involved.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import unittest
from datetime import timedelta
from unittest.mock import patch

from fastapi import HTTPException

from app import crew_storage as storage, ts_assignment
from app import app_orders_api as api, crew_confirmation, crew_flow, crew_leader_sync
from app import crm_approved_workers_pilot as feed, ts_assignment_roster as roster
from tests import test_crew_attendance as fixtures
from tests.test_app_orders_api import sample_payload


class WorkerJourney(unittest.TestCase):
    postgres = False
    db = fixtures.CrewAttendanceTests.db
    geo = fixtures.CrewAttendanceTests.geo
    setUp = fixtures.CrewAttendanceTests.setUp
    tearDown = fixtures.CrewAttendanceTests.tearDown

    def register(self, username="journey-worker", phone="+7 (999) 000-00-01"):
        os.environ[feed.LIVE_FLAG] = "true"
        os.environ["GPM_APP_PRIVATE_UPLOAD_DIR"] = self.temp.name + "/uploads"
        with self.db() as conn:
            api.crm_logist_ids.grant(conn, "logist", assigned_by="synthetic")
        invitation = api.create_account_invitation(username, "worker", created_by="synthetic")
        password = secrets.token_urlsafe(27)
        account = api.redeem_account_invitation(
            invitation["token"], password, expected_role="worker"
        )
        login = api.check_app_credentials(username, password)
        self.worker = api.current_user("Bearer " + login["access_token"])
        self.worker_id = self.worker["sub"]
        self.assertEqual(self.worker_id, account["account_id"])
        self.assertEqual(self.worker["role"], "worker")
        api.update_account_profile(self.worker, {
            "display_name": "Синтетический Исполнитель", "phone": phone,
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

    def approve(self, slots=1, *, starts_at=None):
        self.sender = {"source_instance": api.CRM_SYNC_INSTANCE, "sender_crm_id": "#1"}
        body = sample_payload(source="crm")
        if starts_at is not None:
            body["order_data"]["completion_date"]["date"] = api.serialize_datetime(starts_at)
        body.update(city="Санкт-Петербург", source_instance=api.CRM_SYNC_INSTANCE,
                    source_system="workstaff", logist_crm_id="#1")
        body["order_data"]["loaders"]["loader_count"] = slots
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

    def start_pilot(self):
        self.register()
        self.approve()
        self.directory = api.private_upload_dir()
        self.scope = self.directory / ts_assignment.SCOPE_FILE
        self.scope.write_text(json.dumps({
            "order_id": self.oid, "worker_account_id": self.worker_id,
            "peer_hash": hashlib.sha256((self.oid + "/101").encode()).hexdigest(),
        }), encoding="utf-8")
        self.request = {**self.sender, "operation": "inspect"}
        self.key = secrets.token_hex(24)
        self.initial = self.inspect()
        self.assertEqual(self.initial["state"], "approved")
        self.assertEqual(self.initial["crm_worker_id"], "")
        self.assertNotIn("9990000001", json.dumps(self.initial))
        self.assertNotIn(self.worker_id, json.dumps(self.initial))
        self.assertEqual(self.initial["phone_proof"], self.signature())
        self.binding = {**self.request, "operation": "bind", "crm_worker_id": "101",
                        "revision": self.revision, "proof": self.signature("101")}

    def signature(self, *extra):
        data = ["gpm-ts-assignment-v2", self.oid, "1", self.revision, "+79990000001", *extra]
        return hmac.new(self.key.encode(), json.dumps(data, separators=(",", ":")).encode(),
                        hashlib.sha256).hexdigest()

    def inspect(self):
        return ts_assignment.exchange(self.oid, self.request, self.key)

    def bind(self, **overrides):
        return ts_assignment.exchange(self.oid, {**self.binding, **overrides}, self.key)

    def test_ts_cancellation_blocks_recruitment_and_notifies_only_at_commit(self):
        self.start_pilot()
        self.bind()
        current = api.get_order(self.oid)
        data = dict(source_instance=api.CRM_SYNC_INSTANCE, sender_crm_id="#1", event="d"*32, clear=True,
                    action="prepare", version=api.order_lifecycle.snapshot(current)["version"])
        pending = api.order_lifecycle.receive(self.oid, data)
        self.assertEqual(pending["state"], "pending")
        self.assertEqual(self.snapshot()["rows"], [])
        self.assertFalse(api.worker_can_discover_order(api.get_order(self.oid), api.get_account_profile(self.worker)))
        with self.assertRaises(HTTPException):
            api.decide_worker_assignment_atomically(self.oid, self.worker, self.revision, True)
        with self.assertRaises(HTTPException):
            api.apply_to_order_atomically(self.oid, self.worker)
        with self.db() as conn:
            self.assertEqual(list(api.logist_alerts.events(conn, api.get_order(self.oid), api.utc_now())), [])
        confirm = {**data, "version": pending["version"], "action": "confirm"}
        final = api.order_lifecycle.receive(self.oid, confirm)
        self.assertEqual(final["state"], "cancelled")
        self.assertEqual(api.order_lifecycle.receive(self.oid, confirm), final)
        saved = api.get_order(self.oid)
        self.assertEqual(saved["status"], "JUNK")
        self.assertEqual(saved["assigned_worker_ids"], [self.worker_id])
        self.assertNotIn("_crm_lifecycle", api.shared_order(saved))
        with self.db() as conn:
            self.assertEqual(list(api.logist_alerts.events(conn, saved, api.utc_now())),
                             [("order_cancelled", self.worker_id, data["event"])])
        with self.assertRaises(HTTPException):
            api.decide_order_application_atomically(self.oid, saved["applications"][0]["id"], "APPROVED", self.logist)

    def test_manual_decline_is_scoped_private_and_idempotent(self):
        self.start_pilot()
        for bad in (None, {}, "", "  ", "x" * 501, "\x00"):
            with self.assertRaises(HTTPException):
                api.clean_decline_reason(bad)
        reason = "Не успеваю приехать"
        response = api.decide_worker_assignment_atomically(
            self.oid, self.worker, self.revision, False, reason="  " + reason + "  ",
        )
        self.assertNotIn(reason, str(response))
        order = api.get_order(self.oid)
        self.assertNotIn(reason, str(api.shared_order(order)))
        self.assertNotIn(reason, str(api.crm_sync_snapshot(order)))
        self.assertNotIn(reason, str(api.order_for_user(order, {"role": "client"})))
        self.assertNotIn(reason, str(api.order_for_user(order, {"role": "logist"})))
        self.assertNotIn(self.worker_id, order["assigned_worker_ids"])
        api.decide_worker_assignment_atomically(self.oid, self.worker, self.revision, False, reason="Повтор")
        history = api.worker_decline_history(self.worker_id, self.logist)
        self.assertEqual([row["reason"] for row in history], [reason])
        self.assertEqual(api.worker_decline_history(self.worker_id, self.worker), [])

    def test_scoped_binding_replay_and_explicit_decline(self):
        self.start_pilot()
        result = self.bind()
        self.assertEqual(result["crm_worker_id"], "101")
        self.assertEqual(result, self.bind())
        self.assertEqual(self.inspect(), result)
        self.assertEqual(self.snapshot()["deferred_count"], 0)
        self.assertEqual([x["crm_worker_id"] for x in self.snapshot()["rows"]], ["101"])
        with self.db() as conn:
            rows = storage.query(conn, f"SELECT * FROM {storage.LINKS}")
            self.assertEqual(len(rows), 1)
        api.decide_worker_assignment_atomically(self.oid, self.worker, self.revision, accepted=False)
        after = self.inspect()
        self.assertEqual(after["state"], "declined")
        self.assertEqual(after["revision"], self.revision)
        self.assertEqual(after["crm_worker_id"], "101")
        self.assertEqual(self.inspect(), after)
        self.assertEqual(self.snapshot()["rows"], [])
        with self.assertRaises(HTTPException):
            self.bind()

    def test_scope_sender_duplicate_phone_and_stale_challenge(self):
        self.start_pilot()
        for change in ({"sender_crm_id": "#8"}, {"source_instance": "https://other.invalid"},
                       {"proof": "a"*64}, {"revision": "b"*32},
                       {"crm_worker_id": "102", "proof": self.signature("102")}):
            with self.assertRaises(HTTPException):
                self.bind(**change)
        with self.db() as conn:
            storage.query(conn, f"INSERT INTO {api.PROFILES_TABLE_NAME} (account_id,data) VALUES (?,?)",
                          ("late", json.dumps({"phone": "8 (999) 000-00-01"})))
        self.assertEqual(self.inspect()["state"], "hold")
        with self.assertRaises(HTTPException):
            self.bind()
        self.scope.unlink()
        with self.assertRaises(HTTPException) as missing:
            self.inspect()
        self.assertEqual(missing.exception.status_code, 403)
        self.assertEqual(self.snapshot()["deferred_count"], 1)

    def test_preexisting_link_and_unexplained_disappearance_never_trigger_removal(self):
        self.start_pilot()
        for _ in range(2):
            self.bind()
        with self.db() as conn:
            current = api.read_order_in_connection(conn, self.oid)
            current["assigned_worker_ids"] = []
            api.write_order_in_connection(conn, current)
        self.assertEqual(self.inspect()["state"], "hold")
        with self.assertRaises(HTTPException):
            self.bind()

    def test_collision_preserves_other_card(self):
        self.start_pilot()
        with self.db() as conn:
            storage.query(conn, f"""INSERT INTO {storage.LINKS}
                (source_instance,crm_worker_id,worker_account_id,linked_by) VALUES (?,?,?,?)""",
                (api.CRM_SYNC_INSTANCE, "101", "member", "logist"))
        with self.assertRaises(HTTPException) as collision:
            self.bind()
        self.assertEqual(collision.exception.status_code, 409)
        self.assertEqual(self.snapshot()["rows"], [])
        with self.db() as conn:
            self.assertEqual([r["worker_account_id"] for r in storage.query(conn, f"SELECT * FROM {storage.LINKS}")],
                             ["member"])

    def roster(self, rows=None, **changes):
        request = {**self.sender, "operation": "inspect"}
        if rows is not None:
            request.update(operation="confirm", rows=rows)
        return roster.exchange(self.oid, {**request, **changes}, self.key)

    def roster_claim(self, revision, phone, card):
        values = ["gpm-ts-assignment-roster-v1", "bind", self.oid, "1", revision, phone, card]
        signature = hmac.new(self.key.encode(), json.dumps(values, separators=(",", ":")).encode(),
                             hashlib.sha256).hexdigest()
        return dict(state="approved", crm_worker_id=card, revision=revision, proof=signature)

    def roster_pair(self):
        self.key = secrets.token_hex(24)
        self.register()
        self.approve(slots=2)
        first = self.worker
        a = self.roster_claim(self.revision, "+79990000001", "101")
        self.register("second-worker", "8 (999) 000-00-02")
        item = api.apply_to_order_atomically(self.oid, self.worker, api.order_changes.revision(api.get_order(self.oid)))
        self.assertEqual(len(self.roster()["rows"]), 1)
        approved = api.decide_order_application_atomically(self.oid, item["id"], "APPROVED", self.logist)
        b = self.roster_claim(approved["assignment_confirmation"]["revision"], "+79990000002", "404")
        return first, a, b

    def test_roster_two_approvals_decline_one_and_repeat(self):
        first, a, b = self.roster_pair()
        snapshot = self.roster()
        self.assertEqual(len(snapshot["rows"]), 2)
        for private in [self.worker_id, first["sub"], "9990000001", "9990000002", "passport", "full_name"]:
            self.assertNotIn(private, json.dumps(snapshot))
        self.assertEqual([x["crm_worker_id"] for x in snapshot["rows"]], ["", ""])
        with self.assertRaises(HTTPException):
            self.roster([a, dict(b, proof="0"*64)])
        self.assertEqual(self.snapshot()["deferred_count"], 2)  # partial transaction rolled back
        result = self.roster([a, b])
        self.assertEqual(result, self.roster([a, b]))
        self.assertEqual({x["crm_worker_id"] for x in self.snapshot()["rows"]}, {"101", "404"})
        api.decide_worker_assignment_atomically(self.oid, first, a["revision"], accepted=False)
        with self.assertRaises(HTTPException):
            self.roster([a])
        refused = dict(state="declined", revision=a["revision"], crm_worker_id="101")
        self.assertEqual(self.roster([refused])["rows"], [refused])
        self.assertEqual(self.roster([refused])["rows"], [refused])
        with self.assertRaises(HTTPException):
            self.roster([dict(refused, crm_worker_id="404")])
        self.assertEqual([x["crm_worker_id"] for x in self.snapshot()["rows"]], ["404"])
        self.assertEqual(self.roster([b])["rows"], [result["rows"][1]])
        with self.db() as c:
            self.assertEqual(len(storage.query(c, f"SELECT * FROM {storage.LINKS}")), 2)

    def test_roster_duplicate_or_link_conflict_defers_only_affected_member(self):
        _, a, b = self.roster_pair()
        with self.db() as c:
            storage.query(c, f"INSERT INTO {api.PROFILES_TABLE_NAME} (account_id,data) VALUES (?,?)",
                          ("late", json.dumps({"phone": "8 (999) 000-00-01"})))
        self.assertEqual([r["revision"] for r in self.roster()["rows"]], [b["revision"]])
        self.assertEqual(self.roster()["deferred_count"], 1)
        with self.assertRaises(HTTPException):
            self.roster([a])
        with self.db() as c:
            storage.query(c, f"DELETE FROM {api.PROFILES_TABLE_NAME} WHERE account_id=?", ("late",))
            storage.query(c, f"""INSERT INTO {storage.LINKS}
                (source_instance,crm_worker_id,worker_account_id,linked_by) VALUES (?,?,?,?)""",
                (api.CRM_SYNC_INSTANCE, "101", "member", "logist"))
        result = self.roster([a, b])
        self.assertEqual(result["deferred_count"], 1)
        self.assertEqual([r["crm_worker_id"] for r in result["rows"]], ["404"])
        self.assertEqual(self.snapshot()["deferred_count"], 1)

    def test_roster_rejects_wrong_owner_stale_revision_and_unverified_profiles(self):
        self.key = secrets.token_hex(24)
        self.register()
        self.approve()
        a = self.roster_claim(self.revision, "+79990000001", "101")
        for kwargs in ({"sender_crm_id": "#8"}, {"source_instance": "https://other.invalid"},
                       {"rows": [a, a]}, {"rows": [dict(a, revision="a"*32)]},
                       {"rows": [dict(a, crm_worker_id="102")]}, {"rows": []}):
            with self.assertRaises(HTTPException):
                self.roster(**kwargs)
        with self.db() as c:
            api._invalidate_identity_verification_in_connection(c, self.worker_id)
        self.assertEqual(self.roster()["rows"], [])
        self.assertEqual(self.roster()["deferred_count"], 1)
        with self.assertRaises(HTTPException):
            self.roster([a])
        self.assertEqual(self.snapshot()["rows"], [])

    def test_roster_silence_hold_and_started_work_are_not_refusals(self):
        self.key = secrets.token_hex(24)
        self.register()
        self.approve()
        a = self.roster_claim(self.revision, "+79990000001", "101")
        self.roster([a])
        for updates in ({"assigned_worker_ids": []}, {"publication_review_hold": True},
                        {"work_started_at": "2026-12-23T12:00:00Z"}):
            with self.db() as c:
                order = api.read_order_in_connection(c, self.oid)
                api.write_order_in_connection(c, {**order, **updates})
            self.assertEqual(self.roster()["rows"], [])
            with self.assertRaises(HTTPException):
                self.roster([a])
            with self.db() as c:
                api.write_order_in_connection(c, order)

    def test_registration_to_rating_and_acceptance(self):
        self.register()
        start = api.utc_now() + timedelta(days=1)
        self.approve(starts_at=start)
        api.decide_worker_assignment_atomically(self.oid, self.worker, self.revision, accepted=True)
        result = crew_leader_sync.sync(self.oid, {
            **self.sender, "operation": "leader",
            "leader": {"crm_worker_id": "101", "phone": "89990000001"},
        })
        self.assertTrue(result["ready"])
        # Even a successful unique brigadier phone match is not a permanent link.
        self.assertEqual(self.snapshot()["deferred_count"], 1)
        self.link()
        before = api.get_order(self.oid)
        self.assertEqual(api.parse_db_datetime(before["scheduled_at"]), start)
        with self.assertRaises(HTTPException) as early:
            crew_flow.presence(self.oid, self.worker, self.geo(), "check_in")
        self.assertEqual(early.exception.status_code, 409)
        self.assertIn("15 минут", early.exception.detail)
        self.assertEqual(api.get_order(self.oid)["status"], before["status"])
        self.assertIsNone(api.list_order_attendance(self.oid, self.worker)["attendance"][0]["check_in_at"])
        with patch.object(api, "utc_now", return_value=start):
            for action in ("check_in", "check_out"):
                qr = crew_flow.presence(self.oid, self.worker, self.geo(measured_at=api.serialize_datetime(start)), action)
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
