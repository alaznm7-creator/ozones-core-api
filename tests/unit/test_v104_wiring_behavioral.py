"""Behavioral integration tests for Ozones Core API v1.0.4 wiring (Tasks 1-4)."""

import asyncio
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.lifecycle import close_runtime_resources, create_app_lifespan, init_runtime_resources
from app.modules.rate_limiting.api_key_limits import (
    APIKeyRateLimitCache,
    build_rate_limit_bucket,
    create_api_key_limit_resolver,
)
from app.modules.rate_limiting.limiter import RateLimitMiddleware
from app.modules.webhooks.dispatcher import (
    build_outbox_deliveries,
    compute_retry_backoff_seconds,
    dispatch_pending_outbox_records,
    mark_delivery_outcome,
)
from app.security.crypto import hash_token


class _FakeRedisClient:
    def __init__(self, fail_ping: bool = False, fail_eval: bool = False) -> None:
        self.fail_ping = fail_ping
        self.fail_eval = fail_eval
        self.closed = 0
        self.keys_seen: list[str] = []
        self.counts: dict[str, int] = {}

    async def ping(self):
        if self.fail_ping:
            raise ConnectionError("Redis ping failed")
        return True

    async def eval(self, script, numkeys, key, now_ms, window_ms, limit, member):
        if self.fail_eval:
            raise ConnectionError("Redis eval failed")
        self.keys_seen.append(key)
        cur = self.counts.get(key, 0)
        if cur >= limit:
            return 0
        self.counts[key] = cur + 1
        return 1

    async def close(self):
        self.closed += 1


class _FakeArqPool:
    def __init__(self, fail_enqueue: bool = False) -> None:
        self.fail_enqueue = fail_enqueue
        self.closed = 0
        self.enqueued: list[tuple[str, str]] = []

    async def enqueue_job(self, func_name, *args, **kwargs):
        if self.fail_enqueue:
            raise RuntimeError("ARQ enqueue failed")
        job_id = kwargs.get("_job_id", "job-1")
        self.enqueued.append((func_name, job_id))
        return SimpleNamespace(job_id=job_id)

    async def ping(self):
        return True

    async def close(self):
        self.closed += 1


class TestV104LifespanWiring(unittest.TestCase):
    def test_lifespan_initializes_and_closes_redis_and_arq(self):
        redis_obj = _FakeRedisClient()
        arq_obj = _FakeArqPool()

        async def run():
            app = FastAPI(
                lifespan=create_app_lifespan(
                    "redis://localhost:6379/0",
                    redis_factory=lambda url: redis_obj,
                    arq_factory=lambda url: asyncio.sleep(0, result=arq_obj),
                )
            )
            async with app.router.lifespan_context(app):
                self.assertIs(app.state.redis_client, redis_obj)
                self.assertIs(app.state.arq_pool, arq_obj)
            self.assertIsNone(app.state.redis_client)
            self.assertIsNone(app.state.arq_pool)
            # Calling close twice is safe / idempotent
            await close_runtime_resources(app)
            self.assertEqual(redis_obj.closed, 1)
            self.assertEqual(arq_obj.closed, 1)

        asyncio.run(run())

    def test_redis_failure_leaves_state_clean_and_no_leak(self):
        bad_redis = _FakeRedisClient(fail_ping=True)

        async def run():
            app = FastAPI()
            status = await init_runtime_resources(
                app,
                "redis://localhost:6379/0",
                redis_factory=lambda url: bad_redis,
                arq_factory=lambda url: asyncio.sleep(0, result=_FakeArqPool()),
            )
            self.assertEqual(status, {"redis_connected": False, "arq_connected": False})
            self.assertIsNone(app.state.redis_client)
            self.assertIsNone(app.state.arq_pool)
            self.assertEqual(bad_redis.closed, 1)

        asyncio.run(run())

    def test_arq_failure_in_strict_mode_cleans_up_redis(self):
        redis_obj = _FakeRedisClient()

        async def failing_arq(url):
            raise RuntimeError("ARQ init failed")

        async def run():
            app = FastAPI()
            with self.assertRaises(RuntimeError):
                await init_runtime_resources(
                    app,
                    "redis://localhost:6379/0",
                    redis_factory=lambda url: redis_obj,
                    arq_factory=failing_arq,
                    strict=True,
                )
            self.assertIsNone(app.state.redis_client)
            self.assertIsNone(app.state.arq_pool)
            self.assertEqual(redis_obj.closed, 1)

        asyncio.run(run())


