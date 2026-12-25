"""True behavioral unit tests for Ozones Core API v1.0.3 (no source-text assertions)."""

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx

from app.core.exceptions import AuthenticationError, BadRequestError, ForbiddenError
from app.integrations.email.base import EmailProvider, EmailResult, MockEmailProvider
from app.modules.api_keys.auth import validate_api_key_record
from app.modules.rate_limiting.limiter import evaluate_rate_limit
from app.modules.webhooks.dispatcher import schedule_webhook_deliveries
from app.workers.arq_worker import WorkerSettings, deliver_webhook_task, send_email_task
from app.workers.queue import enqueue_email_task


class _FakeRedis:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.kv: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        self.dlq: list[tuple[str, str]] = []

    async def set(self, key, val, nx=False, ex=None):
        if self.fail:
            raise ConnectionError("Redis unavailable")
        if nx and key in self.kv:
            return False
        self.kv[key] = val
        return True

    async def delete(self, key):
        self.kv.pop(key, None)

    async def lpush(self, key, val):
        self.dlq.append((key, val))

    async def eval(self, script, numkeys, key, now_ms, window_ms, limit, member):
        if self.fail:
            raise ConnectionError("Redis down")
        cur = self.counts.get(key, 0)
        if cur >= limit:
            return 0
        self.counts[key] = cur + 1
        return 1


class _FakeArqPool:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.enqueued: list[tuple[str, tuple, dict]] = []

    async def enqueue_job(self, func_name, *args, **kwargs):
        if self.fail:
            raise RuntimeError("ARQ pool down")
        self.enqueued.append((func_name, args, kwargs))
        return SimpleNamespace(job_id=kwargs.get("_job_id", "job-1"))


class _FailingEmailProvider(EmailProvider):
    name = "smtp"

    async def send_email(self, recipient: str, subject: str, body_text: str) -> EmailResult:
        return EmailResult(provider="smtp", status="failed", error="SMTP 550 rejected")


class TestV103EmailBehavior(unittest.TestCase):
    def test_send_email_task_succeeds_with_mock_and_deduplicates(self):
        fake_redis = _FakeRedis()
        provider = MockEmailProvider()
        ctx = {"redis": fake_redis, "email_provider": provider, "job_try": 1}

        first = asyncio.run(send_email_task(ctx, "a@example.com", "Verify", "tok", idempotency_key="v1"))
        second = asyncio.run(send_email_task(ctx, "a@example.com", "Verify", "tok", idempotency_key="v1"))

        self.assertEqual(first["status"], "mocked")
        self.assertEqual(first["provider"], "mock")
        self.assertEqual(second["status"], "duplicate_ignored")
        self.assertEqual(len(provider.sent), 1)

    def test_send_email_task_failed_result_raises_releases_key_and_records_dlq_on_final_try(self):
        fake_redis = _FakeRedis()
        provider = _FailingEmailProvider()
        ctx = {"redis": fake_redis, "email_provider": provider, "job_try": WorkerSettings.max_tries}

        with self.assertRaises(RuntimeError) as cm:
            asyncio.run(send_email_task(ctx, "b@example.com", "Reset", "tok", idempotency_key="r1"))

        self.assertIn("SMTP 550", str(cm.exception))
        self.assertNotIn("job:email:r1", fake_redis.kv)
        self.assertEqual(len(fake_redis.dlq), 1)
        self.assertEqual(fake_redis.dlq[0][0], "dlq:send_email_task")

    def test_enqueue_email_task_schedules_with_deterministic_job_id(self):
        pool = _FakeArqPool()
        res = asyncio.run(enqueue_email_task(pool, "u@example.com", "Hi", "Body", idempotency_key="u1"))
        self.assertEqual(res["status"], "enqueued")
        self.assertEqual(res["job_id"], "email:u1")
        self.assertEqual(pool.enqueued[0][0], "send_email_task")

        unavail = asyncio.run(enqueue_email_task(None, "u@example.com", "Hi", "Body", idempotency_key="u2"))
        self.assertEqual(unavail["status"], "scheduler_unavailable")


