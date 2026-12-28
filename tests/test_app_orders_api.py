import base64
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException

from app import account_invite_cli
from app import app_orders_api as api


class _FixedDateTime(datetime):
    """A `datetime` subclass whose `.now()` returns a fixed instant.

    Real subclassing (not a Mock) so isinstance checks and other datetime
    arithmetic elsewhere in the module under test keep working normally.
    """

    _fixed_now: datetime

    @classmethod
    def now(cls, tz=None):
        return cls._fixed_now if tz is None else cls._fixed_now.astimezone(tz)


@contextmanager
def _frozen_moscow_datetime(year: int, month: int, day: int, hour: int, minute: int):
    """Freeze `app_orders_api.datetime.now(MOSCOW_TZ)` to a fixed local moment."""
    frozen = type("_FixedDateTime", (_FixedDateTime,), {})
    frozen._fixed_now = datetime(year, month, day, hour, minute, tzinfo=api.MOSCOW_TZ)
    with patch("app.app_orders_api.datetime", frozen):
        yield


def sample_payload(*, source: str = "external") -> dict:
    scheduled_at = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    return {
        "source": source,
        "client_email": "client@example.test",
        "client_phone": "+70000000000",
        "order_data": {
            "order_number": "ORDER-1",
            "completion_date": {"date": scheduled_at},
            "loaders": {"loader_count": 2},
            "info": {
                "address": "Тестовый адрес",
                "address_street": "Тестовая улица",
                "address_number": "1",
                "additional": "",
            },
            "hours": 4,
            "price_per_hour": 600,
            "note": "Тестовая заявка",
        },
    }


