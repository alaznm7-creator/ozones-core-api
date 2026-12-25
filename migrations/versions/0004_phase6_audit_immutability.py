"""Phase 6: Audit log immutability trigger and RLS read policy.

Revision ID: 0004_phase6_audit
Revises: 0003_phase5_platform
Create Date: 2026-12-24
"""

from alembic import op

revision = "0004_phase6_audit"
down_revision = "0003_phase5_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_audit_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Audit logs are immutable and cannot be modified or deleted.';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_immutable_audit_logs
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION forbid_audit_mutation();
        """
    )
    op.execute("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation_audit_logs ON audit_logs
        FOR SELECT
        USING (
            organization_id IS NOT NULL
            AND organization_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation_audit_logs ON audit_logs")
    op.execute("ALTER TABLE audit_logs DISABLE ROW LEVEL SECURITY")
    op.execute("DROP TRIGGER IF EXISTS trg_immutable_audit_logs ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS forbid_audit_mutation()")
