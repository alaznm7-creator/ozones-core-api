"""v1.0.5: transaction-local API-key rate lookup policy and webhook worker lease.

Revision ID: 0008_v105_rate_limit_outbox
Revises: 0007_v104_webhook_outbox
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_v105_rate_limit_outbox"
down_revision = "0007_v104_webhook_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "webhook_deliveries",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_webhook_deliveries_lease_expires_at",
        "webhook_deliveries",
        ["lease_expires_at"],
    )
    # v1.0.4 rows may already be `enqueued`/`delivering` but have no lease column value.
    # Re-queue them once after upgrade so the recovery poller can safely claim them.
    op.execute(
        """
        UPDATE webhook_deliveries
        SET status = 'pending_retry',
            next_retry_at = COALESCE(next_retry_at, CURRENT_TIMESTAMP),
            lease_expires_at = NULL
        WHERE status IN ('enqueued', 'delivering')
          AND lease_expires_at IS NULL
        """
    )

    # This SELECT policy is intentionally restricted to one exact, transaction-local key hash.
    # It exposes only the row already identified by its non-reversible hash to the rate resolver;
    # normal tenant-scoped API-key operations continue using tenant_isolation_api_keys.
    op.execute(
        """
        CREATE POLICY api_key_rate_limit_hash_lookup ON api_keys
        FOR SELECT
        USING (
            key_hash = NULLIF(current_setting('app.api_key_lookup_hash', true), '')
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS api_key_rate_limit_hash_lookup ON api_keys")
    op.drop_index("ix_webhook_deliveries_lease_expires_at", table_name="webhook_deliveries")
    op.drop_column("webhook_deliveries", "lease_expires_at")
