"""v1.0.1 hardening: enforce FORCE ROW LEVEL SECURITY on all tenant-scoped tables (KI-003).

Revision ID: 0005_v101_rls_force
Revises: 0004_phase6_audit
Create Date: 2026-12-24
"""

from alembic import op

revision = "0005_v101_rls_force"
down_revision = "0004_phase6_audit"
branch_labels = None
depends_on = None

TENANT_TABLES = (
    # Phase 3: Identity / Tenancy / RBAC
    "organization_memberships",
    "teams",
    "team_memberships",
    "invitations",
    "roles",
    "user_roles",
    # Phase 4: Commercial / Financial
    "subscriptions",
    "subscription_events",
    "invoices",
    "invoice_lines",
    "payments",
    "ledger_accounts",
    "journal_entries",
    "ledger_lines",
    "idempotency_keys",
    # Phase 5: Platform Services
    "files",
    "notifications",
    "notification_preferences",
    "api_keys",
    "webhook_endpoints",
    "webhook_deliveries",
    # Phase 6: Audit
    "audit_logs",
)


def upgrade() -> None:
    """Apply FORCE ROW LEVEL SECURITY so even table owners cannot bypass tenant policies."""
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE IF EXISTS {table} FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE IF EXISTS {table} NO FORCE ROW LEVEL SECURITY;")
