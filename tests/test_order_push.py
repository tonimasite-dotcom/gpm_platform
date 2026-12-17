import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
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
