"""failed status and reviewer attribution

Revision ID: 0005_failed_status_reviewer
Revises: 0004_worker_observability
Create Date: 2026-12-11
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0005_failed_status_reviewer"
down_revision = "0004_worker_observability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE freightbillstatus ADD VALUE IF NOT EXISTS 'failed'")
    op.add_column("freight_bills", sa.Column("reviewed_by", sa.String(length=120), nullable=True))
    op.create_index(
        "ix_freight_bills_tenant_shipment_created",
        "freight_bills",
        ["tenant_id", "shipment_reference", "created_at"],
    )


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value; map failed rows back to review.
    op.execute("UPDATE freight_bills SET status = 'awaiting_review' WHERE status = 'failed'")
    op.drop_index("ix_freight_bills_tenant_shipment_created", table_name="freight_bills")
    op.drop_column("freight_bills", "reviewed_by")
