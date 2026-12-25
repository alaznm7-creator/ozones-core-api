"""Unit tests verifying Ozones Core API v1.0.1 security and functional fixes."""

import ast
import asyncio
import unittest
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from app.core.exceptions import BadRequestError
from app.modules.billing.rules import calculate_invoice_totals, resolve_server_coupon_discount
from app.modules.billing.schemas import AdminSubscribeOverrideRequest, SubscribeRequest
from app.modules.rate_limiting.limiter import RedisRateLimiter
from app.modules.webhooks.ssrf import (
    validate_and_resolve_webhook_target,
    validate_redirect_blocked,
    validate_webhook_url,
)
try:
    from app.workers.arq_worker import _rewrite_url_with_pinned_ip, send_email_task
    HAS_PYDANTIC_SETTINGS = True
except ModuleNotFoundError:
    HAS_PYDANTIC_SETTINGS = False
    _rewrite_url_with_pinned_ip = None
    send_email_task = None

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeRedis:
    def __init__(self, allow_limit: int = 2) -> None:
        self.counts: dict[str, int] = {}
        self.kv: dict[str, str] = {}
        self.dlq: list[tuple[str, str]] = []
        self.members: list[str] = []
        self.allow_limit = allow_limit

    async def eval(self, script, numkeys, key, now_ms, window_ms, limit, member):
        self.members.append(member)
        cur = self.counts.get(key, 0)
        if cur >= limit:
            return 0
        self.counts[key] = cur + 1
        return 1

    async def set(self, key, val, nx=False, ex=None):
        if nx and key in self.kv:
            return False
        self.kv[key] = val
        return True

    async def delete(self, key):
        self.kv.pop(key, None)

    async def lpush(self, key, val):
        self.dlq.append((key, val))


class TestKI008PricingAndDiscounts(unittest.TestCase):
    def test_public_subscribe_request_forbids_client_discount_and_tax(self):
        plan_id = uuid4()
        with self.assertRaises(ValidationError):
            SubscribeRequest(plan_id=plan_id, discount_amount="100.00")
        with self.assertRaises(ValidationError):
            SubscribeRequest(plan_id=plan_id, tax_rate_percent="0")

    def test_public_subscribe_request_allows_coupon_code(self):
        req = SubscribeRequest(plan_id=uuid4(), coupon_code="WELCOME10")
        self.assertEqual(req.coupon_code, "WELCOME10")

    def test_server_coupon_discount_and_invalid_coupon_rejected(self):
        catalog = {"SAVE20": Decimal("20")}
        disc = resolve_server_coupon_discount(Decimal("100.00"), "save20", catalog)
        self.assertEqual(disc, Decimal("20.000000"))
        with self.assertRaises(BadRequestError):
            resolve_server_coupon_discount(Decimal("100.00"), "FAKE", catalog)

    def test_negative_subtotal_or_discount_rejected(self):
        with self.assertRaises(ValueError):
            calculate_invoice_totals(Decimal("-10.00"))
        with self.assertRaises(ValueError):
            calculate_invoice_totals(Decimal("50.00"), discount=Decimal("-1.00"))
        with self.assertRaises(ValueError):
            calculate_invoice_totals(Decimal("50.00"), discount=Decimal("60.00"))

    def test_admin_override_schema_requires_reason(self):
        with self.assertRaises(ValidationError):
            AdminSubscribeOverrideRequest(
                organization_id=uuid4(),
                plan_id=uuid4(),
                discount_amount="5.00",
                tax_rate_percent="0",
                reason="x",
            )


