"""Static regression checks for migration and deployment security invariants."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class TestV106RLSHardening(unittest.TestCase):
    def test_role_permissions_are_forced_and_tenant_inherited(self):
        migration = (ROOT / "migrations/versions/0009_v106_runtime_roles_and_rls.py").read_text()
        self.assertIn("ALTER TABLE public.role_permissions ENABLE ROW LEVEL SECURITY", migration)
        self.assertIn("ALTER TABLE public.role_permissions FORCE ROW LEVEL SECURITY", migration)
        self.assertIn("role_permissions_select_visible_role", migration)
        self.assertIn("role_permissions_insert_tenant_role", migration)
        self.assertIn("role_permissions_delete_tenant_role", migration)
        self.assertIn("p.scope = 'organization'", migration)
        self.assertIn("p.scope = 'system'", migration)
        self.assertIn("DELETE FROM public.role_permissions AS rp", migration)
        self.assertIn("REVOKE INSERT, UPDATE, DELETE ON TABLE public.permissions FROM ozones_app", migration)

    def test_audit_insert_is_tenant_or_platform_admin_scoped(self):
        migration = (ROOT / "migrations/versions/0009_v106_runtime_roles_and_rls.py").read_text()
        self.assertIn("CREATE POLICY audit_logs_insert_tenant", migration)
        self.assertIn("CREATE POLICY platform_admin_audit_insert", migration)
        self.assertIn("organization_id IS NOT NULL", migration)

    def test_platform_admin_rls_is_transaction_local_and_server_guarded(self):
        session = (ROOT / "app/database/session.py").read_text()
        deps = (ROOT / "app/api/deps.py").read_text()
        migration = (ROOT / "migrations/versions/0009_v106_runtime_roles_and_rls.py").read_text()
        self.assertIn("set_config('app.is_platform_admin', 'true', true)", session)
        self.assertIn("if not user.is_superadmin", deps)
        self.assertIn("await apply_platform_admin_rls_context(session)", deps)
        self.assertIn("platform_admin_access", migration)

    def test_resolver_acl_is_set_before_owner_transfer(self):
        migration = (ROOT / "migrations/versions/0009_v106_runtime_roles_and_rls.py").read_text()
        revoke = migration.index("REVOKE ALL ON FUNCTION public.resolve_payment_tenant(text) FROM PUBLIC")
        grant = migration.index("GRANT EXECUTE ON FUNCTION public.resolve_payment_tenant(text) TO ozones_app")
        transfer = migration.index("OWNER TO ozones_webhook_resolver")
        self.assertLess(revoke, transfer)
        self.assertLess(grant, transfer)
        self.assertNotIn("SET search_path = pg_catalog, public, pg_temp;\"", migration)

    def test_application_role_is_not_privileged(self):
        bootstrap = (ROOT / "scripts/postgres/bootstrap_roles.sh").read_text()
        self.assertIn("NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT", bootstrap)
        self.assertIn("ALTER ROLE ozones_app", bootstrap)
        self.assertIn("REVOKE CREATE ON SCHEMA public FROM ozones_app", bootstrap)
        migration = (ROOT / "migrations/versions/0009_v106_runtime_roles_and_rls.py").read_text()
        self.assertIn("pg_has_role('ozones_app', privileged.oid, 'MEMBER')", migration)
        self.assertIn("ozones_migrator must be LOGIN, NOSUPERUSER, and BYPASSRLS", migration)

    def test_psycopg3_is_used_without_asyncpg_requirement(self):
        requirements = (ROOT / "requirements.txt").read_text()
        settings = (ROOT / "app/config/settings.py").read_text()
        self.assertIn("psycopg>=3", requirements)
        self.assertNotIn("asyncpg", requirements)
        self.assertIn("postgresql+psycopg://", settings)


if __name__ == "__main__":
    unittest.main()
