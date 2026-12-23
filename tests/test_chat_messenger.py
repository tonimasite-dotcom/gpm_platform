import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException

from app import app_orders_api as api
from tests.test_app_orders_api import sample_payload


class MessengerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        environment = patch.dict(os.environ, {
            "GPM_APP_SQLITE_DB_FILE": os.path.join(temporary.name, "chat.sqlite3"),
            "GPM_APP_DATABASE_URL": "", "DATABASE_URL": "",
            "GPM_APP_WORKER_USERNAME": "synthetic-worker",
            "GPM_APP_WORKER_PASSWORD": "synthetic-password-123",
            "GPM_APP_LOGIST_USERNAME": "synthetic-logist",
            "GPM_APP_LOGIST_PASSWORD": "synthetic-password-456",
            "GPM_APP_JWT_SECRET": "s" * 32,
        }, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        api.init_db()
        self.worker = api.current_user("Bearer " + api.check_app_credentials(
            "synthetic-worker", "synthetic-password-123"
        )["access_token"])
        self.logist = api.current_user("Bearer " + api.check_app_credentials(
            "synthetic-logist", "synthetic-password-456"
        )["access_token"])
        payload = sample_payload()
        payload["order_data"]["order_number"] = "001/26"
        self.order = api.normalize_external_order(payload)
        self.order.update({
            "status": "IN_PROCESS",
            "logist_account_id": self.logist["sub"],
            "assigned_worker_ids": [self.worker["sub"], "another-worker"],
        })
        api.persist_published_order(self.order, actor=None)
        self.thread_id = api.list_account_chat_threads(self.worker)[0]["id"]

    def send(self, text="Тестовое сообщение", key=None, user=None):
        return api.send_account_chat_message(
            self.thread_id, text, user or self.worker, key or str(uuid4())
        )

    def test_retry_returns_exact_original_and_records_one_message_and_audit(self):
        key = str(uuid4())
        first = self.send(key=key)
        self.send(text="Другое сообщение")
        retry = self.send(key=key)
        self.assertEqual(first, retry)
        _, messages = api.get_account_chat_messages(self.thread_id, self.worker)
        self.assertEqual(sum(message["id"] == key for message in messages), 1)
        with api.db_connection() as connection:
            count = connection.execute(
                f"SELECT COUNT(*) FROM {api.AUDIT_TABLE_NAME} WHERE event_type = ?",
                ("chat_message_sent",),
            ).fetchone()[0]
        self.assertEqual(count, 2)

    def test_same_role_does_not_make_another_workers_message_own(self):
        own = self.send()
        other = self.send(user={"sub": "another-worker", "role": "worker"})
        _, messages = api.get_account_chat_messages(self.thread_id, self.worker)
        by_id = {message["id"]: message for message in messages}
        self.assertTrue(by_id[own["id"]]["is_own"])
        self.assertFalse(by_id[other["id"]]["is_own"])

    def test_concurrent_retries_store_only_one_message(self):
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.send(key=key), range(2)))
        self.assertEqual(results[0], results[1])
        _, messages = api.get_account_chat_messages(self.thread_id, self.worker)
        self.assertEqual(sum(message["id"] == key for message in messages), 1)

    def test_conflicting_retry_and_other_account_are_rejected(self):
        key = str(uuid4())
        self.send(key=key)
        for text, user in [("Изменённый текст", self.worker),
                           ("Тестовое сообщение", self.logist)]:
            with self.assertRaises(HTTPException) as caught:
                self.send(text=text, key=key, user=user)
            self.assertEqual(caught.exception.status_code, 409)

    def test_roster_follows_assignment_and_returns_only_names_and_roles(self):
        invitation = api.create_account_invitation("synthetic-leader", "worker", created_by="ci")
        leader = api.redeem_account_invitation(invitation["token"], "Synthetic password 123!")
        leader_user = {"sub": leader["account_id"], "role": "worker"}
        api.update_account_profile(leader_user, {"display_name": "Старший смены"})
        api.update_account_profile(self.worker, {"display_name": "Исполнитель смены"})
        logist_phone = "+7 900 000-01-23"
        api.update_account_profile(
            self.logist, {"display_name": "Логист смены", "phone": logist_phone}
        )
        self.order["assigned_worker_ids"].append(leader_user["sub"])
        self.order["crew_leader_account_id"] = leader_user["sub"]
        api.save_order(self.order)

        thread, _ = api.get_account_chat_messages(self.thread_id, self.worker)
        self.assertEqual(thread["participants"], [
            {"name": "Логист смены", "role": "logist", "is_leader": False},
            {"name": "Старший смены", "role": "worker", "is_leader": True},
            {"name": "Исполнитель смены", "role": "worker", "is_leader": False},
        ])
        self.assertNotIn("participants", api.list_account_chat_threads(self.worker)[0])

        self.order["assigned_worker_ids"].remove(leader_user["sub"])
        self.order["logist_account_id"] = ""
        self.order["logist_phone"] = logist_phone
        api.save_order(self.order)
        thread, _ = api.get_account_chat_messages(self.thread_id, self.worker)
        self.assertEqual(thread["participants"], [
            {"name": "Логист смены", "role": "logist", "is_leader": False},
            {"name": "Исполнитель смены", "role": "worker", "is_leader": False},
        ])
        with self.assertRaises(HTTPException) as denied:
            api.get_account_chat_messages(self.thread_id, leader_user)
        self.assertEqual(denied.exception.status_code, 404)

    def test_unassigned_account_cannot_read_send_or_retry(self):
        key = str(uuid4())
        self.send(key=key)
        outsider = {"sub": "outsider", "role": "worker"}
        for operation in [
            lambda: api.get_account_chat_messages(self.thread_id, outsider),
            lambda: self.send(key=key, user=outsider),
        ]:
            with self.assertRaises(HTTPException) as caught:
                operation()
            self.assertEqual(caught.exception.status_code, 404)


    def test_qa_chat_three_real_test_accounts_removed_worker_and_privacy(self):
        users=[self.worker]
        for i in [1,2]:
            inv=api.create_account_invitation("synthetic-staff-"+str(i), "worker", created_by="ci")
            a=api.redeem_account_invitation(inv["token"],"Synthetic password 123!")
            users.append({"sub":a["account_id"],"role":"worker"})
        for i,w in enumerate(users):
            api.update_account_profile(w,{"display_name":f"Участник {i}"})
        api.update_account_profile(self.logist,{"display_name":"Логист смены"})
        self.order.update(assigned_worker_ids=[w["sub"] for w in users],workers_count=3,crew_leader_account_id=users[1]["sub"])
        api.save_order(self.order)
        for u in [self.logist,*users]:
            roster=api.get_account_chat_messages(self.thread_id,u)[0]["participants"]
            self.assertEqual(len(roster),4)
            self.assertEqual([p["name"] for p in roster if p["is_leader"]],["Участник 1"])
            self.assertTrue(all(set(p)=={"name","role","is_leader"} for p in roster))
        self.order["assigned_worker_ids"].remove(users[2]["sub"])
        api.save_order(self.order)
        with self.assertRaises(HTTPException):
            api.get_account_chat_messages(self.thread_id, users[2])
        with self.assertRaises(HTTPException):
            self.send(user=users[2])
        roster=api.get_account_chat_messages(self.thread_id,self.worker)[0]["participants"]
        self.assertEqual(len(roster),3)
        self.assertNotIn("Участник 2",[p["name"] for p in roster])

    def test_archive_blocks_new_messages_but_allows_acknowledgment_retry(self):
        key = str(uuid4())
        original = self.send(key=key)
        with api.db_connection() as connection:
            connection.execute(
                f"UPDATE {api.CHAT_THREADS_TABLE_NAME} SET is_archived = 1 WHERE thread_id = ?",
                (self.thread_id,),
            )
        self.assertEqual(original, self.send(key=key))
        with self.assertRaises(HTTPException) as caught:
            self.send()
        self.assertEqual(caught.exception.status_code, 409)

    def test_closed_order_archives_immediately_and_preserves_history(self):
        for status in ("CONVERTED", "JUNK"):
            with self.subTest(status=status):
                self.order["status"] = "IN_PROCESS"
                api.save_order(self.order)
                api.list_account_chat_threads(self.worker)
                key = str(uuid4())
                original = self.send(text="История " + status, key=key)
                self.order["status"] = status
                api.save_order(self.order)

                # Do not refresh the thread list before direct GET/POST.
                thread, messages = api.get_account_chat_messages(self.thread_id, self.worker)
                self.assertTrue(thread["is_archived"])
                self.assertIn(original["id"], [item["id"] for item in messages])
                with self.assertRaises(HTTPException) as caught:
                    self.send(text="Новое сообщение")
                self.assertEqual(caught.exception.status_code, 409)
                self.assertEqual(original, self.send(text="История " + status, key=key))

                # A new authenticated session/connection still sees the archive.
                worker = api.current_user("Bearer " + api.check_app_credentials(
                    "synthetic-worker", "synthetic-password-123")["access_token"])
                threads = api.list_account_chat_threads(worker)
                self.assertTrue(next(t for t in threads if t["id"] == self.thread_id)["is_archived"])
                _, restored = api.get_account_chat_messages(self.thread_id, worker)
                self.assertEqual(sum(m["id"] == key for m in restored), 1)
                outsider = {"sub": "outsider", "role": "worker"}
                with self.assertRaises(HTTPException) as denied:
                    api.get_account_chat_messages(self.thread_id, outsider)
                self.assertEqual(denied.exception.status_code, 404)

    def test_read_cursor_clears_unread_and_new_message_restores_it(self):
        self.send()
        self.assertGreater(api.list_account_chat_threads(self.logist)[0]["unread_count"], 0)
        api.get_account_chat_messages(self.thread_id, self.logist)
        self.assertEqual(api.list_account_chat_threads(self.logist)[0]["unread_count"], 0)
        self.send(text="Следующее сообщение")
        self.assertEqual(api.list_account_chat_threads(self.logist)[0]["unread_count"], 1)

    def test_polling_one_chat_does_not_list_all_other_chats(self):
        with patch.object(api, "list_account_chat_threads", side_effect=AssertionError("full scan")):
            thread, _ = api.get_account_chat_messages(self.thread_id, self.worker)
        self.assertEqual(thread["title"], "Заявка № 001/26")

    def test_invalid_id_and_oversize_message_are_rejected(self):
        for text, key in [("Текст", "invalid"), ("x" * 2001, str(uuid4()))]:
            with self.assertRaises(HTTPException) as caught:
                self.send(text=text, key=key)
            self.assertEqual(caught.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
