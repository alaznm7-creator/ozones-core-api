"""v1.0.4: add Transactional Outbox retry/idempotency columns to webhook_deliveries.

Revision ID: 0007_v104_webhook_outbox
Revises: 0006_v102_rls_tables
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_v104_webhook_outbox"
down_revision = "0006_v102_rls_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "webhook_deliveries",
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
    )
    op.add_column(
        "webhook_deliveries",
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "webhook_deliveries",
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        "uq_webhook_delivery_endpoint_event",
        "webhook_deliveries",
        ["endpoint_id", "event_id"],
    )
    op.create_index(
        "ix_webhook_deliveries_status_next_retry",
        "webhook_deliveries",
        ["status", "next_retry_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_webhook_deliveries_status_next_retry", table_name="webhook_deliveries")
    op.drop_constraint("uq_webhook_delivery_endpoint_event", "webhook_deliveries", type_="unique")
    op.drop_column("webhook_deliveries", "delivered_at")
    op.drop_column("webhook_deliveries", "next_retry_at")
    op.drop_column("webhook_deliveries", "max_attempts")
