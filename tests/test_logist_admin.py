import os
import unittest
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

    def test_limit_is_configuration_only_no_publication_block(self):
        self.assertIsNone(self.staff_policy()["max_orders"])
        first = self.incoming("LIMIT-1")
        api.persist_published_order(first, actor=None, strict_crm_owner=True)
        logist_admin.update_policy(self.logist, self.staff_id, {"max_orders": 1})
        self.assertEqual(api.persist_published_order(first, actor=None, strict_crm_owner=True)["id"], first["id"])
        second = self.incoming("LIMIT-2")
        third = self.incoming("LIMIT-3")
        for order in (second, third):
            self.assertEqual(api.persist_published_order(order, actor=None, strict_crm_owner=True)["id"], order["id"])
        self.assertEqual(self.staff_policy()["max_orders"], 1)
        self.assertIsNone(logist_admin.update_policy(self.logist, self.staff_id, {"max_orders": None})["max_orders"])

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