class TestV103WebhookDispatchAndSSRFBehavior(unittest.TestCase):
    def test_dispatcher_filters_deduplicates_and_preserves_events_on_queue_failure(self):
        endpoints = [
            {"id": "ep-1", "url": "https://hooks.example.com/1", "signing_secret": "s1", "events": ["payment.succeeded"], "is_active": True},
            {"id": "ep-1", "url": "https://hooks.example.com/1", "signing_secret": "s1", "events": ["payment.succeeded"], "is_active": True},
            {"id": "ep-2", "url": "https://hooks.example.com/2", "signing_secret": "s2", "events": ["invoice.voided"], "is_active": True},
            {"id": "ep-3", "url": "https://hooks.example.com/3", "signing_secret": "s3", "events": ["*"], "is_active": False},
        ]
        ok_pool = _FakeArqPool()
        res_ok = asyncio.run(schedule_webhook_deliveries(endpoints, "evt-1", "payment.succeeded", {"amt": "10.00"}, ok_pool))
        self.assertEqual(len(res_ok), 1)
        self.assertEqual(res_ok[0]["status"], "enqueued")
        self.assertEqual(res_ok[0]["job_id"], "webhook:ep-1:evt-1")

        down_pool = _FakeArqPool(fail=True)
        res_fail = asyncio.run(schedule_webhook_deliveries(endpoints, "evt-2", "payment.succeeded", {"amt": "10.00"}, down_pool))
        self.assertEqual(len(res_fail), 1)
        self.assertEqual(res_fail[0]["status"], "pending_retry")
        self.assertIn("ARQ pool down", res_fail[0]["error"])

    def test_deliver_webhook_task_pins_ip_preserves_host_sni_and_signs_payload(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["host"] = request.headers.get("host")
            captured["sig"] = request.headers.get("x-ozones-signature")
            captured["sni"] = request.extensions.get("sni_hostname")
            return httpx.Response(200, json={"ok": True})

        ctx = {
            "dns_resolver": lambda h, p: ["93.184.216.34"],
            "http_transport": httpx.MockTransport(handler),
            "job_try": 1,
        }
        payload = json.dumps({"event": "test"}).encode("utf-8")
        out = asyncio.run(deliver_webhook_task(ctx, "https://hooks.example.com/cb", "whsec_test", "evt-9", payload))
        self.assertEqual(out["status_code"], 200)
        self.assertEqual(out["pinned_ip"], "93.184.216.34")
        self.assertEqual(captured["url"], "https://93.184.216.34/cb")
        self.assertEqual(captured["host"], "hooks.example.com")
        self.assertEqual(captured["sni"], "hooks.example.com")
        self.assertTrue(captured["sig"])

    def test_deliver_webhook_task_blocks_redirect_and_records_dlq_on_final_try(self):
        fake_redis = _FakeRedis()

        def redirect_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

        ctx = {
            "redis": fake_redis,
            "dns_resolver": lambda h, p: ["93.184.216.34"],
            "http_transport": httpx.MockTransport(redirect_handler),
            "job_try": WorkerSettings.max_tries,
        }
        with self.assertRaises(BadRequestError) as cm:
            asyncio.run(deliver_webhook_task(ctx, "https://hooks.example.com/cb", "whsec_test", "evt-r", b"{}"))
        self.assertEqual(cm.exception.code, "SSRF_REDIRECT_BLOCKED")
        self.assertEqual(len(fake_redis.dlq), 1)


class TestV103RateLimitAndAPIKeyBehavior(unittest.TestCase):
    def test_rate_limit_fail_closed_when_redis_missing_or_down_on_sensitive_routes(self):
        allowed, code, err = asyncio.run(
            evaluate_rate_limit(path="/api/v1/auth/login", bucket_key="ip:1.1.1.1", limit=5, redis_client=None)
        )
        self.assertEqual((allowed, code, err), (False, 503, "RATE_LIMIT_UNAVAILABLE"))

        down = _FakeRedis(fail=True)
        allowed2, code2, err2 = asyncio.run(
            evaluate_rate_limit(path="/api/v1/billing/payments", bucket_key="ip:1.1.1.1", limit=5, redis_client=down)
        )
        self.assertEqual((allowed2, code2, err2), (False, 503, "RATE_LIMIT_UNAVAILABLE"))

        # Non-sensitive route fails open gracefully
        allowed3, code3, _ = asyncio.run(
            evaluate_rate_limit(path="/api/v1/billing/plans", bucket_key="ip:1.1.1.1", limit=5, redis_client=down)
        )
        self.assertEqual((allowed3, code3), (True, 200))

    def test_rate_limit_enforces_per_key_custom_limit(self):
        r = _FakeRedis()
        ok1 = asyncio.run(evaluate_rate_limit(path="/api/v1/files", bucket_key="key:abc", limit=2, redis_client=r))
        ok2 = asyncio.run(evaluate_rate_limit(path="/api/v1/files", bucket_key="key:abc", limit=2, redis_client=r))
        denied = asyncio.run(evaluate_rate_limit(path="/api/v1/files", bucket_key="key:abc", limit=2, redis_client=r))
        self.assertEqual(ok1[0], True)
        self.assertEqual(ok2[0], True)
        self.assertEqual(denied, (False, 429, "RATE_LIMIT_EXCEEDED"))

    def test_api_key_validation_states(self):
        org_a = uuid4()
        org_b = uuid4()
        now = datetime.now(timezone.utc)

        valid = SimpleNamespace(
            id=uuid4(),
            organization_id=org_a,
            created_by_user_id=uuid4(),
            scopes_json=["files:read"],
            rate_limit_per_minute=30,
            key_prefix="oz_live_abcd",
            revoked_at=None,
            expires_at=now + timedelta(days=5),
        )
        info = validate_api_key_record(valid, requested_org_id=str(org_a), now=now)
        self.assertEqual(info["rate_limit_per_minute"], 30)
        self.assertEqual(info["scopes"], frozenset({"files:read"}))
        self.assertNotIn("key_hash", info)

        with self.assertRaises(AuthenticationError):
            validate_api_key_record(None, str(org_a), now)

        revoked = SimpleNamespace(**{**valid.__dict__, "revoked_at": now - timedelta(minutes=1)})
        with self.assertRaises(AuthenticationError) as cm_rev:
            validate_api_key_record(revoked, str(org_a), now)
        self.assertEqual(cm_rev.exception.code, "API_KEY_REVOKED")

        expired = SimpleNamespace(**{**valid.__dict__, "expires_at": now - timedelta(minutes=1)})
        with self.assertRaises(AuthenticationError) as cm_exp:
            validate_api_key_record(expired, str(org_a), now)
        self.assertEqual(cm_exp.exception.code, "API_KEY_EXPIRED")

        with self.assertRaises(ForbiddenError):
            validate_api_key_record(valid, str(org_b), now)


if __name__ == "__main__":
    unittest.main()
