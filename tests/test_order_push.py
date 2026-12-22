import asyncio
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import BackgroundTasks, HTTPException, Response
from py_vapid import Vapid
import requests

from app import app_orders_api as api, order_changes, order_push


def subscription(endpoint):
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    )
    return {
        "endpoint": endpoint,
        "keys": {
            "p256dh": base64.urlsafe_b64encode(public).decode().rstrip("="),
            "auth": base64.urlsafe_b64encode(b"synthetic_secret").decode().rstrip("="),
        },
    }


class OrderPushTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        order_push.prepare(self.directory)

    def test_prepare_preserves_push_identity_and_subscriptions(self):
        account = {"sub": "assigned", "sid": "worker-session"}
        device = subscription("https://fcm.googleapis.com/fcm/send/synthetic-worker")
        order_push._subscribe(self.directory, account, device)
        key = order_push._public_key(self.directory)
        order_push.prepare(self.directory)
        self.assertEqual(len(key), 87)
        self.assertEqual(order_push._public_key(self.directory), key)
        self.assertTrue(order_push._subscribed(self.directory, account))

    def test_subscription_belongs_to_one_session_and_allows_only_push_services(self):
        worker = {"sub": "first-worker", "sid": "first-session"}
        next_worker = {"sub": "next-worker", "sid": "next-session"}
        device = subscription("https://web.push.apple.com/synthetic-device")
        order_push._subscribe(self.directory, worker, device)
        order_push._subscribe(self.directory, next_worker, device)
        order_push._unsubscribe(self.directory, worker)
        self.assertFalse(order_push._subscribed(self.directory, worker))
        self.assertTrue(order_push._subscribed(self.directory, next_worker))
        order_push._unsubscribe(self.directory, next_worker)
        self.assertFalse(order_push._subscribed(self.directory, next_worker))
        with self.assertRaises(HTTPException) as error:
            order_push._subscribe(self.directory, worker, subscription("https://example.test/not-a-provider"))
        self.assertEqual(error.exception.status_code, 422)

    def test_only_active_recipients_receive_current_order_change(self):
        order_id = "DEMO/108"
        for worker in ["assigned", "applicant", "signed-out", "unrelated"]:
            device = subscription(f"https://fcm.googleapis.com/fcm/send/{worker}")
            order_push._subscribe(self.directory, {"sub": worker, "sid": worker}, device)

        order = {
            "id": order_id,
            "external_order_id": order_id,
            "status": "IN_PROCESS",
            "description": "Old",
            "assigned_worker_ids": ["assigned", "signed-out"],
            "applications": [{"worker_id": "applicant", "status": "PENDING"}],
        }
        patch_terms = {"description": "Current"}
        order_changes.record(order, order_changes.altered_terms(order, patch_terms), patch_terms)
        order.update(patch_terms)
        revision = order_changes.revision(order)
        with (
            patch.object(order_push, "_directory", return_value=self.directory),
            patch.object(api, "get_order", return_value=order),
            patch.object(order_push, "_active_session", side_effect=lambda row: row["session_id"] != "signed-out"),
            patch.object(order_push, "_send") as send,
        ):
            order_push.notify_order_edit(order_id, "stale")
            send.assert_not_called()
            order_push.notify_order_edit(order_id, revision)
            self.assertCountEqual(
                [call.args[2]["worker_id"] for call in send.call_args_list],
                ["assigned", "applicant"],
            )
            for call in send.call_args_list:
                self.assertEqual(json.loads(call.args[3]), {
                    "kind": "order_change", "order_id": order_id, "order_number": order_id,
                })
        self.assertFalse(order_push._subscribed(self.directory, {"sid": "signed-out", "sub": "signed-out"}))

    def test_outbound_web_push_is_signed_and_encrypted(self):
        destination = subscription("https://updates.push.services.mozilla.com/wpush/v2/synthetic")
        row = {"endpoint": destination["endpoint"], **destination["keys"]}
        key = Vapid.from_file(str(self.directory / order_push.KEY_NAME))
        response = requests.Response()
        response.status_code = 201
        message = '{"kind":"order_change","order_id":"DEMO/108"}'
        with requests.Session() as session, patch.object(session, "post", return_value=response) as post:
            order_push._send(session, key, row, message, "synthetic-topic")
        post.assert_called_once()
        args = post.call_args.kwargs
        headers = {name.lower(): value for name, value in args["headers"].items()}
        self.assertIn("vapid", headers["authorization"].lower())
        self.assertEqual(headers["content-encoding"], "aes128gcm")
        self.assertEqual(headers["topic"], "synthetic-topic")
        self.assertNotIn(b"DEMO/108", args["data"])

    def test_verification_notification_filters_devices_and_uses_generic_payload(self):
        for name in ("active", "signed-out", "outsider"):
            order_push._subscribe(
                self.directory, {"sub": name, "sid": name},
                subscription(f"https://fcm.googleapis.com/fcm/send/{name}"),
                verification=True,
            )
        worker = {"sub": "worker", "sid": "worker-session"}
        order_push._subscribe(self.directory, worker,
                              subscription("https://fcm.googleapis.com/fcm/send/worker"))
        with (
            patch.object(order_push, "_directory", return_value=self.directory),
            patch.object(order_push, "_pending_identity", side_effect=[False, True]),
            patch.object(order_push, "_active_verification_logist_session",
                         side_effect=lambda row: row["session_id"] == "active"),
            patch.object(order_push, "_send") as send,
        ):
            order_push.notify_verification_submitted("synthetic-stale")
            send.assert_not_called()
            order_push.notify_verification_submitted("synthetic-pending")
            send.assert_called_once()
            self.assertEqual(send.call_args.args[2]["logist_id"], "active")
            self.assertEqual(json.loads(send.call_args.args[3]), {"kind": "verification_queue"})
        for name in ("signed-out", "outsider"):
            self.assertFalse(order_push._subscribed(
                self.directory, {"sub": name, "sid": name}, verification=True))
        self.assertTrue(order_push._subscribed(self.directory, worker))

    def test_same_device_switching_roles_replaces_old_subscription(self):
        device = subscription("https://web.push.apple.com/synthetic-device")
        worker = {"sub": "worker", "sid": "worker-session"}
        reviewer = {"sub": "reviewer", "sid": "reviewer-session"}
        order_push._subscribe(self.directory, worker, device)
        order_push._subscribe(self.directory, reviewer, device, verification=True)
        self.assertFalse(order_push._subscribed(self.directory, worker))
        self.assertTrue(order_push._subscribed(self.directory, reviewer, verification=True))
        order_push._subscribe(self.directory, worker, device)
        self.assertFalse(order_push._subscribed(self.directory, reviewer, verification=True))

    def test_only_successful_pending_identity_upload_enqueues_notification(self):
        user = {"sub": "synthetic-worker", "role": "worker"}
        submission = {"submission_id": "synthetic-review", "status": "pending"}
        for kind in ("identity", "npd"):
            with (
                patch.object(api, "authenticated_user", AsyncMock(return_value=user)),
                patch.object(api, "bounded_json_payload", AsyncMock(return_value={})),
                patch.object(api, "submit_worker_verification", return_value=submission),
            ):
                tasks = BackgroundTasks()
                result = asyncio.run(api.post_my_verification(
                    kind, None, Response(), tasks, authorization="synthetic"))
                self.assertEqual(result["submission"], submission)
                self.assertEqual(len(tasks.tasks), int(kind == "identity"))
                if kind == "identity":
                    self.assertIs(tasks.tasks[0].func, order_push.notify_verification_submitted)
                    self.assertEqual(tasks.tasks[0].args, ("synthetic-review",))
        with (
            patch.object(api, "authenticated_user", AsyncMock(return_value=user)),
            patch.object(api, "bounded_json_payload", AsyncMock(return_value={})),
            patch.object(api, "submit_worker_verification", side_effect=HTTPException(422)),
        ):
            tasks = BackgroundTasks()
            with self.assertRaises(HTTPException):
                asyncio.run(api.post_my_verification(
                    "identity", None, Response(), tasks, authorization="synthetic"))
            self.assertFalse(tasks.tasks)


    def test_owner_and_passport_subscriptions_are_independent_on_one_device(self):
        manager = {"sub": "logist", "sid": "manager-session"}
        device = subscription("https://fcm.googleapis.com/fcm/send/manager")
        order_push._subscribe(self.directory, manager, device, verification=True)
        order_push._subscribe(self.directory, manager, device, owner=True)
        self.assertTrue(order_push._subscribed(self.directory, manager, verification=True))
        self.assertTrue(order_push._subscribed(self.directory, manager, owner=True))
        self.assertTrue(order_push._unsubscribe(self.directory, manager, owner=True))
        self.assertTrue(order_push._subscribed(self.directory, manager, verification=True))
        self.assertFalse(order_push._subscribed(self.directory, manager, owner=True))
        order_push._subscribe(self.directory, manager, device, owner=True)
        self.assertTrue(order_push._unsubscribe(self.directory, manager, verification=True))
        self.assertTrue(order_push._subscribed(self.directory, manager, owner=True))
        self.assertFalse(order_push._unsubscribe(self.directory, manager, owner=True))

        order_push._subscribe(self.directory, manager, device, verification=True)
        order_push._subscribe(self.directory, manager, device, owner=True)
        worker = {"sub": "worker", "sid": "worker-session"}
        order_push._subscribe(self.directory, worker, device)
        self.assertFalse(order_push._subscribed(self.directory, manager, verification=True))
        self.assertFalse(order_push._subscribed(self.directory, manager, owner=True))
        self.assertTrue(order_push._subscribed(self.directory, worker))

    def test_assignment_refusal_notifies_only_routed_account_with_active_session(self):
        for account, sid in [
            ("owner", "owner-active"), ("owner", "owner-expired"),
            ("admin", "admin"), ("other-logist", "other"), ("client", "client"),
        ]:
            order_push._subscribe(
                self.directory, {"sub": account, "sid": sid},
                subscription(f"https://fcm.googleapis.com/fcm/send/{sid}"), owner=True,
            )
        order = {
            "id": "ORDER/1", "external_order_id": "ORDER/1", "status": "PROCESSED",
            "logist_account_id": "owner", "created_by_role": "logist", "created_by": "other-logist",
            "assigned_worker_ids": [],
            "applications": [{
                "worker_id": "synthetic-worker", "status": "REJECTED",
                "decision_reason": "assignment_declined", "decided_at": "event-time",
            }],
        }
        with (
            patch.object(order_push, "_directory", return_value=self.directory),
            patch.object(api, "get_order", return_value=order),
            patch.object(order_push, "_active_assignment_owner_session",
                         side_effect=lambda row, role: row["session_id"] != "owner-expired") as active,
            patch.object(order_push, "_send") as send,
        ):
            order_push.notify_assignment_declined("ORDER/1", "synthetic-worker", "assignment_declined", "stale")
            send.assert_not_called()
            order_push.notify_assignment_declined("ORDER/1", "synthetic-worker", "assignment_declined", "event-time")
            send.assert_called_once()
            self.assertEqual(send.call_args.args[2]["account_id"], "owner")
            payload = json.loads(send.call_args.args[3])
            self.assertEqual(payload["kind"], "assignment_declined")
            self.assertEqual(payload["order_number"], "ORDER/1")
            self.assertNotIn("synthetic-worker", send.call_args.args[3])
            self.assertTrue(all(call.args[1] == "logist" for call in active.call_args_list))
            send.reset_mock()
            order.update(created_by_role="client", created_by="client")
            order_push.notify_assignment_declined("ORDER/1", "synthetic-worker", "assignment_declined", "event-time")
            send.assert_called_once()
            self.assertEqual(send.call_args.args[2]["account_id"], "client")
            self.assertEqual(active.call_args.args[1], "client")

    def test_cancelled_order_targets_only_previously_assigned_active_workers(self):
        for worker in ("assigned", "signed-out", "pending", "unrelated"):
            order_push._subscribe(
                self.directory, {"sub": worker, "sid": worker},
                subscription(f"https://fcm.googleapis.com/fcm/send/{worker}"),
            )
        order = {"id": "ORDER/2", "status": "IN_PROCESS"}
        with (
            patch.object(order_push, "_directory", return_value=self.directory),
            patch.object(api, "get_order", return_value=order),
            patch.object(order_push, "_active_session", side_effect=lambda row: row["session_id"] != "signed-out"),
            patch.object(order_push, "_send") as send,
        ):
            order_push.notify_order_cancelled("ORDER/2", ["assigned", "signed-out"])
            send.assert_not_called()
            order["status"] = "JUNK"
            order_push.notify_order_cancelled("ORDER/2", ["assigned", "assigned", "signed-out"])
            send.assert_called_once()
            self.assertEqual(send.call_args.args[2]["worker_id"], "assigned")
            self.assertEqual(json.loads(send.call_args.args[3])["kind"], "order_cancelled")

    def test_assignment_push_requires_logist_or_client(self):
        for role in ("worker", "client", "logist"):
            user = {"sub": "synthetic", "sid": "session", "role": role}
            with patch.object(api, "authenticated_user", AsyncMock(return_value=user)):
                if role == "worker":
                    with self.assertRaises(HTTPException) as error:
                        asyncio.run(order_push._assignment_owner_user("synthetic", Response()))
                    self.assertEqual(error.exception.status_code, 403)
                else:
                    response = Response()
                    self.assertEqual(asyncio.run(order_push._assignment_owner_user("synthetic", response)), user)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
