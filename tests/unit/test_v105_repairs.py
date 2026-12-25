"""Regression coverage for v1.0.5 API-key RLS, outbox handoff, readiness, and version wiring."""

import asyncio
import unittest
import sys
from types import ModuleType
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.health import router as health_router
from app.modules.rate_limiting.api_key_limits import _default_db_api_key_limit_lookup
from app.modules.rate_limiting.limiter import RateLimitMiddleware
from app.modules.webhooks.dispatcher import dispatch_pending_outbox_records, mark_delivery_outcome
from app.workers.queue import enqueue_webhook_delivery
from app.security.crypto import hash_token
from app.workers.arq_worker import WorkerSettings, dispatch_webhook_outbox_task


class _FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _FakeSession:
    def __init__(self, value=17):
        self.value = value
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, statement, params=None):
        self.calls.append((str(statement), params or {}))
        return _FakeResult(self.value)


class _FakePool:
    def __init__(self):
        self.jobs = []

    async def enqueue_job(self, function_name, *args, **kwargs):
        self.jobs.append((function_name, args, kwargs))
        return SimpleNamespace(job_id=kwargs.get("_job_id", "job"))


class _PingResource:
    def __init__(self, result=True):
        self.result = result

    async def ping(self):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class TestV105APIKeyRLSPolicy(unittest.TestCase):
    def test_default_lookup_sets_exact_transaction_local_hash_before_select(self):
        fake_session = _FakeSession(value=23)
        raw_key = "oz_live_sensitive_key_material"
        key_hash = hash_token(raw_key)

        fake_database = ModuleType("app.database.session")
        fake_database.AsyncSessionLocal = lambda: fake_session
        with patch.dict(sys.modules, {"app.database.session": fake_database}):
            result = asyncio.run(_default_db_api_key_limit_lookup(key_hash))

        self.assertEqual(result, 23)
        self.assertEqual(len(fake_session.calls), 2)
        set_config_sql, params = fake_session.calls[0]
        self.assertIn("app.api_key_lookup_hash", set_config_sql)
        self.assertEqual(params["key_hash"], key_hash)
        select_sql, select_params = fake_session.calls[1]
        self.assertIn("api_keys.rate_limit_per_minute", select_sql)
        self.assertNotIn(raw_key, set_config_sql + select_sql)
        self.assertNotIn(raw_key, str(params) + str(select_params))

    def test_middleware_fails_closed_when_key_limit_resolution_fails(self):
        async def resolver(_request):
            raise ConnectionError("database offline")

        app = FastAPI()
        app.state.redis_client = _PingResource()
        app.add_middleware(
            RateLimitMiddleware,
            enabled=True,
            limit_resolver=resolver,
            default_limit_per_minute=100,
        )

        @app.get("/api/v1/private-resource")
        async def private_resource():
            return {"ok": True}

        response = TestClient(app).get(
            "/api/v1/private-resource",
            headers={"X-API-Key": "oz_live_not_logged"},
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "API_KEY_RATE_LIMIT_UNAVAILABLE")