class ActiveApiTests(unittest.TestCase):
    def test_application_order_start_on_create_and_draft_edit(self) -> None:
        now = datetime(2026, 12, 17, 10, 0, tzinfo=api.MOSCOW_TZ)
        actor = {"sub": "client-1", "role": "client"}
        draft = api.normalize_external_order(
            sample_payload(source="manual"), created_by="client-1", created_by_role="client",
        )
        cases = (
            (timedelta(days=-1), "Дата и время уже прошли. Укажите новые."),
            (timedelta(0), "Дата и время уже прошли. Укажите новые."),
            (timedelta(minutes=59), "Выберите время не раньше чем через час."),
            (timedelta(hours=1), None),
            (timedelta(days=400), None),
        )
        with _frozen_moscow_datetime(2026, 12, 17, 10, 0):
            for delay, message in cases:
                with self.subTest(delay=delay):
                    starts_at = (now + delay).isoformat()
                    payload = sample_payload(source="manual")
                    payload["order_data"]["completion_date"]["date"] = starts_at
                    if message is None:
                        created = api.normalize_external_order(
                            payload, created_by="client-1", created_by_role="client",
                        )
                        edited = api.validate_order_patch(
                            draft, {"scheduled_at": starts_at}, actor=actor, integration=False,
                        )
                        self.assertEqual(created["scheduled_at"], starts_at)
                        self.assertEqual(edited["scheduled_at"], starts_at)
                    else:
                        with self.assertRaises(ValueError) as create_error:
                            api.normalize_external_order(
                                payload, created_by="client-1", created_by_role="client",
                            )
                        self.assertEqual(str(create_error.exception), message)
                        with self.assertRaises(HTTPException) as edit_error:
                            api.validate_order_patch(
                                draft, {"scheduled_at": starts_at}, actor=actor, integration=False,
                            )
                        self.assertEqual(edit_error.exception.status_code, 422)
                        self.assertEqual(edit_error.exception.detail, message)

    def test_order_routes_accept_crm_numbers_with_slashes(self) -> None:
        cases = (
            ("/app-api/me/orders/{order_id:path}", "/app-api/me/orders/033/25"),
            ("/app-api/orders/{order_id:path}", "/app-api/orders/033/25"),
            (
                "/app-api/me/orders/{order_id:path}/applications",
                "/app-api/me/orders/033/25/applications",
            ),
            (
                "/app-api/me/orders/{order_id:path}/applications/{application_id}",
                "/app-api/me/orders/033/25/applications/application-1",
            ),
        )

        routes = {route.path: route for route in api.app.routes}
        for route_path, request_path in cases:
            with self.subTest(route=route_path):
                match = routes[route_path].path_regex.fullmatch(request_path)
                self.assertIsNotNone(match)
                self.assertEqual(match.groupdict()["order_id"], "033/25")

    def test_chat_routes_accept_crm_numbers_with_slashes(self) -> None:
        cases = (
            (
                "/app-api/me/chats/{thread_id:path}",
                "/app-api/me/chats/chat-033/25-workerLogist",
            ),
            (
                "/app-api/me/chats/{thread_id:path}/messages",
                "/app-api/me/chats/chat-033/25-workerLogist/messages",
            ),
            (
                "/app-api/me/chats/{thread_id:path}/support",
                "/app-api/me/chats/chat-033/25-workerLogist/support",
            ),
            (
                "/app-api/me/chats/{thread_id:path}/attention",
                "/app-api/me/chats/chat-033/25-workerLogist/attention",
            ),
        )

        routes = {route.path: route for route in api.app.routes}
        for route_path, request_path in cases:
            with self.subTest(route=route_path):
                match = routes[route_path].path_regex.fullmatch(request_path)
                self.assertIsNotNone(match)
                self.assertEqual(
                    match.groupdict()["thread_id"],
                    "chat-033/25-workerLogist",
                )

    @unittest.skipUnless(
        os.getenv("GPM_TEST_POSTGRES_URL"),
        "GPM_TEST_POSTGRES_URL is only configured in backend CI",
    )
    def test_postgres_account_schema_login_and_revocation(self) -> None:
        dsn = os.environ["GPM_TEST_POSTGRES_URL"]
        if api.psycopg2 is None:
            self.fail("psycopg2 is required for the PostgreSQL integration test")
        connection = api.psycopg2.connect(dsn)
        try:
            with connection.cursor() as cursor:
                cursor.execute("DROP TABLE IF EXISTS gpm_app_company_logist_invitations")
                cursor.execute("DROP TABLE IF EXISTS gpm_app_company_logists")
                cursor.execute(f"DROP TABLE IF EXISTS {api.CHAT_READS_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.CHAT_MESSAGES_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.CHAT_THREADS_TABLE_NAME}")
                cursor.execute(
                    f"DROP TABLE IF EXISTS {api.ACTOR_DAILY_ORDER_SEQUENCE_TABLE_NAME}"
                )
                cursor.execute(f"DROP TABLE IF EXISTS {api.ACTOR_CODES_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.ACTOR_CODE_SEQUENCE_TABLE_NAME}")
                cursor.execute(
                    f"DROP TABLE IF EXISTS {api.WORKER_VERIFICATIONS_TABLE_NAME}"
                )
                cursor.execute(f"DROP TABLE IF EXISTS {api.PROFILES_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.SESSIONS_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.INVITATIONS_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.AUDIT_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.ACCOUNTS_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.MIGRATIONS_TABLE_NAME}")
                cursor.execute(f"DROP TABLE IF EXISTS {api.TABLE_NAME}")
            connection.commit()
        finally:
            connection.close()

        environment = {
            "GPM_APP_DATABASE_URL": dsn,
            "GPM_APP_CLIENT_USERNAME": "postgres-client",
            "GPM_APP_CLIENT_PASSWORD": "a-strong-test-password",
            "GPM_APP_JWT_SECRET": "x" * 32,
        }
        with patch.dict(os.environ, environment, clear=True):
            api.init_db()
            invitation = api.create_account_invitation(
                "postgres-worker",
                "worker",
                created_by="ci",
            )
            invited_account = api.redeem_account_invitation(
                invitation["token"],
                "Strong synthetic password 42!",
                expected_role="worker",
            )
            invited_worker = api.current_user(
                "Bearer "
                + api.check_app_credentials(
                    "postgres-worker", "Strong synthetic password 42!"
                )["access_token"]
            )
            verification = api.submit_worker_verification(
                invited_worker,
                "npd",
                {"data": {"inn": "000000000000"}},
            )
            account = api.check_app_credentials(
                "postgres-client",
                "a-strong-test-password",
            )
            user = api.current_user(f"Bearer {account['access_token']}")
            api.update_account_profile(user, {"display_name": "Тестовый клиент"})
            order = api.normalize_external_order(sample_payload())
            order.update({
                "created_by": user["sub"],
                "created_by_role": "client",
                "status": "IN_PROCESS",
                "assigned_worker_ids": [invited_worker["sub"]],
            })
            api.persist_published_order(order, actor=None)
            thread_id = api.list_account_chat_threads(user)[0]["id"]
            thread, _ = api.get_account_chat_messages(thread_id, invited_worker)
            self.assertEqual(thread["type"], "clientWorker")
            self.assertEqual(thread["participants"], [
                {"name": "Тестовый клиент", "role": "client", "is_leader": False},
                {"name": "", "role": "worker", "is_leader": False},
            ])

            # Exercise the PostgreSQL locking path and both request routes.
            with self.assertRaises(HTTPException) as absent:
                api.request_chat_support(thread_id, user)
            self.assertEqual(absent.exception.status_code, 409)
            logist_id = self._create_actor_account("logist", username="postgres-logist")
            logist = {"sub": logist_id, "role": "logist"}
            order["logist_account_id"] = logist_id
            api.save_order(order)
            self._assert_support_lifecycle(thread_id, user, logist)

            api.revoke_session(user)
            with self.assertRaises(HTTPException) as caught:
                api.current_user(f"Bearer {account['access_token']}")

        self.assertEqual(caught.exception.status_code, 401)
        self.assertEqual(invited_account["role"], "worker")
        self.assertEqual(verification["status"], "pending")

    def test_api_lock_contains_all_direct_pins(self) -> None:
        repository_root = Path(__file__).resolve().parents[1]

        def pinned_requirements(filename: str) -> set[str]:
            return {
                line.strip().lower()
                for line in (repository_root / filename)
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            }

        direct = pinned_requirements("requirements-api.txt")
        locked = pinned_requirements("requirements-api.lock")
        self.assertLessEqual(direct, locked)

    def test_local_cors_origins_are_exact(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GPM_APP_ALLOWED_ORIGINS": (
                    "http://127.0.0.1:8090,http://localhost:8090"
                )
            },
            clear=False,
        ):
            origins = api.parse_allowed_origins()

        self.assertEqual(
            origins,
            ["http://127.0.0.1:8090", "http://localhost:8090"],
        )
        self.assertNotIn("http://localhost:8091", origins)

    def test_manual_order_keeps_source_and_drops_raw_payload(self) -> None:
        order = api.normalize_external_order(
            sample_payload(source="manual"),
            created_by="client-1",
            created_by_role="client",
        )

        self.assertEqual(order["source"], "manual")
        self.assertEqual(order["source_system"], "gpm-app")
        self.assertEqual(order["created_by"], "client-1")
        self.assertNotIn("source_payload", order)
        self.assertNotEqual(order["created_at"], order["scheduled_at"])

    def test_reimport_preserves_workflow_state(self) -> None:
        incoming = api.normalize_external_order(sample_payload())
        existing = {
            **incoming,
            "status": "IN_PROCESS",
            "assigned_worker_ids": ["worker-1"],
            "applications": [{"id": "application-1"}],
            "recruitment_closed_at": "2026-08-01T01:00:00Z",
            "recruitment_closed_by": "logist-1",
            "created_at": "2026-08-01T00:00:00Z",
        }

        merged = api.merge_existing_workflow_state(incoming, existing)

        self.assertEqual(merged["status"], "IN_PROCESS")
        self.assertEqual(merged["assigned_worker_ids"], ["worker-1"])
        self.assertEqual(merged["applications"], [{"id": "application-1"}])
        self.assertEqual(merged["recruitment_closed_by"], "logist-1")
        self.assertEqual(merged["recruitment_closed_at"], "2026-08-01T01:00:00Z")
        self.assertEqual(merged["created_at"], "2026-08-01T00:00:00Z")

    def test_worker_response_redacts_contact_fields(self) -> None:
        order = api.normalize_external_order(sample_payload())
        order["telegram_username"] = "private"
        order["logist_phone"] = "+70000000001"

        visible = api.order_for_user(
            order,
            {"sub": "worker-1", "role": "worker"},
        )

        self.assertNotIn("client_email", visible)
        self.assertNotIn("client_phone", visible)
        self.assertNotIn("telegram_username", visible)
        self.assertNotIn("logist_phone", visible)

    def test_client_only_sees_owned_orders(self) -> None:
        own = api.normalize_external_order(
            sample_payload(source="manual"),
            created_by="client-1",
            created_by_role="client",
        )
        other = {**own, "id": "ORDER-2", "created_by": "client-2"}

        visible = api.orders_for_user(
            [own, other],
            {"sub": "client-1", "role": "client"},
        )

        self.assertEqual([item["id"] for item in visible], ["ORDER-1"])

    def test_public_worker_provides_only_confirmed_document_flags(self) -> None:
        worker = {
            "id": "worker-1",
            "identity_status": "verified",
            "npd_status": "pending",
            "passport": "private",
            "inn": "private",
            "phone_number": "private",
            "identity_rejection_reason": "private",
        }
        order = {
            "applications": [{"worker_id": "worker-1"}],
            "assigned_worker_ids": ["worker-1"],
        }
        with patch.object(api, "worker_summary", return_value=worker):
            visible = api.enrich_order_worker_profiles([order])[0]
        public = {"id": "worker-1", "passport_verified": True}
        self.assertEqual(visible["applications"][0]["worker"], public)
        self.assertEqual(visible["assigned_workers"][0], public)
        self.assertEqual(
            api.public_order_worker({"identity_status": "rejected", "npd_status": "verified"}),
            {"self_employed_verified": True},
        )

    def test_logist_only_sees_own_orders(self) -> None:
        assigned_payload = sample_payload()
        assigned_payload["logist_phone"] = "+7 900 111-22-33"
        assigned_payload["order_data"]["order_number"] = "ORDER-ASSIGNED"
        assigned = api.normalize_external_order(assigned_payload)
        assigned["logist_account_id"] = "logist-1"
        other_payload = sample_payload()
        other_payload["logist_phone"] = "8 (900) 999-88-77"
        other_payload["order_data"]["order_number"] = "ORDER-OTHER"
        other = api.normalize_external_order(other_payload)
        other["logist_account_id"] = "logist-2"
        legacy_payload = sample_payload()
        legacy_payload["logist_phone"] = "8 (900) 111-22-33"
        legacy_payload["order_data"]["order_number"] = "ORDER-LEGACY"
        legacy = api.normalize_external_order(legacy_payload)
        unrouted_payload = sample_payload()
        unrouted_payload["logist_phone"] = ""
        unrouted_payload["order_data"]["order_number"] = "ORDER-UNROUTED"
        unrouted = api.normalize_external_order(unrouted_payload)
        published = {**other, "id": "ORDER-PUBLISHED", "status": "PROCESSED"}
        own_manual = api.normalize_external_order(
            sample_payload(source="manual"),
            created_by="logist-1",
            created_by_role="logist",
        )

        visible = api.orders_for_user(
            [assigned, other, legacy, unrouted, published, own_manual],
            {"sub": "logist-1", "role": "logist"},
            profile={"phone": "8 900 111 22 33"},
        )

        self.assertEqual(
            [item["id"] for item in visible],
            ["ORDER-ASSIGNED", "ORDER-LEGACY", "ORDER-1"],
        )

    def test_worker_only_discovers_published_orders_in_profile_cities(self) -> None:
        moscow_payload = sample_payload()
        moscow_payload["city"] = "г. Москва"
        moscow = api.normalize_external_order(moscow_payload)
        moscow["status"] = "PROCESSED"
        petersburg_payload = sample_payload()
        petersburg_payload["city"] = "Санкт-Петербург"
        petersburg_payload["order_data"]["order_number"] = "ORDER-SPB"
        petersburg = api.normalize_external_order(petersburg_payload)
        petersburg["status"] = "PROCESSED"

        visible = api.orders_for_user(
            [moscow, petersburg],
            {"sub": "worker-1", "role": "worker"},
            profile={"cities": ["Казань", "Москва"]},
        )

        self.assertEqual([item["id"] for item in visible], ["ORDER-1"])

    def test_worker_discovers_order_with_city_embedded_in_address(self) -> None:
        payload = sample_payload()
        payload["order_data"]["info"]["address"] = (
            "г Москва, шоссе Алтуфьевское 1-й км"
        )
        order = api.normalize_external_order(payload)
        order["status"] = "PROCESSED"

        self.assertEqual(order["city"], "Москва")
        self.assertTrue(
            api.worker_can_discover_order(order, {"cities": ["Москва"]})
        )

        order["city"] = ""
        self.assertTrue(
            api.worker_can_discover_order(order, {"cities": ["г. Москва"]})
        )
        self.assertFalse(
            api.worker_can_discover_order(order, {"cities": ["Тула"]})
        )

    def test_bare_city_in_import_and_published_order_without_city(self) -> None:
        worker = {"sub": "worker-1", "role": "worker"}
        for address, city in (
            ("Москва, Тестовая улица, 7", "Москва"),
            ("  САНКТ-ПЕТЕРБУРГ , Тестовая улица, 1", "Санкт-Петербург"),
        ):
            with self.subTest(city=city):
                payload = sample_payload()
                payload["order_data"]["info"]["address"] = address
                order = api.normalize_external_order(payload)
                self.assertEqual(order["city"], city)
                order.update(status="PROCESSED", city="")
                before = json.dumps(order, sort_keys=True)
                visible = api.orders_for_user([order], worker, profile={"cities": [city]})
                self.assertEqual([o["id"] for o in visible], [order["id"]])
                self.assertIsNone(visible[0]["worker_application_status"])
                self.assertEqual(json.dumps(order, sort_keys=True), before)
                self.assertFalse(api.orders_for_user([order], worker, profile={"cities": ["Тула"]}))

    def test_address_fallback_keeps_explicit_city_and_other_discovery_checks(self) -> None:
        order = {"status": "PROCESSED", "address": "Москва, Тестовый проспект, 7"}
        worker = {"cities": ["Москва"]}
        self.assertTrue(api.worker_can_discover_order(order, worker))
        self.assertTrue(api.worker_can_discover_order({**order, "city": "  "}, worker))
        for change in (
            {"city": "Тула"}, {"status": "NEW"}, {"status": "JUNK"},
            {"moderation_parent_id": "parent"}, {"national": "yes"},
            {"address": "Москва"}, {"address": "Москва, "},
            {"address": "Московская область, Химки, 7"},
            {"address": "Московская улица, 7"}, {"address": "проспект Москва, 7"},
        ):
            with self.subTest(change=change):
                self.assertFalse(api.worker_can_discover_order({**order, **change}, worker))
        self.assertEqual(api.city_from_address("Тестовая улица, дом 1"), "")
        self.assertEqual(api.city_from_address("г. Тула, Тестовая улица, 7"), "Тула")

    def test_worker_discovery_respects_order_citizenship(self) -> None:
        russian_payload = sample_payload()
        russian_payload["city"] = "Москва"
        russian_payload["order_data"]["national"] = "yes"
        russian = api.normalize_external_order(russian_payload)
        russian["status"] = "PROCESSED"

        non_russian_payload = sample_payload()
        non_russian_payload["city"] = "Москва"
        non_russian_payload["order_data"]["order_number"] = "ORDER-NON-RU"
        non_russian_payload["order_data"]["national"] = "no"
        non_russian = api.normalize_external_order(non_russian_payload)
        non_russian["status"] = "PROCESSED"

        russian_profile = {"cities": ["Москва"], "nationality": True}
        non_russian_profile = {"cities": ["Москва"], "nationality": False}

        self.assertTrue(api.worker_can_discover_order(russian, russian_profile))
        self.assertFalse(api.worker_can_discover_order(russian, non_russian_profile))
        self.assertTrue(
            api.worker_can_discover_order(non_russian, russian_profile)
        )
        self.assertTrue(
            api.worker_can_discover_order(non_russian, non_russian_profile)
        )
        self.assertEqual(non_russian["national"], "no")
        self.assertEqual(non_russian["nationality"], "non_ru")

    def test_logist_publication_makes_city_order_visible_to_workers(self) -> None:
        payload = sample_payload()
        payload["city"] = "Москва"
        order = api.normalize_external_order(payload)
        order["logist_account_id"] = "logist-1"
        logist = {"sub": "logist-1", "role": "logist"}
        worker = {"sub": "worker-1", "role": "worker"}
        worker_profile = {"cities": ["Москва", "Казань"]}

        self.assertEqual(
            api.orders_for_user([order], worker, profile=worker_profile), []
        )

        patch = api.validate_order_patch(
            order,
            {"status": "PROCESSED"},
            actor=logist,
            integration=False,
        )
        published = {**order, **patch}

        self.assertEqual(published["status"], "PROCESSED")
        self.assertEqual(
            len(api.orders_for_user([published], worker, profile=worker_profile)),
            1,
        )

    def test_logist_cannot_publish_another_logists_order(self) -> None:
        order = api.normalize_external_order(sample_payload())
        order["logist_account_id"] = "logist-2"

        with self.assertRaises(HTTPException) as caught:
            api.validate_order_patch(
                order,
                {"status": "PROCESSED"},
                actor={"sub": "logist-1", "role": "logist"},
                integration=False,
            )

        self.assertEqual(caught.exception.status_code, 403)

    def test_order_owner_can_edit_active_but_not_closed_order(self) -> None:
        payload = sample_payload()
        payload["city"] = "Москва"
        order = api.normalize_external_order(payload)
        order["logist_account_id"] = "logist-1"
        logist = {"sub": "logist-1", "role": "logist"}

        patch = api.validate_order_patch(
            order,
            {
                "city": "Тула",
                "address": "г Тула, ул. Тестовая, 1",
                "workers_count": 3,
                "hours": 6,
                "national": "yes",
                "work_mode": "shift",
                "shift_description": "Тестовая смена",
            },
            actor=logist,
            integration=False,
        )

        self.assertEqual(patch["city"], "Тула")
        self.assertEqual(patch["workers_count"], 3)
        self.assertEqual(patch["nationality"], "ru")
        self.assertEqual(patch["address_lat"], 0)

        published = {**order, "status": "PROCESSED"}
        updated = api.validate_order_patch(published, {"city": "Казань"}, actor=logist, integration=False)
        self.assertEqual(updated["city"], "Казань")
        closed = {**order, "status": "CONVERTED"}
        with self.assertRaises(HTTPException) as caught:
            api.validate_order_patch(
                closed,
                {"city": "Казань"},
                actor=logist,
                integration=False,
            )
        self.assertEqual(caught.exception.status_code, 409)

    def test_published_terms_reach_only_previous_workers_and_decline_keeps_rating(self) -> None:
        worker = {"sub": "worker-1", "role": "worker"}
        applicant = {"sub": "worker-2", "role": "worker"}
        other = {"sub": "worker-3", "role": "worker"}
        logist = {"sub": "logist-1", "role": "logist"}
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(os.environ, {
            "GPM_APP_SQLITE_DB_FILE": os.path.join(temp_dir, "orders.sqlite3"),
            "GPM_APP_DATABASE_URL": "",
            "DATABASE_URL": "",
        }):
            order = api.normalize_external_order(sample_payload())
            order.update(
                logist_account_id=logist["sub"], status="IN_PROCESS",
                assigned_worker_ids=[worker["sub"]], description="Старое описание",
                city="Москва",
                applications=[
                    {"id": "a1", "worker_id": worker["sub"], "status": "APPROVED"},
                    {"id": "a2", "worker_id": applicant["sub"], "status": "PENDING"},
                ],
            )
            api.save_order(order)
            order_id = order["id"]
            push = BackgroundTasks()
            first = api.patch_order_atomically(
                order_id, {"description": "Новое описание", "city": "Казань"},
                actor=logist, integration=False, background_tasks=push,
            )
            first_changed_at = api.order_for_user(first, logist)["terms_changed_at"]
            self.assertIsNotNone(api.parse_db_datetime(first_changed_at))
            self.assertEqual(api.order_for_user(first, other)["terms_changed_at"], first_changed_at)
            self.assertEqual(
                api.order_for_user(first, {"role": "client", "sub": "client-1"})["terms_changed_at"],
                first_changed_at,
            )
            repeated = api.patch_order_atomically(
                order_id, {"description": "Новое описание", "city": "Казань"},
                actor=logist, integration=False, background_tasks=push,
            )
            self.assertEqual(api.order_for_user(repeated, logist)["terms_changed_at"], first_changed_at)
            self.assertEqual(len(push.tasks), 1)
            self.assertIs(push.tasks[0].func, api.order_push.notify_order_edit)
            self.assertEqual(push.tasks[0].args, (order_id, api.order_changes.revision(first)))
            for actor in (worker, applicant):
                visible = api.orders_for_user([first], actor, profile={})[0]
                self.assertEqual(visible["worker_order_change"]["changes"], [
                    {"field": "description", "before": "Старое описание", "after": "Новое описание"},
                    {"field": "city", "before": "Москва", "after": "Казань"},
                ])
                self.assertNotIn(api.order_changes.STATE, visible)
            self.assertNotIn("worker_order_change", api.order_for_user(first, other))
            self.assertNotIn("worker_order_change", api.order_for_user(first, logist))
            first_revision = api.order_for_user(first, worker)["terms_revision"]

            latest = api.patch_order_atomically(
                order_id, {"description": "Последнее описание"}, actor=logist, integration=False,
            )
            revision = api.order_for_user(latest, worker)["terms_revision"]
            latest_changed_at = api.order_for_user(latest, worker)["terms_changed_at"]
            self.assertGreater(api.parse_db_datetime(latest_changed_at), api.parse_db_datetime(first_changed_at))
            self.assertNotEqual(first_revision, revision)
            with self.assertRaises(HTTPException) as stale:
                api.decide_worker_terms_atomically(order_id, worker, first_revision, True)
            self.assertEqual(stale.exception.status_code, 409)
            with self.assertRaises(HTTPException) as pending:
                api.create_attendance_challenge(order_id, worker, public_api_url="https://app-api.example.test")
            self.assertEqual(pending.exception.status_code, 409)
            with self.assertRaises(HTTPException) as premature:
                api.decide_order_application_atomically(order_id, "a2", "APPROVED", logist)
            self.assertEqual(premature.exception.status_code, 409)

            refusal_push = BackgroundTasks()
            declined = api.decide_worker_terms_atomically(order_id, worker, revision, False, refusal_push)
            self.assertEqual(len(refusal_push.tasks), 1)
            self.assertIs(refusal_push.tasks[0].func, api.order_push.notify_assignment_declined)
            self.assertEqual(refusal_push.tasks[0].args[:3], (order_id, worker["sub"], "order_changes_declined"))
            self.assertEqual(declined["status"], "PROCESSED")
            self.assertEqual(declined["worker_application_status"], "REJECTED")
            self.assertFalse(declined["is_assigned_to_worker"])
            self.assertNotIn("worker_order_change", declined)
            self.assertEqual(declined["terms_changed_at"], latest_changed_at)
            stored = api.get_order(order_id)
            self.assertEqual(stored["applications"][0]["decision_reason"], "order_changes_declined")
            self.assertEqual(stored.get("worker_reviews") or {}, {})
            own_change = api.order_for_user(stored, applicant)["worker_order_change"]
            self.assertEqual(own_change["changes"][0]["before"], "Старое описание")
            self.assertEqual(own_change["changes"][0]["after"], "Последнее описание")
            accepted = api.decide_worker_terms_atomically(order_id, applicant, revision, True)
            self.assertEqual(accepted["worker_application_status"], "PENDING")
            self.assertNotIn("worker_order_change", accepted)
            self.assertEqual(accepted["terms_changed_at"], latest_changed_at)
            self.assertEqual(
                api.decide_order_application_atomically(order_id, "a2", "APPROVED", logist)["status"],
                "APPROVED",
            )
            self.assertEqual(api.order_for_user(api.get_order(order_id), logist)["terms_changed_at"], latest_changed_at)

    def test_terms_changed_at_is_not_invented_for_legacy_or_moderation_copy(self) -> None:
        order = api.normalize_external_order(sample_payload())
        order["status"] = "PROCESSED"
        logist = {"sub": "logist-1", "role": "logist"}
        self.assertNotIn("terms_changed_at", api.order_for_user(order, logist))
        order[api.order_changes.STATE] = {"generation": "legacy", "batches": []}
        self.assertNotIn("terms_changed_at", api.order_for_user(order, logist))
        changed_at = "2026-12-21T10:00:00+00:00"
        api.order_changes.record(
            order, {"description": "Old"}, {"description": "New"}, changed_at=changed_at,
        )
        self.assertEqual(api.order_for_user(order, logist)["terms_changed_at"], changed_at)
        self.assertNotIn("terms_changed_at", api.order_for_user({**order, "status": "NEW"}, logist))
        self.assertNotIn("terms_changed_at", api.order_for_user(
            {**order, "status": "JUNK", "moderation_parent_id": "parent"}, logist,
        ))
        self.assertNotIn(api.order_changes.STATE, api.order_for_user(order, logist))

    def test_assigned_worker_can_confirm_or_free_the_slot(self) -> None:
        worker = {"sub": "worker-1", "role": "worker"}
        other = {"sub": "worker-2", "role": "worker"}
        logist = {"sub": "logist-1", "role": "logist"}
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(os.environ, {
            "GPM_APP_SQLITE_DB_FILE": os.path.join(temp_dir, "orders.sqlite3"),
            "GPM_APP_DATABASE_URL": "",
            "DATABASE_URL": "",
        }):
            order = api.normalize_external_order(sample_payload())
            order.update(
                logist_account_id=logist["sub"], status="PROCESSED", workers_count=1,
                applications=[{"id": "test-application", "worker_id": worker["sub"], "status": "PENDING"}],
            )
            api.save_order(order)
            order_id = order["id"]
            approved = api.decide_order_application_atomically(order_id, "test-application", "APPROVED", logist)
            self.assertEqual(api.order_application_view(approved)["assignment_confirmation_status"], "PENDING")
            saved = api.get_order(order_id)
            self.assertEqual(saved["status"], "IN_PROCESS")
            own = api.order_for_user(saved, worker)
            revision = own["worker_assignment_confirmation"]["revision"]
            self.assertNotIn("worker_assignment_confirmation", api.order_for_user(saved, other))
            self.assertNotIn(revision, json.dumps(api.order_for_user(saved, logist)))
            with self.assertRaises(HTTPException) as stale:
                api.decide_worker_assignment_atomically(order_id, worker, "old", True)
            self.assertEqual(stale.exception.status_code, 409)
            with self.assertRaises(HTTPException) as pending:
                api.create_attendance_challenge(order_id, worker, public_api_url="https://app-api.example.test")
            self.assertEqual(pending.exception.status_code, 409)

            confirmed = api.decide_worker_assignment_atomically(order_id, worker, revision, True)
            self.assertEqual(confirmed["assignment_confirmation_status"], "CONFIRMED")
            self.assertTrue(confirmed["is_assigned_to_worker"])
            self.assertNotIn("worker_assignment_confirmation", confirmed)
            repeated = api.decide_worker_assignment_atomically(order_id, worker, revision, True)
            self.assertEqual(confirmed, repeated)

            order["id"] = order["external_order_id"] = "ASSIGNMENT-DECLINE"
            api.save_order(order)
            declined_order_id = order["id"]
            api.decide_order_application_atomically(declined_order_id, "test-application", "APPROVED", logist)
            saved = api.get_order(declined_order_id)
            own = api.order_for_user(saved, worker)
            decline_revision = own["worker_assignment_confirmation"]["revision"]
            refusal_push = BackgroundTasks()
            declined = api.decide_worker_assignment_atomically(
                declined_order_id, worker, decline_revision, False, refusal_push,
            )
            self.assertEqual(len(refusal_push.tasks), 1)
            self.assertIs(refusal_push.tasks[0].func, api.order_push.notify_assignment_declined)
            self.assertEqual(refusal_push.tasks[0].args[:3], (
                declined_order_id, worker["sub"], "assignment_declined",
            ))
            self.assertFalse(declined["is_assigned_to_worker"])
            self.assertEqual(declined["status"], "PROCESSED")
            saved = api.get_order(declined_order_id)
            self.assertEqual(saved.get("worker_reviews") or {}, {})
            visible = api.order_for_user(saved, logist)["applications"][0]
            self.assertEqual(visible["assignment_confirmation_status"], "DECLINED")
            self.assertEqual(visible["decision_reason"], "assignment_declined")
            repeated_decline = api.decide_worker_assignment_atomically(
                declined_order_id, worker, decline_revision, False, refusal_push,
            )
            self.assertIsNone(repeated_decline)
            self.assertEqual(len(refusal_push.tasks), 1)

    def test_logist_cannot_edit_client_facing_prices(self) -> None:
        order = api.normalize_external_order(sample_payload())
        order["logist_account_id"] = "logist-1"
        logist = {"sub": "logist-1", "role": "logist"}

        for field in ("individual_price", "legal_price"):
            with self.assertRaises(HTTPException) as caught:
                api.validate_order_patch(
                    order,
                    {field: 900},
                    actor=logist,
                    integration=False,
                )
            self.assertEqual(caught.exception.status_code, 403)

        # Other draft fields remain editable for the owning logist.
        patch = api.validate_order_patch(
            order,
            {"city": "Тула"},
            actor=logist,
            integration=False,
        )
        self.assertEqual(patch["city"], "Тула")

    def test_republished_active_order_receives_latest_crm_content(self) -> None:
        payload = {**sample_payload(), "source_instance": api.CRM_SYNC_INSTANCE}
        original = api.normalize_external_order(payload)
        published = {
            **original,
            "status": "PROCESSED",
            "workers_count": 3,
            "address": "г Москва, ул. Отредактированная, 5",
        }

        resynced = api.normalize_external_order(payload)
        merged = api.merge_existing_workflow_state(resynced, published)

        self.assertEqual(merged["workers_count"], resynced["workers_count"])
        self.assertEqual(merged["address"], resynced["address"])
        self.assertEqual(merged["status"], "PROCESSED")

    def test_client_can_edit_only_own_draft(self) -> None:
        own_order = api.normalize_external_order(
            sample_payload(source="manual"),
            created_by="client-1",
            created_by_role="client",
        )

        patch = api.validate_order_patch(
            own_order,
            {"description": "Исправленное описание", "price_per_hour": 700},
            actor={"sub": "client-1", "role": "client"},
            integration=False,
        )
        self.assertEqual(patch["description"], "Исправленное описание")
        self.assertEqual(patch["price_per_hour"], 700)

        with self.assertRaises(HTTPException) as caught:
            api.validate_order_patch(
                own_order,
                {"description": "Чужое изменение"},
                actor={"sub": "client-2", "role": "client"},
                integration=False,
            )
        self.assertEqual(caught.exception.status_code, 403)

    def test_draft_edit_rejects_system_owned_fields(self) -> None:
        order = api.normalize_external_order(sample_payload())
        order["logist_account_id"] = "logist-1"

        with self.assertRaises(HTTPException) as caught:
            api.validate_order_patch(
                order,
                {"source": "manual", "logist_account_id": "logist-2"},
                actor={"sub": "logist-1", "role": "logist"},
                integration=False,
            )

        self.assertEqual(caught.exception.status_code, 422)

    def test_public_patch_rejects_unknown_fields(self) -> None:
        order = api.normalize_external_order(
            sample_payload(source="manual"),
            created_by="client-1",
            created_by_role="client",
        )

        with self.assertRaises(HTTPException) as caught:
            api.validate_order_patch(
                order,
                {"assigned_worker_ids": ["worker-1"]},
                actor={"sub": "client-1", "role": "client"},
                integration=False,
            )

        self.assertEqual(caught.exception.status_code, 422)

    def test_server_assigns_role_from_account(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "accounts.sqlite3")
            environment = {
                "GPM_APP_CLIENT_USERNAME": "client-1",
                "GPM_APP_CLIENT_PASSWORD": "a-strong-test-password",
                "GPM_APP_JWT_SECRET": "x" * 32,
                "GPM_APP_SQLITE_DB_FILE": db_path,
            }
            with patch.dict(os.environ, environment, clear=True):
                api.init_db()
                account = api.check_app_credentials(
                    "client-1",
                    "a-strong-test-password",
                )

            self.assertEqual(account["role"], "client")
            self.assertNotEqual(account["account_id"], "client-1")

            connection = sqlite3.connect(db_path)
            try:
                password_hash = connection.execute(
                    f"SELECT password_hash FROM {api.ACCOUNTS_TABLE_NAME}"
                ).fetchone()[0]
                audit_events = connection.execute(
                    f"SELECT event_type, outcome FROM {api.AUDIT_TABLE_NAME}"
                ).fetchall()
            finally:
                connection.close()
            self.assertTrue(password_hash.startswith("scrypt$"))
            self.assertNotIn("a-strong-test-password", password_hash)
            self.assertIn(("account_bootstrapped", "success"), audit_events)
            self.assertIn(("login", "success"), audit_events)

            with patch.dict(
                os.environ,
                {
                    "GPM_APP_ENV": "production",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                },
                clear=True,
            ):
                api.validate_account_source_configuration()
                db_account = api.check_app_credentials(
                    "client-1",
                    "a-strong-test-password",
                )
                user = api.current_user(f"Bearer {account['access_token']}")
                self.assertEqual(user["sub"], account["account_id"])
                self.assertEqual(user["username"], "client-1")
                api.revoke_session(user)
                with self.assertRaises(HTTPException) as caught:
                    api.current_user(f"Bearer {account['access_token']}")
                api.revoke_session(
                    api.current_user(f"Bearer {db_account['access_token']}")
                )

            self.assertEqual(caught.exception.status_code, 401)

    def test_account_is_locked_after_repeated_failed_logins(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "accounts.sqlite3")
            environment = {
                "GPM_APP_WORKER_USERNAME": "worker-1",
                "GPM_APP_WORKER_PASSWORD": "a-strong-test-password",
                "GPM_APP_JWT_SECRET": "x" * 32,
                "GPM_APP_SQLITE_DB_FILE": db_path,
            }
            with patch.dict(os.environ, environment, clear=True):
                api.init_db()
                for _ in range(api.LOGIN_FAILURE_LIMIT):
                    with self.assertRaises(HTTPException):
                        api.check_app_credentials("worker-1", "wrong-password")
                with self.assertRaises(HTTPException) as caught:
                    api.check_app_credentials("worker-1", "a-strong-test-password")

            self.assertEqual(caught.exception.status_code, 401)
            connection = sqlite3.connect(db_path)
            try:
                failed_count, locked_until = connection.execute(
                    f"""
                    SELECT failed_login_count, locked_until
                    FROM {api.ACCOUNTS_TABLE_NAME}
                    """
                ).fetchone()
            finally:
                connection.close()
            self.assertEqual(failed_count, api.LOGIN_FAILURE_LIMIT)
            self.assertIsNotNone(locked_until)

    def test_invitation_creates_db_account_and_cannot_be_replayed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "accounts.sqlite3")
            environment = {
                "GPM_APP_JWT_SECRET": "x" * 32,
                "GPM_APP_SQLITE_DB_FILE": db_path,
            }
            with patch.dict(os.environ, environment, clear=True):
                api.init_db()
                invitation = api.create_account_invitation(
                    "tester-client",
                    "client",
                    created_by="owner",
                )
                account = api.redeem_account_invitation(
                    invitation["token"],
                    "Strong synthetic password 42!",
                    expected_role="client",
                )
                logged_in = api.check_app_credentials(
                    "tester-client",
                    "Strong synthetic password 42!",
                )
                with self.assertRaises(HTTPException) as replayed:
                    api.redeem_account_invitation(
                        invitation["token"],
                        "Another strong password 43!",
                        expected_role="client",
                    )

            self.assertEqual(account["role"], "client")
            self.assertEqual(logged_in["account_id"], account["account_id"])
            self.assertEqual(replayed.exception.status_code, 400)
            connection = sqlite3.connect(db_path)
            try:
                token_hash, used_at = connection.execute(
                    f"SELECT token_hash, used_at FROM {api.INVITATIONS_TABLE_NAME}"
                ).fetchone()
                audit_outcomes = connection.execute(
                    f"""
                    SELECT outcome FROM {api.AUDIT_TABLE_NAME}
                    WHERE event_type = 'invitation_redeemed'
                    ORDER BY occurred_at
                    """
                ).fetchall()
            finally:
                connection.close()
            self.assertNotEqual(token_hash, invitation["token"])
            self.assertEqual(token_hash, api.invitation_token_hash(invitation["token"]))
            self.assertIsNotNone(used_at)
            self.assertEqual(audit_outcomes, [("success",), ("failure",)])

    def test_invitation_role_mismatch_does_not_consume_token(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "accounts.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_JWT_SECRET": "x" * 32,
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                },
                clear=True,
            ):
                api.init_db()
                invitation = api.create_account_invitation(
                    "tester-worker",
                    "worker",
                    created_by="owner",
                )
                with self.assertRaises(HTTPException):
                    api.redeem_account_invitation(
                        invitation["token"],
                        "Strong synthetic password 42!",
                        expected_role="client",
                    )
                with self.assertRaises(HTTPException):
                    api.redeem_account_invitation(
                        invitation["token"],
                        "tester-worker-password-42",
                        expected_role="worker",
                    )
                account = api.redeem_account_invitation(
                    invitation["token"],
                    "Strong synthetic password 42!",
                    expected_role="worker",
                )

            self.assertEqual(account["role"], "worker")

    def test_expired_invitation_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "accounts.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_JWT_SECRET": "x" * 32,
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                },
                clear=True,
            ):
                api.init_db()
                invitation = api.create_account_invitation(
                    "tester-logist",
                    "logist",
                    created_by="owner",
                )
                connection = sqlite3.connect(db_path)
                try:
                    connection.execute(
                        f"UPDATE {api.INVITATIONS_TABLE_NAME} SET expires_at = ?",
                        ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),),
                    )
                    connection.commit()
                finally:
                    connection.close()
                with self.assertRaises(HTTPException) as caught:
                    api.redeem_account_invitation(
                        invitation["token"],
                        "Strong synthetic password 42!",
                        expected_role="logist",
                    )

            self.assertEqual(caught.exception.status_code, 400)

    def test_cli_creates_three_role_invitations_in_protected_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "accounts.sqlite3")
            output = Path(temp_dir) / "tester-invitations.json"
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_JWT_SECRET": "x" * 32,
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                },
                clear=True,
            ):
                accounts = account_invite_cli.create_test_user_invitations(
                    prefix="tester-001",
                    created_by="owner",
                    output=output,
                )

            payload = json.loads(output.read_text(encoding="utf-8"))
            invitations = payload["invitations"]
            self.assertEqual(
                {account["role"] for account in accounts},
                {"client", "worker", "logist"},
            )
            self.assertEqual(len(invitations), 3)
            self.assertEqual(len({item["token"] for item in invitations}), 3)
            connection = sqlite3.connect(db_path)
            try:
                token_hashes = {
                    row[0]
                    for row in connection.execute(
                        f"SELECT token_hash FROM {api.INVITATIONS_TABLE_NAME}"
                    ).fetchall()
                }
            finally:
                connection.close()
            self.assertEqual(
                token_hashes,
                {api.invitation_token_hash(item["token"]) for item in invitations},
            )

    def test_cancelled_order_enqueues_once_and_only_for_assignments_after_commit(self) -> None:
        logist = {"sub": "logist-1", "role": "logist"}
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(os.environ, {
            "GPM_APP_SQLITE_DB_FILE": os.path.join(temp_dir, "orders.sqlite3"),
            "GPM_APP_DATABASE_URL": "",
            "DATABASE_URL": "",
        }):
            order = api.normalize_external_order(sample_payload())
            order.update(
                logist_account_id=logist["sub"], status="IN_PROCESS",
                assigned_worker_ids=["worker-1", "worker-2"],
                applications=[
                    {"id": "a1", "worker_id": "worker-1", "status": "APPROVED"},
                    {"id": "a2", "worker_id": "worker-2", "status": "APPROVED"},
                    {"id": "a3", "worker_id": "pending", "status": "PENDING"},
                ],
            )
            api.save_order(order)
            tasks = BackgroundTasks()
            result = api.patch_order_atomically(order["id"], {"status": "JUNK"},
                                                actor=logist, integration=False, background_tasks=tasks)
            self.assertEqual(result["status"], "JUNK")
            self.assertEqual(api.get_order(order["id"])["status"], "JUNK")
            self.assertEqual(len(tasks.tasks), 1)
            self.assertIs(tasks.tasks[0].func, api.order_push.notify_order_cancelled)
            self.assertEqual(tasks.tasks[0].args[0], order["id"])
            self.assertCountEqual(tasks.tasks[0].args[1], ["worker-1", "worker-2"])
            api.patch_order_atomically(order["id"], {"status": "JUNK"},
                                       actor=logist, integration=False, background_tasks=tasks)
            self.assertEqual(len(tasks.tasks), 1)

    def test_terminal_order_cannot_be_cancelled(self) -> None:
        order = api.normalize_external_order(
            sample_payload(source="manual"),
            created_by="client-1",
            created_by_role="client",
        )
        order["status"] = "CONVERTED"

        with self.assertRaises(HTTPException) as caught:
            api.validate_order_patch(
                order,
                {"status": "JUNK"},
                actor={"sub": "client-1", "role": "client"},
                integration=False,
            )

        self.assertEqual(caught.exception.status_code, 409)

    def test_placeholder_integration_token_fails_closed(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as caught:
                api.check_token(None)

        self.assertEqual(caught.exception.status_code, 503)
        self.assertTrue(api.is_placeholder("admin"))
        self.assertTrue(api.is_placeholder("password"))

    def test_jwt_requires_strong_secret_and_validates_algorithm(self) -> None:
        with patch.dict(
            os.environ,
            {"GPM_APP_JWT_SECRET": "x" * 32},
            clear=False,
        ):
            token = api.create_access_token(
                "account-1",
                "client-1",
                "client",
                "session-1",
                1,
                datetime.now(timezone.utc) + timedelta(hours=12),
            )
            payload = api.decode_access_token(token)

        self.assertEqual(payload["sub"], "account-1")
        self.assertEqual(payload["username"], "client-1")
        self.assertEqual(payload["role"], "client")

        header_part, payload_part, _ = token.split(".")
        invalid_header = api.b64url_encode(
            json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8")
        )
        signing_input = f"{invalid_header}.{payload_part}"
        with patch.dict(
            os.environ,
            {"GPM_APP_JWT_SECRET": "x" * 32},
            clear=False,
        ):
            forged_token = f"{signing_input}.{api.jwt_sign(signing_input)}"
            with self.assertRaises(HTTPException) as caught:
                api.decode_access_token(forged_token)

        self.assertEqual(caught.exception.status_code, 401)

    def test_sqlite_health_check_executes_query(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                api.init_db()
                self.assertEqual(api.check_database_health(), "sqlite")

    def test_sqlite_publish_and_patch_are_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                incoming = api.normalize_external_order(sample_payload())
                saved = api.persist_published_order(incoming, actor=None)
                updated = api.patch_order_atomically(
                    saved["id"],
                    {"status": "PROCESSED"},
                    actor=None,
                    integration=True,
                )

                self.assertEqual(updated["status"], "PROCESSED")
                self.assertEqual(api.get_order(saved["id"])["status"], "PROCESSED")

    def test_logist_can_close_recruitment_with_partially_filled_order(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                incoming = api.normalize_external_order(sample_payload())
                incoming["logist_account_id"] = "logist-1"
                saved = api.persist_published_order(incoming, actor=None)
                published = api.patch_order_atomically(
                    saved["id"],
                    {
                        "status": "PROCESSED",
                        "assigned_worker_ids": ["worker-1"],
                        "applications": [
                            {
                                "id": "approved-1",
                                "worker_id": "worker-1",
                                "status": "APPROVED",
                            },
                            {
                                "id": "pending-2",
                                "worker_id": "worker-2",
                                "status": "PENDING",
                            },
                        ],
                    },
                    actor=None,
                    integration=True,
                )
                self.assertEqual(published["workers_count"], 2)

                closed = api.patch_order_atomically(
                    saved["id"],
                    {"status": "IN_PROCESS"},
                    actor={
                        "sub": "logist-1",
                        "role": "logist",
                        "username": "synthetic-logist",
                    },
                    integration=False,
                )

                self.assertEqual(closed["status"], "IN_PROCESS")
                self.assertEqual(closed["assigned_worker_ids"], ["worker-1"])
                applications = {item["id"]: item for item in closed["applications"]}
                self.assertEqual(applications["approved-1"]["status"], "APPROVED")
                self.assertEqual(applications["pending-2"]["status"], "REJECTED")
                self.assertEqual(
                    applications["pending-2"]["decision_reason"],
                    "recruitment_closed",
                )
                self.assertEqual(closed["recruitment_closed_by"], "logist-1")
                self.assertTrue(closed["recruitment_closed_at"])
                worker = {"sub": "worker-1", "role": "worker"}
                visible_to_assigned = api.orders_for_user(
                    [closed],
                    worker,
                    profile={"cities": []},
                )
                self.assertEqual(len(visible_to_assigned), 1)
                self.assertTrue(visible_to_assigned[0]["is_assigned_to_worker"])
                with self.assertRaises(HTTPException) as caught:
                    api.patch_order_atomically(
                        closed["id"], {"status": "DONE_PENDING"},
                        actor=worker, integration=False,
                    )
                self.assertEqual(caught.exception.status_code, 403)

    def test_logist_cannot_close_recruitment_without_assigned_worker(self) -> None:
        order = api.normalize_external_order(sample_payload())
        order["status"] = "PROCESSED"
        order["logist_account_id"] = "logist-1"

        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                api.persist_published_order(order, actor=None)
                with self.assertRaises(HTTPException) as caught:
                    api.patch_order_atomically(
                        order["id"],
                        {"status": "IN_PROCESS"},
                        actor={"sub": "logist-1", "role": "logist"},
                        integration=False,
                    )

        self.assertEqual(caught.exception.status_code, 409)

    def test_crm_order_has_one_chat_with_external_number_title(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                payload = sample_payload()
                payload["order_data"]["order_number"] = "001/26"
                order = api.normalize_external_order(payload)
                order["status"] = "IN_PROCESS"
                order["logist_account_id"] = "logist-1"
                order["assigned_worker_ids"] = ["worker-1"]
                api.persist_published_order(order, actor=None)
                with api.db_connection() as connection:
                    api._ensure_chat_thread_in_connection(
                        connection, order, "clientLogist"
                    )
                    api._ensure_chat_thread_in_connection(
                        connection, order, "clientWorker"
                    )
                    api._ensure_chat_thread_in_connection(connection, order, "support")

                worker = {"sub": "worker-1", "role": "worker"}
                logist = {"sub": "logist-1", "role": "logist"}
                worker_threads = api.list_account_chat_threads(worker)
                logist_threads = api.list_account_chat_threads(logist)

                self.assertEqual(len(worker_threads), 1)
                self.assertEqual(len(logist_threads), 1)
                self.assertEqual(worker_threads[0]["id"], logist_threads[0]["id"])
                self.assertEqual(worker_threads[0]["type"], "workerLogist")
                self.assertEqual(worker_threads[0]["title"], "Заявка № 001/26")
                with self.assertRaises(HTTPException) as caught:
                    api.get_account_chat_messages("chat-001/26-clientWorker", worker)
                self.assertEqual(caught.exception.status_code, 404)

    def _assert_support_lifecycle(self, thread_id, requester, logist) -> None:
        api.get_account_chat_messages(thread_id, logist)
        api.send_account_chat_message(thread_id, "На месте", requester)
        listing = api.list_account_chat_threads(logist)[0]
        self.assertFalse(listing["requires_logist_attention"])
        self.assertFalse(listing["support_requested"])
        self.assertEqual(listing["unread_count"], 1)

        self.assertEqual(api.request_chat_support(thread_id, requester), thread_id)
        api.set_chat_attention(thread_id, requester, requires_attention=True)
        self.assertTrue(api.list_account_chat_threads(logist)[0]["support_requested"])
        thread, messages = api.get_account_chat_messages(thread_id, logist)
        self.assertTrue(thread["support_requested"])
        self.assertEqual(thread["subtitle"], "На месте")
        self.assertEqual(sum(m["is_system"] and "помощь" in m["text"] for m in messages), 1)
        self.assertEqual(api.list_account_chat_threads(logist)[0]["unread_count"], 0)

        api.send_account_chat_message(thread_id, "Уточняю", logist)
        self.assertTrue(api.list_account_chat_threads(logist)[0]["support_requested"])
        with self.assertRaises(HTTPException) as denied:
            api.set_chat_attention(thread_id, requester, requires_attention=False)
        self.assertEqual(denied.exception.status_code, 403)
        api.set_chat_attention(thread_id, logist, requires_attention=False)
        api.send_account_chat_message(thread_id, "Спасибо", requester)
        self.assertFalse(api.list_account_chat_threads(logist)[0]["support_requested"])

    def test_only_explicit_help_marks_a_chat(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(os.environ, {
            "GPM_APP_SQLITE_DB_FILE": os.path.join(temp_dir, "chat.sqlite3"),
            "GPM_APP_JWT_SECRET": "x" * 32,
        }, clear=True):
            api.init_db()
            worker = {"role": "worker", "sub": self._create_actor_account("worker", username="help-worker")}
            logist = {"role": "logist", "sub": self._create_actor_account("logist", username="help-logist")}
            order = api.normalize_external_order(sample_payload())
            order.update({
                "status": "IN_PROCESS",
                "logist_account_id": logist["sub"],
                "assigned_worker_ids": [worker["sub"]],
            })
            api.save_order(order)
            thread_id = api.list_account_chat_threads(worker)[0]["id"]
            with api.db_connection() as connection:
                connection.execute(
                    f"UPDATE {api.CHAT_THREADS_TABLE_NAME} SET requires_attention = 1 WHERE thread_id = ?",
                    (thread_id,),
                )
            legacy = api.list_account_chat_threads(logist)[0]
            self.assertTrue(legacy["requires_logist_attention"])
            self.assertFalse(legacy["support_requested"])
            api.set_chat_attention(thread_id, logist, requires_attention=False)
            with self.assertRaises(HTTPException) as denied:
                api.request_chat_support(thread_id, {"sub": "other", "role": "worker"})
            self.assertEqual(denied.exception.status_code, 404)
            self._assert_support_lifecycle(thread_id, worker, logist)
            with api.db_connection() as connection:
                connection.execute(
                    f"UPDATE {api.CHAT_THREADS_TABLE_NAME} SET is_archived = 1 WHERE thread_id = ?",
                    (thread_id,),
                )
            with self.assertRaises(HTTPException) as archived:
                api.request_chat_support(thread_id, worker)
            self.assertEqual(archived.exception.status_code, 409)

    def test_actor_supplied_order_number_is_ignored_and_replaced(self) -> None:
        # An actor (client/logist app) create must never keep a
        # caller-supplied order_number/external_order_id, even if one was
        # sent — this is the loophole a stale pre-09-11 Android build used
        # to slip a legacy-format id (`APP-260918-113134028`) into
        # production. Two submissions of the very same payload must now
        # produce two distinct, server-generated ids instead of a 409.
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                payload = sample_payload(source="manual")
                payload["order_data"]["order_number"] = "APP-260918-113134028"
                incoming = api.normalize_external_order(
                    payload,
                    created_by="client-1",
                    created_by_role="client",
                )
                actor = {"sub": "client-1", "role": "client"}
                first_saved = api.persist_published_order(incoming, actor=actor)
                second_saved = api.persist_published_order(incoming, actor=actor)

        for saved in (first_saved, second_saved):
            self.assertNotEqual(saved["external_order_id"], "APP-260918-113134028")
            self.assertEqual(
                saved["title"], f"Заявка № {saved['external_order_id']}"
            )
        self.assertNotEqual(
            first_saved["external_order_id"], second_saved["external_order_id"]
        )

    def test_actor_without_code_falls_back_to_legacy_sequential_number(self) -> None:
        # "client-1" isn't a real registered account, so it has no actor
        # code — persist_published_order must fall back to the legacy
        # global APP-NNNNNN counter rather than crash or misbehave.
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                payload = sample_payload(source="manual")
                del payload["order_data"]["order_number"]
                actor = {"sub": "client-1", "role": "client"}

                def create_one() -> dict:
                    order = api.normalize_external_order(
                        payload,
                        created_by="client-1",
                        created_by_role="client",
                        require_order_number=False,
                    )
                    self.assertEqual(order["external_order_id"], "")
                    return api.persist_published_order(order, actor=actor)

                first_saved = create_one()
                second_saved = create_one()

        self.assertRegex(first_saved["external_order_id"], r"^APP-\d{6}$")
        self.assertRegex(second_saved["external_order_id"], r"^APP-\d{6}$")
        self.assertNotEqual(
            first_saved["external_order_id"], second_saved["external_order_id"]
        )

    def test_crm_create_without_order_number_still_rejected(self) -> None:
        payload = sample_payload(source="external")
        del payload["order_data"]["order_number"]
        with self.assertRaises(ValueError):
            api.normalize_external_order(payload)

    def _create_actor_account(self, role: str, *, username: str) -> str:
        """Test helper: redeem a fresh invitation and return the new account_id."""
        invitation = api.create_account_invitation(username, role, created_by="ci")
        account = api.redeem_account_invitation(
            invitation["token"],
            "Strong synthetic password 42!",
            expected_role=role,
        )
        return account["account_id"]

    def test_actor_code_assigned_on_invitation_redemption(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                client_1 = self._create_actor_account("client", username="client-one")
                logist_1 = self._create_actor_account("logist", username="logist-one")
                client_2 = self._create_actor_account("client", username="client-two")

                with api.db_connection() as connection:
                    self.assertEqual(api.get_actor_code(connection, client_1), 1)
                    self.assertEqual(api.get_actor_code(connection, logist_1), 1)
                    self.assertEqual(api.get_actor_code(connection, client_2), 2)

    def test_actor_daily_order_number_format_and_increment(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                account_id = self._create_actor_account("client", username="daily-client")
                actor = {"sub": account_id, "role": "client"}

                def create_one() -> dict:
                    payload = sample_payload(source="manual")
                    del payload["order_data"]["order_number"]
                    order = api.normalize_external_order(
                        payload,
                        created_by=account_id,
                        created_by_role="client",
                        require_order_number=False,
                    )
                    return api.persist_published_order(order, actor=actor)

                with _frozen_moscow_datetime(2026, 9, 18, 12, 0):
                    first_saved = create_one()
                    second_saved = create_one()

        self.assertEqual(first_saved["external_order_id"], "C1-180926-1")
        self.assertEqual(second_saved["external_order_id"], "C1-180926-2")
        self.assertEqual(first_saved["title"], "Заявка № C1-180926-1")
        self.assertEqual(second_saved["title"], "Заявка № C1-180926-2")

    def test_existing_actor_order_with_blank_number_title_is_repaired_on_read(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                },
                clear=False,
            ):
                order = api.normalize_external_order(sample_payload(source="manual"))
                order.update(
                    {
                        "id": "C1-021026-1",
                        "external_order_id": "C1-021026-1",
                        "title": "Заявка № ",
                    }
                )
                api.save_order(order)

                loaded = api.get_order("C1-021026-1")
                listed = api.list_orders()

        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["title"], "Заявка № C1-021026-1")
        self.assertEqual(listed[0]["title"], "Заявка № C1-021026-1")

    def test_actor_daily_order_number_resets_next_day(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                account_id = self._create_actor_account("logist", username="reset-logist")
                actor = {"sub": account_id, "role": "logist"}

                def create_one() -> dict:
                    payload = sample_payload(source="manual")
                    del payload["order_data"]["order_number"]
                    order = api.normalize_external_order(
                        payload,
                        created_by=account_id,
                        created_by_role="logist",
                        require_order_number=False,
                    )
                    return api.persist_published_order(order, actor=actor)

                with _frozen_moscow_datetime(2026, 9, 18, 12, 0):
                    day_one = create_one()
                with _frozen_moscow_datetime(2026, 9, 19, 12, 0):
                    day_two = create_one()

        self.assertEqual(day_one["external_order_id"], "L1-180926-1")
        self.assertEqual(day_two["external_order_id"], "L1-190926-1")

    def test_actor_daily_order_number_isolated_per_actor(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                account_a = self._create_actor_account("client", username="isolated-a")
                account_b = self._create_actor_account("client", username="isolated-b")

                def create_one(account_id: str) -> dict:
                    payload = sample_payload(source="manual")
                    del payload["order_data"]["order_number"]
                    order = api.normalize_external_order(
                        payload,
                        created_by=account_id,
                        created_by_role="client",
                        require_order_number=False,
                    )
                    actor = {"sub": account_id, "role": "client"}
                    return api.persist_published_order(order, actor=actor)

                with _frozen_moscow_datetime(2026, 9, 18, 12, 0):
                    saved_a = create_one(account_a)
                    saved_b = create_one(account_b)

        self.assertEqual(saved_a["external_order_id"], "C1-180926-1")
        self.assertEqual(saved_b["external_order_id"], "C2-180926-1")

    def test_client_confirms_assigned_worker_attendance_from_one_minute_challenge(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                client_id = self._create_actor_account("client", username="attendance-client")
                worker_id = self._create_actor_account("worker", username="attendance-worker")
                client = {"sub": client_id, "role": "client", "username": "attendance-client"}
                worker = {"sub": worker_id, "role": "worker", "username": "attendance-worker"}

                payload = sample_payload(source="manual")
                del payload["order_data"]["order_number"]
                incoming = api.normalize_external_order(
                    payload,
                    created_by=client_id,
                    created_by_role="client",
                    require_order_number=False,
                )
                order = api.persist_published_order(incoming, actor=client)
                order["status"] = "IN_PROCESS"
                order["assigned_worker_ids"] = [worker_id]
                order["scheduled_at"] = api.serialize_datetime(api.utc_now())
                api.save_order(order)

                challenge = api.create_attendance_challenge(
                    order["id"],
                    worker,
                    public_api_url="https://app-api.example.test",
                )
                created_at = api.utc_now()
                expires_at = datetime.fromisoformat(challenge["expires_at"])
                self.assertLessEqual(
                    abs((expires_at - created_at).total_seconds() - 60),
                    2,
                )
                self.assertEqual(challenge["action"], "check_in")
                self.assertEqual(challenge["verifier_mode"], "authenticated_client")
                token = challenge["confirmation_url"].rsplit("/", 1)[-1]

                with patch.object(api, "utc_now", return_value=expires_at):
                    with self.assertRaises(HTTPException) as expired:
                        api.preview_attendance_for_client(client, token=token)
                self.assertEqual(expired.exception.status_code, 410)

                replacement = api.create_attendance_challenge(
                    order["id"],
                    worker,
                    public_api_url="https://app-api.example.test",
                )
                self.assertNotEqual(
                    replacement["confirmation_url"], challenge["confirmation_url"]
                )
                self.assertNotEqual(replacement["request_code"], challenge["request_code"])
                with self.assertRaises(HTTPException) as superseded:
                    api.preview_attendance_for_client(client, token=token)
                self.assertEqual(superseded.exception.status_code, 410)
                challenge = replacement
                token = challenge["confirmation_url"].rsplit("/", 1)[-1]

                preview = api.preview_attendance_for_client(client, token=token)
                self.assertEqual(preview["worker_name"], "attendance-worker")
                self.assertEqual(preview["action"], "check_in")

                attendance = api.confirm_attendance_by_client(client, token=token)
                listed = api.list_order_attendance(order["id"], client)

                self.assertEqual(attendance["status"], "checked_in")
                self.assertEqual(listed["attendance"][0]["status"], "checked_in")
                with self.assertRaises(HTTPException) as reused:
                    api.confirm_attendance_by_client(client, token=token)
                self.assertEqual(reused.exception.status_code, 409)

                checkout_challenge = api.create_attendance_challenge(
                    order["id"],
                    worker,
                    public_api_url="https://app-api.example.test",
                )
                checkout_token = checkout_challenge["confirmation_url"].rsplit("/", 1)[-1]
                completed = api.confirm_attendance_by_client(
                    client, token=checkout_token
                )
                self.assertEqual(checkout_challenge["action"], "check_out")
                self.assertEqual(completed["status"], "completed")
                self.assertIsNotNone(completed["duration_minutes"])

    def test_logist_order_requires_guest_confirmation_code_completed_by_worker(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                logist_id = self._create_actor_account("logist", username="attendance-logist")
                worker_id = self._create_actor_account("worker", username="guest-worker")
                logist = {"sub": logist_id, "role": "logist", "username": "attendance-logist"}
                worker = {"sub": worker_id, "role": "worker", "username": "guest-worker"}

                payload = sample_payload(source="manual")
                del payload["order_data"]["order_number"]
                incoming = api.normalize_external_order(
                    payload,
                    created_by=logist_id,
                    created_by_role="logist",
                    require_order_number=False,
                )
                order = api.persist_published_order(incoming, actor=logist)
                order["status"] = "IN_PROCESS"
                order["assigned_worker_ids"] = [worker_id]
                order["scheduled_at"] = api.serialize_datetime(api.utc_now())
                api.save_order(order)

                challenge = api.create_attendance_challenge(
                    order["id"],
                    worker,
                    public_api_url="https://app-api.example.test",
                )
                token = challenge["confirmation_url"].rsplit("/", 1)[-1]
                self.assertEqual(challenge["verifier_mode"], "guest_code")
                context = api.public_attendance_confirmation_context(token=token)
                self.assertEqual(context["worker_name"], "guest-worker")

                with self.assertRaises(HTTPException) as wrong_mode:
                    api.confirm_attendance_by_client(
                        {"sub": "some-client", "role": "client"}, token=token
                    )
                self.assertEqual(wrong_mode.exception.status_code, 409)

                guest_confirmation = api.guest_confirm_attendance(token=token)
                self.assertRegex(guest_confirmation["completion_code"], r"^\d{6}$")
                pending = api.list_order_attendance(order["id"], logist)
                self.assertEqual(pending["attendance"][0]["status"], "not_started")

                attendance = api.complete_guest_attendance_by_worker(
                    worker, guest_confirmation["completion_code"]
                )
                self.assertEqual(attendance["status"], "checked_in")
                self.assertEqual(
                    attendance["check_in_confirmed_by"], "guest:on-site"
                )

    def test_actor_code_backfill_orders_by_created_at(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                accounts = []
                with api.db_connection() as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    for index, created_at in enumerate(
                        ["2026-03-03", "2026-01-01", "2026-02-02"]
                    ):
                        account_id = f"backfill-client-{index}"
                        connection.execute(
                            f"""
                            INSERT INTO {api.ACCOUNTS_TABLE_NAME}(
                                account_id, username, username_normalized,
                                password_hash, role, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                account_id,
                                account_id,
                                account_id,
                                "x",
                                "client",
                                created_at,
                                created_at,
                            ),
                        )
                        accounts.append((account_id, created_at))

                from app import backfill_actor_codes as backfill

                backfill.backfill_actor_codes()

                with api.db_connection() as connection:
                    codes = {
                        account_id: api.get_actor_code(connection, account_id)
                        for account_id, _ in accounts
                    }

        self.assertEqual(codes["backfill-client-1"], 1)  # 2026-01-01, earliest
        self.assertEqual(codes["backfill-client-2"], 2)  # 2026-02-02
        self.assertEqual(codes["backfill-client-0"], 3)  # 2026-03-03, latest

    def test_actor_code_backfill_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "orders.sqlite3")
            with patch.dict(
                os.environ,
                {
                    "GPM_APP_SQLITE_DB_FILE": db_path,
                    "GPM_APP_DATABASE_URL": "",
                    "DATABASE_URL": "",
                    "GPM_APP_JWT_SECRET": "x" * 32,
                },
                clear=False,
            ):
                api.init_db()
                account_id = self._create_actor_account("client", username="idempotent-client")

                from app import backfill_actor_codes as backfill

                first_run = backfill.backfill_actor_codes()
                second_run = backfill.backfill_actor_codes()

                with api.db_connection() as connection:
                    code = api.get_actor_code(connection, account_id)

        self.assertEqual(code, 1)
        self.assertEqual(second_run, {"client": 0, "logist": 0})
        self.assertIsInstance(first_run, dict)

    def test_worker_verification_submission_review_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "verifications.sqlite3")
            upload_dir = os.path.join(temp_dir, "private-uploads")
            environment = {
                "GPM_APP_SQLITE_DB_FILE": db_path,
                "GPM_APP_PRIVATE_UPLOAD_DIR": upload_dir,
                "GPM_APP_DATABASE_URL": "",
                "DATABASE_URL": "",
                "GPM_APP_WORKER_USERNAME": "verification-worker",
                "GPM_APP_WORKER_PASSWORD": "strong-worker-password",
                "GPM_APP_LOGIST_USERNAME": "verification-logist",
                "GPM_APP_LOGIST_PASSWORD": "strong-logist-password",
                "GPM_APP_JWT_SECRET": "x" * 32,
            }
            with patch.dict(os.environ, environment, clear=True):
                api.init_db()
                worker = api.current_user(
                    "Bearer "
                    + api.check_app_credentials(
                        "verification-worker", "strong-worker-password"
                    )["access_token"]
                )
                logist = api.current_user(
                    "Bearer "
                    + api.check_app_credentials(
                        "verification-logist", "strong-logist-password"
                    )["access_token"]
                )
                reviewer_device = {"session_id": logist["sid"], "logist_id": logist["sub"]}
                self.assertFalse(api.order_push._active_verification_logist_session(reviewer_device))
                with api.db_connection() as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    api.crm_logist_ids.grant(connection, logist["sub"], assigned_by="test")
                self.assertTrue(api.order_push._active_verification_logist_session(reviewer_device))
                api.update_account_profile(
                    worker,
                    {
                        "display_name": "Синтетический Исполнитель",
                        "phone": "+70000000000",
                        "date_birth": "01.01.1990",
                        "cities": ["Москва"],
                        "payout_method": "card",
                        "card_last4": "1234",
                    },
                )
                jpeg = b"\xff\xd8\xffsynthetic-passport-image"
                submission = api.submit_worker_verification(
                    worker,
                    "identity",
                    {
                        "data": {
                            "full_name": "Синтетический Исполнитель",
                            "passport_series": "0000",
                            "passport_number": "000000",
                            "issued_at": "01.01.2020",
                            "department_code": "000-000",
                            "issued_by": "Синтетическое подразделение",
                        },
                        "attachment": {
                            "filename": "passport.jpg",
                            "media_type": "image/jpeg",
                            "base64": base64.b64encode(jpeg).decode("ascii"),
                        },
                    },
                )

                self.assertEqual(submission["status"], "pending")
                self.assertTrue(api.order_push._pending_identity(submission["submission_id"]))
                self.assertNotIn("data", submission)
                self.assertNotIn("attachment_path", submission)
                self.assertEqual(
                    api.get_account_profile(worker)["identity_status"], "pending"
                )
                queue = api.list_worker_verifications(logist)
                self.assertEqual(len(queue), 1)
                self.assertEqual(
                    queue[0]["data"]["passport_number"], "000000"
                )
                path, media_type, filename = api.worker_verification_attachment(
                    logist, submission["submission_id"]
                )
                self.assertEqual(path.read_bytes(), jpeg)
                self.assertEqual(media_type, "image/jpeg")
                self.assertEqual(filename, "passport.jpg")

                api.review_worker_verification(
                    logist,
                    submission["submission_id"],
                    {"status": "verified"},
                )
                self.assertEqual(
                    api.get_account_profile(worker)["identity_status"], "verified"
                )
                self.assertEqual(api.list_worker_verifications(logist), [])
                self.assertFalse(api.order_push._pending_identity(submission["submission_id"]))

                api.update_account_profile(
                    worker, {"display_name": "Исполнитель После Изменения"}
                )
                profile = api.get_account_profile(worker)
                self.assertEqual(profile["identity_status"], "rejected")
                self.assertIn(
                    "Подайте паспорт повторно",
                    profile["identity_rejection_reason"],
                )

                npd = api.submit_worker_verification(
                    worker,
                    "npd",
                    {"data": {"inn": "000000000000"}},
                )
                self.assertEqual(npd["status"], "pending")
                self.assertFalse(npd["has_attachment"])
                self.assertFalse(api.order_push._pending_identity(npd["submission_id"]))
                with self.assertRaises(HTTPException) as caught:
                    api.list_worker_verifications(worker)
                self.assertEqual(caught.exception.status_code, 403)

    def test_role_workspaces_are_server_backed_and_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "workspaces.sqlite3")
            environment = {
                "GPM_APP_SQLITE_DB_FILE": db_path,
                "GPM_APP_DATABASE_URL": "",
                "DATABASE_URL": "",
                "GPM_APP_CLIENT_USERNAME": "workspace-client",
                "GPM_APP_CLIENT_PASSWORD": "strong-client-password",
                "GPM_APP_WORKER_USERNAME": "workspace-worker",
                "GPM_APP_WORKER_PASSWORD": "strong-worker-password",
                "GPM_APP_LOGIST_USERNAME": "workspace-logist",
                "GPM_APP_LOGIST_PASSWORD": "strong-logist-password",
                "GPM_APP_JWT_SECRET": "x" * 32,
            }
            with patch.dict(os.environ, environment, clear=True):
                api.init_db()
                client = api.current_user(
                    "Bearer "
                    + api.check_app_credentials(
                        "workspace-client", "strong-client-password"
                    )["access_token"]
                )
                worker = api.current_user(
                    "Bearer "
                    + api.check_app_credentials(
                        "workspace-worker", "strong-worker-password"
                    )["access_token"]
                )
                logist = api.current_user(
                    "Bearer "
                    + api.check_app_credentials(
                        "workspace-logist", "strong-logist-password"
                    )["access_token"]
                )

                profile = api.update_account_profile(
                    worker,
                    {
                        "display_name": "Тестовый исполнитель",
                        "phone": "+70000000000",
                        "date_birth": "01.01.1990",
                        "cities": ["Москва"],
                        "payout_method": "card",
                        "card_last4": "1234",
                    },
                )
                self.assertEqual(profile["display_name"], "Тестовый исполнитель")
                self.assertEqual(profile["profile_completion"], 100)
                self.assertNotEqual(
                    api.get_account_profile(client)["display_name"],
                    profile["display_name"],
                )
                api.update_account_profile(
                    logist,
                    {
                        "display_name": "Тестовый логист",
                        "phone": "+7 900 111-22-33",
                        "email": "logist@example.test",
                        "cities": ["Москва"],
                    },
                )
                self.assertEqual(
                    api.resolve_active_logist_account_id("8 (900) 111-22-33"),
                    logist["sub"],
                )

                payload = sample_payload(source="manual")
                payload["city"] = "Москва"
                payload["order_data"]["loaders"]["loader_count"] = 1
                payload["order_data"]["price_per_hour"] = 700
                order = api.persist_published_order(
                    api.normalize_external_order(
                        payload,
                        created_by=client["sub"],
                        created_by_role="client",
                    ),
                    actor=client,
                )
                order = api.patch_order_atomically(
                    order["id"],
                    {"status": "PROCESSED"},
                    actor=client,
                    integration=False,
                )
                outside_payload = sample_payload(source="manual")
                outside_payload["city"] = "Санкт-Петербург"
                outside_payload["order_data"]["order_number"] = "ORDER-SPB"
                outside = api.persist_published_order(
                    api.normalize_external_order(
                        outside_payload,
                        created_by=client["sub"],
                        created_by_role="client",
                    ),
                    actor=client,
                )
                api.patch_order_atomically(
                    outside["id"],
                    {"status": "PROCESSED"},
                    actor=client,
                    integration=False,
                )
                with self.assertRaises(HTTPException) as caught:
                    api.apply_to_order_atomically(outside["id"], worker)
                self.assertEqual(caught.exception.status_code, 403)
                application = api.apply_to_order_atomically(order["id"], worker)
                api.decide_order_application_atomically(
                    order["id"],
                    application["id"],
                    "APPROVED",
                    client,
                )

                worker_order = api.orders_for_user(
                    api.list_orders(),
                    worker,
                    profile=api.get_account_profile(worker),
                )[0]
                self.assertTrue(worker_order["is_assigned_to_worker"])
                self.assertEqual(worker_order["worker_application_status"], "APPROVED")
                self.assertIn("address", worker_order)
                self.assertEqual(
                    api.account_dashboard(worker)["summary"]["active_orders"], 1
                )

                worker_threads = api.list_account_chat_threads(worker)
                client_threads = api.list_account_chat_threads(client)
                self.assertEqual(len(worker_threads), 1)
                self.assertEqual(len(client_threads), 1)
                self.assertEqual(
                    api.account_dashboard(logist)["summary"]["total_orders"], 0
                )
                worker_client_thread = next(
                    thread
                    for thread in worker_threads
                    if thread["type"] == "clientWorker"
                )
                api.send_account_chat_message(
                    worker_client_thread["id"], "Выхожу на заказ", worker
                )
                logist_threads = api.list_account_chat_threads(logist)
                self.assertFalse(
                    any(
                        thread["order_id"] == order["id"]
                        for thread in logist_threads
                    )
                )
                client_threads = api.list_account_chat_threads(client)
                self.assertFalse(
                    next(
                        thread
                        for thread in client_threads
                        if thread["id"] == worker_client_thread["id"]
                    )["requires_logist_attention"]
                )

                worker_order = api.order_for_user(api.get_order(order["id"]), worker)
                revision = worker_order["worker_assignment_confirmation"]["revision"]
                api.decide_worker_assignment_atomically(order["id"], worker, revision, True)
                start = api.parse_db_datetime(worker_order["scheduled_at"])
                with patch.object(api, "utc_now", return_value=start):
                    challenge = api.create_attendance_challenge(order["id"], worker, public_api_url="https://api.example.test")
                    api.confirm_attendance_by_client(client, token=challenge["confirmation_url"].rsplit("/", 1)[1])
                    challenge = api.create_attendance_challenge(order["id"], worker, public_api_url="https://api.example.test")
                    api.confirm_attendance_by_client(client, token=challenge["confirmation_url"].rsplit("/", 1)[1])
                api.review_order_worker_atomically(
                    order["id"], worker["sub"], "success", client,
                )
                api.patch_order_atomically(
                    order["id"],
                    {"status": "CONVERTED"},
                    actor=client,
                    integration=False,
                )
                finance = api.account_finance(worker)
                self.assertEqual(finance["available"], 2800)
                self.assertEqual(len(finance["transactions"]), 1)


class OrderAmountTests(unittest.TestCase):
    def test_completed_order_accruals_match_finance_and_follow_role_scope(self):
        order = {
            "id": "test-order",
            "status": "CONVERTED",
            "hours": 4,
            "min_time": 4,
            "workers_count": 2,
            "price_per_hour": 650,
            "assigned_worker_ids": ["short", "long"],
            "worker_hours": {"short": 1, "long": 5, "removed": 9},
        }
        amounts = {"short": 2600, "long": 3250}
        logist = api.order_for_user(order, {"role": "logist", "sub": "logist"})
        self.assertEqual(logist["worker_accruals"], amounts)
        self.assertEqual(sum(logist["worker_accruals"].values()), 5850)
        with patch.object(api, "list_orders", return_value=[order]), patch.object(
            api, "get_account_profile", return_value={}
        ):
            for worker_id, amount in amounts.items():
                worker = {"role": "worker", "sub": worker_id}
                visible = api.order_for_user(order, worker)
                self.assertEqual(visible["worker_accrual"], amount)
                self.assertEqual(api.account_finance(worker)["available"], amount)
                self.assertNotIn("worker_accruals", visible)
        for actor in ({"role": "client"}, {"role": "worker", "sub": "removed"}):
            visible = api.order_for_user(order, actor)
            self.assertNotIn("worker_accruals", visible)
            self.assertNotIn("worker_accrual", visible)
        for actor in ({"role": "logist"}, {"role": "worker", "sub": "long"}):
            visible = api.order_for_user({**order, "status": "DONE_PENDING"}, actor)
            self.assertNotIn("worker_accruals", visible)
            self.assertNotIn("worker_accrual", visible)

    def test_shift_rate_is_paid_once_per_worker_regardless_of_hours(self):
        order = {
            "work_mode": "shift",
            "price_per_hour": 5000,
            "hours": 8,
            "min_time": 4,
            "workers_count": 2,
            "worker_hours": {"worker-1": 10},
        }
        self.assertEqual(api._order_amount(order), 5000)
        self.assertEqual(api._order_amount(order, "worker-1"), 5000)

    def test_uses_performer_rate_not_client_price(self):
        order = {
            "hours": 4,
            "price_per_hour": 500,
            "individual_price": 9000,
            "legal_price": 12000,
        }
        # individual_price / legal_price are what the client pays GPM and must
        # never be reported as the worker's accrual.
        self.assertEqual(api._order_amount(order), 2000)

    def test_guarantees_minimum_payable_time(self):
        order = {
            "hours": 1,
            "min_time": 4,
            "price_per_hour": 1100,
        }
        self.assertEqual(api._order_amount(order), 4400)

    def test_uses_client_order_budget_when_performer_rate_is_missing(self):
        order = {
            "hours": 4,
            "min_time": 4,
            "workers_count": 1,
            "individual_price": 4400,
        }
        self.assertEqual(api._order_amount(order), 4400)

    def test_shares_total_order_budget_between_worker_slots(self):
        order = {
            "hours": 4,
            "min_time": 4,
            "workers_count": 2,
            "legal_price": 8800,
        }
        self.assertEqual(api._order_amount(order), 4400)

    def test_falls_back_through_rate_fields(self):
        self.assertEqual(
            api._order_amount({"hours": 3, "price_state": 400}), 1200
        )
        self.assertEqual(
            api._order_amount({"hours": 2, "price_regular": 350}), 700
        )

    def test_missing_rate_yields_zero(self):
        self.assertEqual(api._order_amount({"hours": 4}), 0)


if __name__ == "__main__":
    unittest.main()
