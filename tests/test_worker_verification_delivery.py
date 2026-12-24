import io
import json
import os
import sqlite3
import unittest
from contextlib import closing
from urllib import error

from app import crew_storage
from app import worker_verification_delivery as delivery


TOKEN = "a" * 64
ACCOUNT = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"


class WorkerVerificationDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        api = crew_storage.api()
        self.api = api
        self.db.executescript(f"""
            CREATE TABLE {api.ACCOUNTS_TABLE_NAME}(account_id TEXT, role TEXT, is_active BOOLEAN);
            CREATE TABLE {api.PROFILES_TABLE_NAME}(account_id TEXT, data TEXT, updated_at TEXT);
            CREATE TABLE {api.WORKER_VERIFICATIONS_TABLE_NAME}(
                submission_id TEXT, worker_account_id TEXT, verification_type TEXT,
                status TEXT, submitted_at TEXT, reviewed_at TEXT, data TEXT
            );
            CREATE TABLE {crew_storage.LINKS}(
                source_instance TEXT, crm_worker_id TEXT, worker_account_id TEXT, linked_at TEXT
            );
        """)
        self.add_worker(ACCOUNT, "+7 (999) 000-45-01", "41")
        self.add_worker(OTHER, "8 (999) 000-45-02", "42", instance="https://unused.invalid")
        self.add_verification("a", "identity", "verified", "2026-12-17T10:00:00Z", "2026-12-17T11:00:00Z")
        self.add_verification("b", "identity", "pending", "2026-12-18T10:00:00Z")

    def add_worker(self, account, phone, worker_id=None, instance=None, active=True):
        self.db.execute(
            f"INSERT INTO {self.api.ACCOUNTS_TABLE_NAME} VALUES (?, 'worker', ?)", (account, active)
        )
        self.db.execute(
            f"INSERT INTO {self.api.PROFILES_TABLE_NAME} VALUES (?, ?, '2026-12-17T09:00:00Z')",
            (account, json.dumps({"phone": phone, "name": "Private test name"})),
        )
        if worker_id is not None:
            self.db.execute(
                f"INSERT INTO {crew_storage.LINKS} VALUES (?, ?, ?, '2026-12-17T09:01:00Z')",
                (instance or self.api.CRM_SYNC_INSTANCE, worker_id, account),
            )

    def add_verification(self, row, kind, status, submitted, reviewed=None):
        self.db.execute(
            f"INSERT INTO {self.api.WORKER_VERIFICATIONS_TABLE_NAME} VALUES (?, ?, ?, ?, ?, ?, ?)",
            (row, ACCOUNT, kind, status, submitted, reviewed, '{"document":"private test attachment"}'),
        )

    def snapshot(self):
        candidates, skipped = delivery.read_snapshots(self.db)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(dict(skipped), {})
        return candidates[0]

    def test_only_linked_worker_current_status_is_exported(self):
        first = self.snapshot()
        self.assertEqual((first.worker_id, first.identity_status, first.npd_status),
                         (41, "pending", "not_submitted"))
        self.assertEqual(delivery.read_snapshots(self.db, 42)[0], [])
        self.assertEqual(delivery.read_snapshots(self.db, 41)[0], [first])
        event = first.event(TOKEN)
        self.assertEqual(set(event), {"profile_id", "link", "verification"})
        self.assertEqual(set(event["link"]), {"worker_id", "phone_proof"})
        self.assertEqual(set(event["verification"]), {"revision", "identity_status", "npd_status"})
        self.assertNotIn(first.phone, json.dumps(event))
        self.assertNotIn("Private test name", json.dumps(event))
        self.assertNotIn("private test attachment", json.dumps(event))
        self.assertNotIn(ACCOUNT, json.dumps(event))

        self.db.execute(
            f"UPDATE {self.api.WORKER_VERIFICATIONS_TABLE_NAME} SET status = ?, reviewed_at = ? WHERE submission_id = 'b'",
            ("verified", "2026-12-18T11:00:00Z"),
        )
        self.add_verification("c", "npd", "rejected", "2026-12-18T10:30:00Z", "2026-12-18T11:01:00Z")
        updated = self.snapshot()
        self.assertEqual((updated.identity_status, updated.npd_status), ("verified", "rejected"))
        self.assertGreater(updated.revision, first.revision)
        self.assertEqual(updated.event(TOKEN), self.snapshot().event(TOKEN))

    def test_duplicate_account_phone_is_not_sent(self):
        self.add_worker("another-account", "89990004501")
        candidates, skipped = delivery.read_snapshots(self.db)
        self.assertEqual(candidates, [])
        self.assertEqual(skipped["phone_unavailable_or_ambiguous"], 1)

    def test_inactive_account_is_not_sent(self):
        self.db.execute(
            f"UPDATE {self.api.ACCOUNTS_TABLE_NAME} SET is_active = FALSE WHERE account_id = ?",
            (ACCOUNT,),
        )
        self.assertEqual(delivery.read_snapshots(self.db)[0], [])

    def test_sender_accepts_only_the_expected_receiver_result(self):
        snapshot = self.snapshot()

        def accepted(req, timeout):
            self.assertEqual(req.full_url, self.api.CRM_SYNC_INSTANCE + delivery.RECEIVER_PATH)
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Authorization"), f"Bearer {TOKEN}")
            self.assertEqual(json.loads(req.data), snapshot.event(TOKEN))
            self.assertEqual(timeout, 5)
            return io.BytesIO(b'{"result":"updated","worker_id":41}')

        self.assertEqual(delivery.send_snapshot(snapshot, TOKEN, accepted), "updated")
        with self.assertRaises(delivery.DeliveryError):
            delivery.send_snapshot(snapshot, TOKEN, lambda *_args, **_kw: io.BytesIO(
                b'{"result":"updated","worker_id":42}'
            ))
        with self.assertRaises(delivery.DeliveryError):
            delivery.send_snapshot(snapshot, "", accepted)

        def redirect(req, timeout):
            raise error.HTTPError(req.full_url, 302, "redirect", {}, None)

        with self.assertRaises(delivery.DeliveryError):
            delivery.send_snapshot(snapshot, TOKEN, redirect)
        self.assertIsNone(delivery.NoRedirect().redirect_request(
            None, None, 302, "redirect", {}, "https://unused.invalid"
        ))