class TestV105OutboxDelivery(unittest.TestCase):
    def test_durable_dispatch_enqueues_ids_only_and_sets_lease(self):
        delivery = SimpleNamespace(
            id="delivery-1",
            organization_id="org-1",
            endpoint_id="endpoint-1",
            event_id="event-1",
            payload_json={"secret_payload": "not-for-queue"},
            attempts=0,
            max_attempts=5,
            status="pending",
            next_retry_at=None,
            lease_expires_at=None,
            delivered_at=None,
            last_status_code=None,
            last_error=None,
        )
        pool = _FakePool()
        result = asyncio.run(
            dispatch_pending_outbox_records(
                [delivery],
                {"endpoint-1": {"url": "https://hooks.example.test", "signing_secret": "whsec_private"}},
                pool,
            )
        )

        self.assertEqual(result[0]["status"], "enqueued")
        self.assertEqual(delivery.status, "enqueued")
        self.assertIsNotNone(delivery.lease_expires_at)
        self.assertEqual(pool.jobs[0][0], "deliver_webhook_task")
        self.assertEqual(pool.jobs[0][1], ("delivery-1", "org-1"))
        self.assertNotIn("whsec_private", str(pool.jobs))
        self.assertNotIn("secret_payload", str(pool.jobs))

    def test_each_durable_retry_gets_a_fresh_arq_job_id(self):
        pool = _FakePool()
        async def enqueue(token):
            return await enqueue_webhook_delivery(
                arq_pool=pool,
                endpoint_url=None,
                signing_secret=None,
                event_id="same-event",
                payload_bytes=None,
                endpoint_id="endpoint-1",
                delivery_id="delivery-1",
                organization_id="org-1",
                dispatch_token=token,
            )

        first = asyncio.run(enqueue("dispatch-1"))
        second = asyncio.run(enqueue("dispatch-2"))
        self.assertNotEqual(first["job_id"], second["job_id"])
        self.assertTrue(first["job_id"].startswith("webhook-delivery:delivery-1:"))
        self.assertEqual(pool.jobs[0][1], ("delivery-1", "org-1"))

    def test_queue_failure_does_not_consume_http_attempts(self):
        delivery = SimpleNamespace(
            id="delivery-2",
            organization_id="org-1",
            endpoint_id="endpoint-1",
            event_id="event-2",
            payload_json={},
            attempts=0,
            max_attempts=1,
            status="pending",
            next_retry_at=None,
            lease_expires_at=None,
            delivered_at=None,
            last_status_code=None,
            last_error=None,
        )

        class _BrokenPool:
            async def enqueue_job(self, *_args, **_kwargs):
                raise ConnectionError("queue offline")

        result = asyncio.run(
            dispatch_pending_outbox_records(
                [delivery],
                {"endpoint-1": {"url": "https://hooks.example.test", "signing_secret": "whsec_private"}},
                _BrokenPool(),
            )
        )
        self.assertEqual(result[0]["status"], "pending_retry")
        self.assertEqual(delivery.attempts, 0)
        self.assertIsNotNone(delivery.next_retry_at)
        self.assertIsNone(delivery.lease_expires_at)

    def test_http_outcome_counts_attempt_and_clears_lease(self):
        delivery = SimpleNamespace(
            attempts=0,
            max_attempts=2,
            status="delivering",
            next_retry_at=None,
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            delivered_at=None,
            last_status_code=None,
            last_error=None,
        )
        mark_delivery_outcome(delivery, success=True, status_code=204)
        self.assertEqual(delivery.status, "delivered")
        self.assertEqual(delivery.attempts, 1)
        self.assertIsNone(delivery.lease_expires_at)
        self.assertIsNone(delivery.next_retry_at)

    def test_worker_registration_declares_recovery_cron_target(self):
        from pathlib import Path

        self.assertIn(dispatch_webhook_outbox_task, WorkerSettings.functions)
        source = Path(__file__).resolve().parents[2] / "app/workers/arq_worker.py"
        worker_source = source.read_text()
        self.assertIn("arq_cron(dispatch_webhook_outbox_task, minute=None, run_at_startup=True)", worker_source)
        self.assertIn("cron_jobs = _OUTBOX_CRON_JOBS", worker_source)


class TestV105Readiness(unittest.TestCase):
    def test_ready_requires_both_redis_and_arq(self):
        app = FastAPI()
        app.include_router(health_router)
        app.state.redis_client = _PingResource(True)
        app.state.arq_pool = _PingResource(True)
        client = TestClient(app)
        self.assertEqual(client.get("/health/ready").status_code, 200)

        app.state.arq_pool = _PingResource(ConnectionError("offline"))
        response = client.get("/health/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "not_ready")
        self.assertEqual(response.json()["dependencies"]["arq"], "unavailable")

    def test_versioned_health_path_bypasses_rate_limit_resolver(self):
        calls = []

        async def resolver(_request):
            calls.append("resolver")
            raise AssertionError("health routes must not require the API-key resolver")

        app = FastAPI()
        app.include_router(health_router, prefix="/api/v1")
        app.state.redis_client = None
        app.add_middleware(
            RateLimitMiddleware,
            enabled=True,
            limit_resolver=resolver,
        )
        response = TestClient(app).get("/api/v1/health/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(calls, [])

    def test_readiness_fails_when_resources_are_missing(self):
        app = FastAPI()
        app.include_router(health_router)
        app.state.redis_client = None
        app.state.arq_pool = None
        response = TestClient(app).get("/health/ready")
        self.assertEqual(response.status_code, 503)


class TestV105MigrationAndVersion(unittest.TestCase):
    def test_migration_adds_lookup_policy_and_delivery_lease(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        migration = (root / "migrations/versions/0008_v105_rate_limit_and_outbox.py").read_text()
        model = (root / "app/modules/platform/models.py").read_text()
        self.assertIn("api_key_rate_limit_hash_lookup", migration)
        self.assertIn("app.api_key_lookup_hash", migration)
        self.assertIn("lease_expires_at", migration)
        self.assertIn("UPDATE webhook_deliveries", migration)
        self.assertIn("status IN ('enqueued', 'delivering')", migration)
        self.assertIn("lease_expires_at", model)

    def test_alembic_logger_sections_are_valid(self):
        from configparser import ConfigParser
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        parser = ConfigParser()
        parser.read(root / "alembic.ini")
        self.assertEqual(parser.get("logger_sqlalchemy", "qualname"), "sqlalchemy")
        self.assertEqual(parser.get("logger_alembic", "qualname"), "alembic")

    def test_version_is_unified(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        self.assertIn('APP_VERSION: str = "1.0.6"', (root / "app/config/settings.py").read_text())
        self.assertIn('version = "1.0.6"', (root / "pyproject.toml").read_text())
        self.assertIn("APP_VERSION=1.0.6", (root / ".env.example").read_text())


if __name__ == "__main__":
    unittest.main()