class TestV104TransactionalOutbox(unittest.TestCase):
    def test_backoff_exponential_and_bounded(self):
        self.assertEqual(compute_retry_backoff_seconds(1), 30)
        self.assertEqual(compute_retry_backoff_seconds(2), 60)
        self.assertEqual(compute_retry_backoff_seconds(3), 120)
        self.assertEqual(compute_retry_backoff_seconds(20, max_seconds=3600), 3600)

    def test_build_outbox_deduplicates_existing_and_active_endpoints(self):
        org_id = uuid4()
        ep1 = {"id": "ep-1", "url": "https://a.example.com", "events": ["payment.succeeded"], "is_active": True}
        ep2 = {"id": "ep-2", "url": "https://b.example.com", "events": ["payment.succeeded"], "is_active": True}
        ep3 = {"id": "ep-3", "url": "https://c.example.com", "events": ["payment.succeeded"], "is_active": False}
        specs = build_outbox_deliveries(
            [ep1, ep2, ep3],
            organization_id=org_id,
            event_id="evt-1",
            event_type="payment.succeeded",
            payload={"amount": "25.00"},
            existing_keys={("ep-1", "evt-1")},
        )
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]["endpoint_id"], "ep-2")
        self.assertEqual(specs[0]["status"], "pending")

    def test_dispatch_outbox_success_and_queue_failure_preserves_retry_state(self):
        delivery_ok = SimpleNamespace(
            endpoint_id="ep-1",
            event_id="evt-ok",
            payload_json={"event_id": "evt-ok"},
            attempts=0,
            max_attempts=5,
            status="pending",
            next_retry_at=None,
            delivered_at=None,
            last_status_code=None,
            last_error=None,
        )
        ep_map = {"ep-1": {"url": "https://hooks.example.com/1", "signing_secret": "whsec_x"}}

        ok_pool = _FakeArqPool()
        res_ok = asyncio.run(dispatch_pending_outbox_records([delivery_ok], ep_map, ok_pool))
        self.assertEqual(res_ok[0]["status"], "enqueued")
        self.assertEqual(delivery_ok.status, "enqueued")
        self.assertEqual(ok_pool.enqueued, [("deliver_webhook_task", "webhook:ep-1:evt-ok")])

        delivery_fail = SimpleNamespace(**{**delivery_ok.__dict__, "event_id": "evt-fail", "status": "pending"})
        down_pool = _FakeArqPool(fail_enqueue=True)
        res_fail = asyncio.run(dispatch_pending_outbox_records([delivery_fail], ep_map, down_pool))
        self.assertEqual(res_fail[0]["status"], "pending_retry")
        self.assertEqual(delivery_fail.status, "pending_retry")
        # Queue failures are not remote HTTP attempts and must not exhaust max_attempts.
        self.assertEqual(delivery_fail.attempts, 0)
        self.assertIsNotNone(delivery_fail.next_retry_at)

    def test_mark_delivery_outcome_transitions_to_failed_after_max_attempts(self):
        delivery = SimpleNamespace(
            attempts=4, max_attempts=5, status="pending_retry",
            next_retry_at=None, delivered_at=None, last_status_code=None, last_error=None,
        )
        mark_delivery_outcome(delivery, success=False, status_code=502, error="Bad Gateway", now=datetime.now(timezone.utc))
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.attempts, 5)
        self.assertIsNone(delivery.next_retry_at)


class TestV104APIKeyRateLimitMiddleware(unittest.TestCase):
    def test_bucket_hashes_api_key_without_exposing_raw_or_prefix(self):
        raw = "oz_live_supersecret1234567890"
        bucket = build_rate_limit_bucket(raw, "127.0.0.1")
        self.assertTrue(bucket.startswith("keyhash:"))
        self.assertNotIn("oz_live_", bucket)
        self.assertNotIn("supersecret", bucket)

    def test_middleware_enforces_distinct_per_key_limits_and_isolates_keys(self):
        key_a = "oz_live_key_alpha_secret"
        key_b = "oz_live_key_beta_secret"
        limits_by_hash = {
            hash_token(key_a): 2,
            hash_token(key_b): 4,
        }
        cache = APIKeyRateLimitCache(ttl_seconds=30)

        async def lookup(kh: str):
            return limits_by_hash.get(kh)

        redis_obj = _FakeRedisClient()
        app = FastAPI()
        app.state.redis_client = redis_obj
        app.add_middleware(
            RateLimitMiddleware,
            default_limit_per_minute=10,
            enabled=True,
            limit_resolver=create_api_key_limit_resolver(10, cache=cache, lookup_fn=lookup),
        )

        @app.get("/api/v1/resource")
        async def resource():
            return {"ok": True}

        @app.post("/api/v1/auth/login")
        async def login():
            return {"ok": True}

        client = TestClient(app)

        # Key A limit is 2 -> 3rd request gets 429
        self.assertEqual(client.get("/api/v1/resource", headers={"X-API-Key": key_a}).status_code, 200)
        self.assertEqual(client.get("/api/v1/resource", headers={"X-API-Key": key_a}).status_code, 200)
        self.assertEqual(client.get("/api/v1/resource", headers={"X-API-Key": key_a}).status_code, 429)

        # Key B is unaffected and allowed up to 4
        for _ in range(4):
            self.assertEqual(client.get("/api/v1/resource", headers={"X-API-Key": key_b}).status_code, 200)
        self.assertEqual(client.get("/api/v1/resource", headers={"X-API-Key": key_b}).status_code, 429)

        # Ensure NO raw key or prefix ever appeared in Redis keys
        for rk in redis_obj.keys_seen:
            self.assertNotIn("oz_live_", rk)
            self.assertNotIn("alpha", rk)
            self.assertNotIn("beta", rk)

        # Cache invalidation clears entry immediately
        cache.invalidate(hash_token(key_a))
        hit, _ = cache.get(hash_token(key_a))
        self.assertFalse(hit)

        # Sensitive route fails closed (503) when Redis is unavailable
        app.state.redis_client = None
        self.assertEqual(client.post("/api/v1/auth/login").status_code, 503)


if __name__ == "__main__":
    unittest.main()