@unittest.skipUnless(os.environ.get("GPM_TEST_POSTGRES_URL"), "synthetic PostgreSQL service not configured")
class WorkerVerificationPostgresTests(unittest.TestCase):
    def test_postgres_snapshot_matches_sqlite_contract(self):
        import psycopg2
        from urllib.parse import urlparse

        dsn = os.environ["GPM_TEST_POSTGRES_URL"]
        target = urlparse(dsn)
        self.assertIn(target.hostname, {"127.0.0.1", "localhost"})
        self.assertEqual(target.path, "/gpm_test")
        api = crew_storage.api()
        with closing(psycopg2.connect(dsn)) as db, db.cursor() as cursor:
            cursor.execute(f"""
                CREATE TEMP TABLE {api.ACCOUNTS_TABLE_NAME}(account_id TEXT, role TEXT, is_active BOOLEAN);
                CREATE TEMP TABLE {api.PROFILES_TABLE_NAME}(account_id TEXT, data JSONB, updated_at TIMESTAMPTZ);
                CREATE TEMP TABLE {api.WORKER_VERIFICATIONS_TABLE_NAME}(
                    submission_id TEXT, worker_account_id TEXT, verification_type TEXT,
                    status TEXT, submitted_at TIMESTAMPTZ, reviewed_at TIMESTAMPTZ
                );
                CREATE TEMP TABLE {crew_storage.LINKS}(
                    source_instance TEXT, crm_worker_id TEXT, worker_account_id TEXT, linked_at TIMESTAMPTZ
                )
            """)
            cursor.execute(f"INSERT INTO {api.ACCOUNTS_TABLE_NAME} VALUES (%s, 'worker', TRUE)", (ACCOUNT,))
            cursor.execute(
                f"INSERT INTO {api.PROFILES_TABLE_NAME} VALUES (%s, %s, '2026-12-17T09:00:00Z')",
                (ACCOUNT, '{"phone": "+79990004501"}'),
            )
            cursor.execute(
                f"INSERT INTO {crew_storage.LINKS} VALUES (%s, '41', %s, '2026-12-17T09:00:00Z')",
                (api.CRM_SYNC_INSTANCE, ACCOUNT),
            )
            cursor.execute(f"""INSERT INTO {api.WORKER_VERIFICATIONS_TABLE_NAME} VALUES
                ('1', %s, 'identity', 'verified', '2026-12-17T10:00:00Z', '2026-12-17T11:00:00Z'),
                ('2', %s, 'identity', 'pending', '2026-12-18T10:00:00Z', NULL),
                ('3', %s, 'npd', 'verified', '2026-12-17T10:00:00Z', '2026-12-18T10:30:00Z')""",
                (ACCOUNT, ACCOUNT, ACCOUNT),
            )
            expected, skipped = delivery.read_snapshots(db)
            db.rollback()
        self.assertEqual(dict(skipped), {})
        self.assertEqual(len(expected), 1)
        self.assertEqual((expected[0].identity_status, expected[0].npd_status), ("pending", "verified"))
        self.assertEqual(expected[0].revision, 1797589800000000)
