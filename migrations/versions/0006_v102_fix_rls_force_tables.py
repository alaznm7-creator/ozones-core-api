"""v1.0.2 fix: apply ENABLE & FORCE ROW LEVEL SECURITY using exact real table names (fixes 0005 mismatch).

Revision ID: 0006_v102_rls_tables
Revises: 0005_v101_rls_force
Create Date: 2026-12-24
"""

from alembic import op

revision = "0006_v102_rls_tables"
down_revision = "0005_v101_rls_force"
branch_labels = None
depends_on = None

# Exact __tablename__ values verified against all ORM models in app/modules/*/models.py
EXACT_TENANT_TABLES = (
    # Phase 3: Identity / Tenancy / RBAC
    "organization_memberships",
    "teams",
    "team_members",  # fixed from 'team_memberships'
    "organization_invitations",  # fixed from 'invitations'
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
    "stored_files",  # fixed from 'files'
    "notifications",
    "notification_preferences",
    "email_delivery_logs",  # previously omitted
    "api_keys",
    "webhook_endpoints",
    "webhook_deliveries",
    # Phase 6: Audit
    "audit_logs",
)


def upgrade() -> None:
    """Explicitly ENABLE and FORCE ROW LEVEL SECURITY on every verified tenant-scoped table."""
    for table in EXACT_TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    for table in EXACT_TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
