"""Versioned scoring policy and indexed review-priority score."""
from alembic import op
import sqlalchemy as sa

revision = "0009_scoring_policy"
down_revision = "0008_email_signin_roles_sso"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("scoring_policy_versions",
                    sa.Column("tenant_id", sa.String(64), primary_key=True),
                    sa.Column("version", sa.Integer(), primary_key=True),
                    sa.Column("config", sa.JSON(), nullable=False),
                    sa.Column("created_by", sa.String(120), nullable=False),
                    sa.Column("reason", sa.Text(), nullable=False),
                    sa.Column("created_at", sa.DateTime(), nullable=False))
    op.add_column("freight_bills", sa.Column("risk_score", sa.Integer(), nullable=True))
    op.create_index("ix_freight_bills_tenant_risk", "freight_bills", ["tenant_id", "status", "risk_score"])


def downgrade():
    op.drop_index("ix_freight_bills_tenant_risk", table_name="freight_bills")
    op.drop_column("freight_bills", "risk_score")
    op.drop_table("scoring_policy_versions")
