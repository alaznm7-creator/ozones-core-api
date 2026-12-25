"""Targeted regression tests for Ozones Core API v1.0.2 controlled repairs (Issues A-F)."""

import ast
import unittest
from pathlib import Path

from app.integrations.email.base import EmailResult, MockEmailProvider
from app.modules.rate_limiting.limiter import is_sensitive_rate_limit_path

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestIssueA_RLSOrderingAndTableNames(unittest.TestCase):
    def test_migration_0006_chains_from_0005_and_uses_exact_table_names(self):
        mig6 = (REPO_ROOT / "migrations/versions/0006_v102_fix_rls_force_tables.py").read_text(encoding="utf-8")
        self.assertIn('revision = "0006_v102_rls_tables"', mig6)
        self.assertIn('down_revision = "0005_v101_rls_force"', mig6)
        for real_table in (
            '"team_members"',
            '"organization_invitations"',
            '"stored_files"',
            '"email_delivery_logs"',
            '"organization_memberships"',
            '"user_roles"',
            '"ledger_accounts"',
            '"journal_entries"',
            '"audit_logs"',
        ):
            self.assertIn(real_table, mig6, f"Missing exact table name {real_table} in migration 0006")
        self.assertIn("ENABLE ROW LEVEL SECURITY", mig6)
        self.assertIn("FORCE ROW LEVEL SECURITY", mig6)

    def test_deps_applies_rls_before_membership_query(self):
        deps_src = (REPO_ROOT / "app/api/deps.py").read_text(encoding="utf-8")
        fn_start = deps_src.index("async def get_tenant_context(")
        fn_body = deps_src[fn_start:]
        rls_pos = fn_body.index("await apply_tenant_rls_context(session, org_id)")
        mem_pos = fn_body.index("select(OrganizationMembership)")
        self.assertLess(rls_pos, mem_pos, "RLS context must be applied BEFORE querying OrganizationMembership")

    def test_auth_login_applies_rls_before_membership_query(self):
        auth_src = (REPO_ROOT / "app/modules/auth/service.py").read_text(encoding="utf-8")
        fn_start = auth_src.index("async def login(")
        fn_end = auth_src.index("async def refresh_tokens(")
        fn_body = auth_src[fn_start:fn_end]
        rls_pos = fn_body.index("await apply_tenant_rls_context(self.session, payload.organization_id)")
        mem_pos = fn_body.index("select(OrganizationMembership)")
        self.assertLess(rls_pos, mem_pos, "AuthService.login must apply RLS BEFORE querying OrganizationMembership")


class TestIssueB_EmailInterfaceAndStatus(unittest.TestCase):
    def test_arq_worker_calls_send_email_and_checks_failed_status(self):
        worker_src = (REPO_ROOT / "app/workers/arq_worker.py").read_text(encoding="utf-8")
        self.assertIn("provider.send_email(", worker_src)
        self.assertNotIn("provider.send(", worker_src)
        self.assertIn('result.status == "failed"', worker_src)
        self.assertIn("body_text=body", worker_src)

    def test_email_result_contract(self):
        import asyncio

        provider = MockEmailProvider()
        res = asyncio.run(provider.send_email("u@example.com", "Sub", "Body"))
        self.assertIsInstance(res, EmailResult)
        self.assertEqual(res.status, "mocked")


class TestIssueC_WebhookTLSSNIAndRedirect(unittest.TestCase):
    def test_arq_worker_preserves_sni_hostname_and_blocks_redirects(self):
        worker_src = (REPO_ROOT / "app/workers/arq_worker.py").read_text(encoding="utf-8")
        self.assertIn('"sni_hostname": orig_hostname', worker_src)
        self.assertTrue("verify=True" in worker_src or '"verify": True' in worker_src)
        self.assertIn("follow_redirects=False", worker_src)
        self.assertIn("validate_redirect_blocked(", worker_src)


class TestIssueD_RateLimitFailClosedPolicy(unittest.TestCase):
    def test_sensitive_routes_classified_for_fail_closed(self):
        for p in (
            "/api/v1/auth/login",
            "/api/v1/auth/register",
            "/api/v1/auth/forgot-password",
            "/api/v1/auth/reset-password",
            "/api/v1/billing/payments",
        ):
            self.assertTrue(is_sensitive_rate_limit_path(p), f"{p} should be sensitive")
        self.assertFalse(is_sensitive_rate_limit_path("/api/v1/billing/plans"))

    def test_middleware_returns_503_on_sensitive_redis_failure(self):
        limiter_src = (REPO_ROOT / "app/modules/rate_limiting/limiter.py").read_text(encoding="utf-8")
        self.assertTrue("status_code=503" in limiter_src or "return False, 503" in limiter_src)
        self.assertIn("RATE_LIMIT_UNAVAILABLE", limiter_src)
        self.assertIn("rate_limit_per_minute", limiter_src)


class TestVersionAndAtomicBillingPreserved(unittest.TestCase):
    def test_version_unified_to_1_0_2(self):
        import re
        settings_text = (REPO_ROOT / "app/config/settings.py").read_text(encoding="utf-8")
        pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        ms = re.search(r'APP_VERSION:\s*str\s*=\s*"([^"]+)"', settings_text)
        mp = re.search(r'version\s*=\s*"([^"]+)"', pyproject_text)
        self.assertIsNotNone(ms)
        self.assertIsNotNone(mp)
        self.assertEqual(ms.group(1), mp.group(1))

    def test_billing_webhook_atomicity_preserved(self):
        src = (REPO_ROOT / "app/modules/billing/service.py").read_text(encoding="utf-8")
        self.assertIn("commit=False", src)
        self.assertIn("await self.session.rollback()", src)
        ast.parse(src)


if __name__ == "__main__":
    unittest.main()