class TestSSRFHardening(unittest.TestCase):
    def test_blocks_private_loopback_metadata_and_ipv4_mapped(self):
        for bad_url in [
            "https://127.0.0.1/hook",
            "https://localhost/hook",
            "https://169.254.169.254/latest/meta-data",
            "https://[::ffff:127.0.0.1]/hook",
            "https://100.64.0.10/hook",
            "https://0.0.0.0/hook",
            "https://user:pass@example.com/hook",
        ]:
            with self.assertRaises(BadRequestError, msg=bad_url):
                validate_webhook_url(bad_url)

    def test_dns_rebinding_rejected_if_any_ip_is_private(self):
        def fake_resolver(host: str, port: int) -> list[str]:
            return ["93.184.216.34", "10.0.0.5"]

        with self.assertRaises(BadRequestError):
            validate_and_resolve_webhook_target(
                "https://hooks.example.com/event",
                resolver=fake_resolver,
            )

    @unittest.skipUnless(HAS_PYDANTIC_SETTINGS, 'pydantic_settings not installed in sandbox')
    def test_dns_valid_public_ip_pinned_and_host_preserved(self):
        def fake_resolver(host: str, port: int) -> list[str]:
            return ["93.184.216.34"]

        url, pinned_ip = validate_and_resolve_webhook_target(
            "https://hooks.example.com:8443/event",
            resolver=fake_resolver,
        )
        self.assertEqual(pinned_ip, "93.184.216.34")
        pinned_url, orig_host = _rewrite_url_with_pinned_ip(url, pinned_ip)
        self.assertEqual(pinned_url, "https://93.184.216.34:8443/event")
        self.assertEqual(orig_host, "hooks.example.com:8443")

    def test_redirect_blocked(self):
        with self.assertRaises(BadRequestError):
            validate_redirect_blocked(302, "http://127.0.0.1/admin")
        validate_redirect_blocked(200, None)


class TestRateLimiterAndWorkers(unittest.TestCase):
    def test_rate_limiter_enforces_limit_with_unique_members(self):
        fake = _FakeRedis()
        limiter = RedisRateLimiter(fake)

        async def run():
            r1 = await limiter.allow("ip:1.2.3.4", limit=2, window_seconds=60)
            r2 = await limiter.allow("ip:1.2.3.4", limit=2, window_seconds=60)
            r3 = await limiter.allow("ip:1.2.3.4", limit=2, window_seconds=60)
            return r1, r2, r3

        r1, r2, r3 = asyncio.run(run())
        self.assertEqual((r1, r2, r3), (True, True, False))
        self.assertEqual(len(set(fake.members)), 3)

    @unittest.skipUnless(HAS_PYDANTIC_SETTINGS, 'pydantic_settings not installed in sandbox')
    def test_send_email_task_idempotency(self):
        fake = _FakeRedis()
        from app.integrations.email.base import MockEmailProvider
        ctx = {"redis": fake, "email_provider": MockEmailProvider(), "job_try": 1}

        async def run():
            first = await send_email_task(ctx, "a@example.com", "Hi", "Body", idempotency_key="k1")
            second = await send_email_task(ctx, "a@example.com", "Hi", "Body", idempotency_key="k1")
            return first, second

        first, second = asyncio.run(run())
        self.assertEqual(first["status"], "mocked")
        self.assertEqual(second["status"], "duplicate_ignored")


class TestMigration0005AndEnvPy(unittest.TestCase):
    def test_migration_0005_chains_from_0004_and_forces_rls(self):
        mig_path = REPO_ROOT / "migrations/versions/0005_v101_rls_force_and_hardening.py"
        content = mig_path.read_text(encoding="utf-8")
        self.assertIn('revision = "0005_v101_rls_force"', content)
        self.assertIn('down_revision = "0004_phase6_audit"', content)
        self.assertIn("FORCE ROW LEVEL SECURITY", content)

    def test_migrations_env_imports_files_and_notifications(self):
        env_text = (REPO_ROOT / "migrations/env.py").read_text(encoding="utf-8")
        self.assertIn("app.modules.files", env_text)
        self.assertIn("app.modules.notifications", env_text)

    def test_version_unified_to_1_0_1(self):
        import re
        settings_text = (REPO_ROOT / "app/config/settings.py").read_text(encoding="utf-8")
        pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        m_settings = re.search(r'APP_VERSION:\s*str\s*=\s*"([^"]+)"', settings_text)
        m_pyproject = re.search(r'version\s*=\s*"([^"]+)"', pyproject_text)
        self.assertIsNotNone(m_settings)
        self.assertIsNotNone(m_pyproject)
        self.assertEqual(m_settings.group(1), m_pyproject.group(1))

    def test_billing_service_uses_commit_false_for_atomic_webhook_ledger(self):
        src = (REPO_ROOT / "app/modules/billing/service.py").read_text(encoding="utf-8")
        self.assertIn("commit=False", src)
        self.assertIn("LEDGER_ACCOUNTS_MISSING", src)
        # Ensure module parses cleanly
        ast.parse(src)


if __name__ == "__main__":
    unittest.main()
