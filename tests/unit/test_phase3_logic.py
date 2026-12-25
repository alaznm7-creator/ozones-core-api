"""Phase 3 pure-Python unit tests executed directly inside the sandbox."""

import ast
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import ValidationError

from app.core.exceptions import ForbiddenError
from app.modules.auth.security_rules import (
    classify_refresh_reuse,
    compute_lockout_state,
    is_account_locked,
)
from app.modules.rbac.constants import DEFAULT_PERMISSIONS, DEFAULT_ROLE_PERMISSIONS
from app.modules.rbac.policy import assert_no_privilege_escalation

HAS_EMAIL_VALIDATOR = importlib.util.find_spec("email_validator") is not None


class TestAuthSecurityRules(unittest.TestCase):
    def test_lockout_triggers_at_threshold(self) -> None:
        now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        count, locked_until = compute_lockout_state(3, max_attempts=5, lockout_minutes=15, now=now)
        self.assertEqual(count, 4)
        self.assertIsNone(locked_until)

        count, locked_until = compute_lockout_state(4, max_attempts=5, lockout_minutes=15, now=now)
        self.assertEqual(count, 5)
        self.assertIsNotNone(locked_until)
        self.assertTrue(is_account_locked(locked_until, now=now + timedelta(minutes=10)))
        self.assertFalse(is_account_locked(locked_until, now=now + timedelta(minutes=16)))

    def test_refresh_token_reuse_classification(self) -> None:
        now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        exp = now + timedelta(days=7)

        self.assertEqual(classify_refresh_reuse(None, None, exp, now=now), "valid")
        self.assertEqual(classify_refresh_reuse(None, now - timedelta(seconds=1), exp, now=now), "revoked")
        self.assertEqual(classify_refresh_reuse(None, None, now - timedelta(seconds=1), now=now), "expired")
        self.assertEqual(
            classify_refresh_reuse(now - timedelta(seconds=3), None, exp, grace_seconds=5, now=now),
            "grace",
        )
        self.assertEqual(
            classify_refresh_reuse(now - timedelta(seconds=10), None, exp, grace_seconds=5, now=now),
            "reuse_detected",
        )


class TestPhase3SchemasAndRBAC(unittest.TestCase):
    @unittest.skipUnless(HAS_EMAIL_VALIDATOR, "email-validator not installed in sandbox")
    def test_register_schema_rejects_short_password(self) -> None:
        from app.modules.auth.schemas import RegisterRequest

        with self.assertRaises(ValidationError):
            RegisterRequest(email="user@example.com", password="short", full_name="Alice Tester")

    @unittest.skipUnless(HAS_EMAIL_VALIDATOR, "email-validator not installed in sandbox")
    def test_org_slug_validation(self) -> None:
        from app.modules.organizations.schemas import OrganizationCreateRequest
        ok = OrganizationCreateRequest(name="Acme Corp", slug="acme-corp")
        self.assertEqual(ok.slug, "acme-corp")
        with self.assertRaises(ValidationError):
            OrganizationCreateRequest(name="Bad Slug", slug="Acme Corp!!")

    def test_rbac_privilege_escalation_blocked(self) -> None:
        actor = frozenset(["org:read", "members:read"])
        assert_no_privilege_escalation(actor, ["org:read"])
        with self.assertRaises(ForbiddenError):
            assert_no_privilege_escalation(actor, ["org:read", "admin:manage"])
        assert_no_privilege_escalation(actor, ["admin:manage"], is_superadmin=True)

    def test_default_role_permissions_exist_in_catalog(self) -> None:
        catalog = {code for code, _, _ in DEFAULT_PERMISSIONS}
        for role_name, codes in DEFAULT_ROLE_PERMISSIONS.items():
            for code in codes:
                self.assertIn(code, catalog, f"Role {role_name} references unknown permission {code}")

    def test_alembic_migration_structure_and_rls(self) -> None:
        path = Path("migrations/versions/0001_phase3_identity_tenancy_rbac.py")
        self.assertTrue(path.exists())
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn_names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        self.assertIn("upgrade", fn_names)
        self.assertIn("downgrade", fn_names)
        self.assertIn("ENABLE ROW LEVEL SECURITY", source)
        self.assertIn("app.current_tenant_id", source)


if __name__ == "__main__":
    unittest.main()
