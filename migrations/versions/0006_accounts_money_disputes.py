"""sessions, exact money and dispute resolution

Revision ID: 0006_accounts_money_disputes
Revises: 0005_failed_status_reviewer
Create Date: 2026-12-11
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0006_accounts_money_disputes"
down_revision = "0005_failed_status_reviewer"
branch_labels = None
depends_on = None

MONEY_COLUMNS = ("base_charge", "fuel_surcharge", "gst_amount", "total_amount")


def upgrade() -> None:
    for column in MONEY_COLUMNS:
        op.alter_column(
            "freight_bills", column,
            type_=sa.Numeric(14, 2), existing_type=sa.Float(),
            postgresql_using=f"round({column}::numeric, 2)",
        )
    op.alter_column(
        "freight_bills", "rate_per_kg",
        type_=sa.Numeric(12, 4), existing_type=sa.Float(),
        postgresql_using="round(rate_per_kg::numeric, 4)",
    )
    op.add_column("freight_bills", sa.Column("approved_amount", sa.Numeric(14, 2), nullable=True))
    op.add_column("freight_bills", sa.Column("resolution", sa.String(length=30), nullable=True))
    op.add_column("freight_bills", sa.Column("resolution_notes", sa.Text(), nullable=True))
    op.add_column("freight_bills", sa.Column("resolved_by", sa.String(length=120), nullable=True))
    op.add_column("freight_bills", sa.Column("resolved_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE freight_bills SET approved_amount = total_amount WHERE status = 'approved'")

    op.execute("UPDATE app_users SET role = 'reviewer' WHERE role NOT IN ('viewer', 'reviewer', 'admin')")
    op.alter_column("app_users", "role", server_default="reviewer")

    op.create_table(
        "user_sessions",
        sa.Column("token_hash", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("app_users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=True),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_user_sessions_tenant_user", "user_sessions", ["tenant_id", "user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_sessions_tenant_user", table_name="user_sessions")
    op.drop_table("user_sessions")
    op.alter_column("app_users", "role", server_default="operator")
    for column in ("resolved_at", "resolved_by", "resolution_notes", "resolution", "approved_amount"):
        op.drop_column("freight_bills", column)
    for column in (*MONEY_COLUMNS, "rate_per_kg"):
        op.alter_column("freight_bills", column, type_=sa.Float(), existing_type=sa.Numeric(),
                        postgresql_using=f"{column}::double precision")
