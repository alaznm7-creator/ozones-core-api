"""v1.0.6: secure runtime database roles, payment tenant resolver, and missing RLS policies.

Revision ID: 0009_v106_runtime_roles
Revises: 0008_v105_rate_limit_outbox
Create Date: 2026-12-25
"""

from alembic import op

revision = "0009_v106_runtime_roles"
down_revision = "0008_v105_rate_limit_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The deployment/bootstrap script creates all roles. Fail closed if the
    # database was not provisioned with the dedicated runtime identities.
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ozones_app') THEN
                RAISE EXCEPTION 'Required role ozones_app is missing; run scripts/postgres/bootstrap_roles.sh first.';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ozones_migrator') THEN
                RAISE EXCEPTION 'Required role ozones_migrator is missing; run scripts/postgres/bootstrap_roles.sh first.';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ozones_webhook_resolver') THEN
                RAISE EXCEPTION 'Required role ozones_webhook_resolver is missing; run scripts/postgres/bootstrap_roles.sh first.';
            END IF;
            IF current_user <> 'ozones_migrator' THEN
                RAISE EXCEPTION 'Run Alembic as ozones_migrator, never as the bootstrap or runtime role.';
            END IF;
            IF EXISTS (
                SELECT 1 FROM pg_roles
                WHERE rolname = 'ozones_app'
                  AND (rolsuper OR rolbypassrls OR NOT rolcanlogin OR rolcreatedb OR rolcreaterole)
            ) THEN
                RAISE EXCEPTION 'ozones_app must be LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE, and NOBYPASSRLS.';
            END IF;
            IF EXISTS (
                SELECT 1 FROM pg_roles privileged
                WHERE (privileged.rolsuper OR privileged.rolbypassrls)
                  AND pg_has_role('ozones_app', privileged.oid, 'MEMBER')
            ) THEN
                RAISE EXCEPTION 'ozones_app must not inherit or be able to SET ROLE to any SUPERUSER/BYPASSRLS role.';
            END IF;
            IF EXISTS (
                SELECT 1 FROM pg_roles
                WHERE rolname = 'ozones_migrator'
                  AND (rolsuper OR NOT rolbypassrls OR NOT rolcanlogin)
            ) THEN
                RAISE EXCEPTION 'ozones_migrator must be LOGIN, NOSUPERUSER, and BYPASSRLS.';
            END IF;
            IF EXISTS (
                SELECT 1 FROM pg_roles
                WHERE rolname = 'ozones_webhook_resolver'
                  AND (rolsuper OR NOT rolbypassrls OR rolcanlogin)
            ) THEN
                RAISE EXCEPTION 'ozones_webhook_resolver must be NOLOGIN, NOSUPERUSER, and BYPASSRLS.';
            END IF;
        END
        $$;
        """
    )

    # Runtime API access is deliberately limited to DML and cannot own tables,
    # create objects, administer roles, or bypass row-level security.
    op.execute("GRANT USAGE ON SCHEMA public TO ozones_app;")
    op.execute("REVOKE CREATE ON SCHEMA public FROM ozones_app;")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM ozones_app;")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM ozones_app;")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ozones_app;"
    )
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ozones_app;")
    op.execute("REVOKE ALL ON TABLE public.alembic_version FROM ozones_app;")
    # The permission catalog is global, immutable runtime reference data.
    # The app may read it, but only the migration/administrative role may edit it.
    op.execute("REVOKE INSERT, UPDATE, DELETE ON TABLE public.permissions FROM ozones_app;")
    op.execute("GRANT SELECT ON TABLE public.permissions TO ozones_app;")

    # Rebuild the SECURITY DEFINER function using qualified object names and a
    # pinned search_path. The owner is a NOLOGIN BYPASSRLS role with column-only
    # SELECT access to payments; it is not the application or migration role.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.resolve_payment_tenant(p_provider_reference text)
        RETURNS uuid
        LANGUAGE sql
        SECURITY DEFINER
        STABLE
        SET search_path = pg_catalog, public, pg_temp
        AS $$
            SELECT p.organization_id
            FROM public.payments AS p
            WHERE p.provider_reference = p_provider_reference
            LIMIT 1;
        $$;
        """
    )
    op.execute(
        "GRANT SELECT (organization_id, provider_reference) "
        "ON public.payments TO ozones_webhook_resolver;"
    )
    # Set function ACL while the migration role still owns it; after ownership
    # transfer, ozones_migrator is deliberately NOINHERIT and should not mutate
    # the resolver-owned function's privileges.
    op.execute("REVOKE ALL ON FUNCTION public.resolve_payment_tenant(text) FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION public.resolve_payment_tenant(text) TO ozones_app;")
    op.execute(
        "ALTER FUNCTION public.resolve_payment_tenant(text) "
        "OWNER TO ozones_webhook_resolver;"
    )
    # The resolver needs CREATE only while ownership is transferred. It does
    # not need schema-creation rights to execute its function.
    op.execute("REVOKE CREATE ON SCHEMA public FROM ozones_webhook_resolver;")
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC;")

    # A global RBAC role (organization_id NULL) is visible to tenants, but
    # tenants must never be able to modify or delete global/system role rows.
    for policy_name in (
        "tenant_isolation_roles",
        "roles_select_tenant_or_system",
        "roles_insert_tenant",
        "roles_update_tenant",
        "roles_delete_tenant",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy_name} ON public.roles;")
    op.execute(
        """
        CREATE POLICY roles_select_tenant_or_system ON public.roles
        FOR SELECT
        USING (
            organization_id IS NULL
            OR organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )
    op.execute(
        """
        CREATE POLICY roles_insert_tenant ON public.roles
        FOR INSERT
        WITH CHECK (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )
    op.execute(
        """
        CREATE POLICY roles_update_tenant ON public.roles
        FOR UPDATE
        USING (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        WITH CHECK (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )
    op.execute(
        """
        CREATE POLICY roles_delete_tenant ON public.roles
        FOR DELETE
        USING (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )
    op.execute("ALTER TABLE public.roles ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE public.roles FORCE ROW LEVEL SECURITY;")

    # role_permissions has no organization_id of its own. Its tenant boundary
    # is inherited from the referenced role. Global-role associations are
    # readable to tenants but may only be changed by the migration/admin role.
    for policy_name in (
        "role_permissions_select_visible_role",
        "role_permissions_insert_tenant_role",
        "role_permissions_update_tenant_role",
        "role_permissions_delete_tenant_role",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy_name} ON public.role_permissions;")
    op.execute(
        """
        CREATE POLICY role_permissions_select_visible_role ON public.role_permissions
        FOR SELECT
        USING (
            EXISTS (
                SELECT 1 FROM public.roles AS r
                WHERE r.id = role_permissions.role_id
                  AND (
                      r.organization_id IS NULL
                      OR r.organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                  )
            )
        );
        """
    )
    op.execute(
        """
        CREATE POLICY role_permissions_insert_tenant_role ON public.role_permissions
        FOR INSERT
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM public.roles AS r
                WHERE r.id = role_permissions.role_id
                  AND r.organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            )
            AND EXISTS (
                SELECT 1 FROM public.permissions AS p
                WHERE p.id = role_permissions.permission_id AND p.scope = 'organization'
            )
        );
        """
    )
    op.execute(
        """
        CREATE POLICY role_permissions_update_tenant_role ON public.role_permissions
        FOR UPDATE
        USING (
            EXISTS (
                SELECT 1 FROM public.roles AS r
                WHERE r.id = role_permissions.role_id
                  AND r.organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            )
            AND EXISTS (
                SELECT 1 FROM public.permissions AS p
                WHERE p.id = role_permissions.permission_id AND p.scope = 'organization'
            )
        )
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM public.roles AS r
                WHERE r.id = role_permissions.role_id
                  AND r.organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            )
            AND EXISTS (
                SELECT 1 FROM public.permissions AS p
                WHERE p.id = role_permissions.permission_id AND p.scope = 'organization'
            )
        );
        """
    )
    op.execute(
        """
        CREATE POLICY role_permissions_delete_tenant_role ON public.role_permissions
        FOR DELETE
        USING (
            EXISTS (
                SELECT 1 FROM public.roles AS r
                WHERE r.id = role_permissions.role_id
                  AND r.organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            )
            AND EXISTS (
                SELECT 1 FROM public.permissions AS p
                WHERE p.id = role_permissions.permission_id AND p.scope = 'organization'
            )
        );
        """
    )
    op.execute("ALTER TABLE public.role_permissions ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE public.role_permissions FORCE ROW LEVEL SECURITY;")
    # Remove any legacy tenant-role links to platform-only permissions before
    # the stricter runtime policy takes effect on older databases.
    op.execute(
        """
        DELETE FROM public.role_permissions AS rp
        USING public.roles AS r, public.permissions AS p
        WHERE rp.role_id = r.id
          AND rp.permission_id = p.id
          AND r.organization_id IS NOT NULL
          AND p.scope = 'system';
        """
    )

    # Audit logs are immutable but tenant-scoped application events must be
    # insertable by the runtime role. System-level NULL-tenant audit rows remain
    # restricted to trusted administrative/migration processes.
    op.execute("DROP POLICY IF EXISTS audit_logs_insert_tenant ON public.audit_logs;")
    op.execute(
        """
        CREATE POLICY audit_logs_insert_tenant ON public.audit_logs
        FOR INSERT
        WITH CHECK (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )

    # Superadmin access is activated by the server only after require_superadmin
    # has validated the authenticated user. The GUC is transaction-local and
    # grants cross-tenant visibility only to explicitly authorized admin routes.
    platform_admin_tables = (
        "organization_memberships",
        "teams",
        "team_members",
        "organization_invitations",
        "user_roles",
        "subscriptions",
        "subscription_events",
        "invoices",
        "invoice_lines",
        "payments",
        "ledger_accounts",
        "journal_entries",
        "ledger_lines",
        "idempotency_keys",
        "stored_files",
        "notifications",
        "notification_preferences",
        "api_keys",
        "webhook_endpoints",
        "webhook_deliveries",
        "roles",
        "role_permissions",
        "email_delivery_logs",
    )
    for table_name in platform_admin_tables:
        op.execute(f"DROP POLICY IF EXISTS platform_admin_access ON public.{table_name};")
        op.execute(
            f"""
            CREATE POLICY platform_admin_access ON public.{table_name}
            FOR ALL
            USING (current_setting('app.is_platform_admin', true) = 'true')
            WITH CHECK (current_setting('app.is_platform_admin', true) = 'true');
            """
        )

    op.execute("DROP POLICY IF EXISTS platform_admin_audit_select ON public.audit_logs;")
    op.execute("DROP POLICY IF EXISTS platform_admin_audit_insert ON public.audit_logs;")
    op.execute(
        """
        CREATE POLICY platform_admin_audit_select ON public.audit_logs
        FOR SELECT
        USING (current_setting('app.is_platform_admin', true) = 'true');
        """
    )
    op.execute(
        """
        CREATE POLICY platform_admin_audit_insert ON public.audit_logs
        FOR INSERT
        WITH CHECK (current_setting('app.is_platform_admin', true) = 'true');
        """
    )

    # NULL-tenant email logs are system-level records and are not exposed to the
    # tenant runtime. Tenant-owned logs remain strictly scoped.
    op.execute("DROP POLICY IF EXISTS tenant_isolation_email_delivery_logs ON public.email_delivery_logs;")
    op.execute(
        """
        CREATE POLICY tenant_isolation_email_delivery_logs ON public.email_delivery_logs
        FOR ALL
        USING (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        WITH CHECK (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )
    op.execute("ALTER TABLE public.email_delivery_logs ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE public.email_delivery_logs FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    platform_admin_tables = (
        "organization_memberships", "teams", "team_members", "organization_invitations",
        "user_roles", "subscriptions", "subscription_events", "invoices", "invoice_lines",
        "payments", "ledger_accounts", "journal_entries", "ledger_lines", "idempotency_keys",
        "stored_files", "notifications", "notification_preferences", "api_keys",
        "webhook_endpoints", "webhook_deliveries", "roles", "role_permissions",
        "email_delivery_logs",
    )
    for table_name in platform_admin_tables:
        op.execute(f"DROP POLICY IF EXISTS platform_admin_access ON public.{table_name};")
    op.execute("DROP POLICY IF EXISTS platform_admin_audit_select ON public.audit_logs;")
    op.execute("DROP POLICY IF EXISTS platform_admin_audit_insert ON public.audit_logs;")
    op.execute("DROP POLICY IF EXISTS audit_logs_insert_tenant ON public.audit_logs;")
    for policy_name in (
        "role_permissions_select_visible_role",
        "role_permissions_insert_tenant_role",
        "role_permissions_update_tenant_role",
        "role_permissions_delete_tenant_role",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy_name} ON public.role_permissions;")
    op.execute("DROP POLICY IF EXISTS tenant_isolation_email_delivery_logs ON public.email_delivery_logs;")
    for policy_name in (
        "roles_select_tenant_or_system",
        "roles_insert_tenant",
        "roles_update_tenant",
        "roles_delete_tenant",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy_name} ON public.roles;")
    # Keep FORCE RLS and SECURITY DEFINER hardening in place on downgrade.
