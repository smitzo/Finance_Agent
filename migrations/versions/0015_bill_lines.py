"""One bill, many lorry receipts.

A bill gets one line per lorry receipt, each with its own shipment, weight and
charges, and room for the audit's result. The bill's own columns stay as the
totals.
"""
import sqlalchemy as sa
from alembic import op

revision = "0015_bill_lines"
down_revision = "0014_carrier_terms"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def upgrade():
    op.add_column("freight_bills", sa.Column("line_count", sa.Integer(), nullable=False, server_default="1"))
    op.create_table(
        "freight_bill_lines",
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("freight_bill_id", sa.String(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("lr_number", sa.String(60), nullable=True),
        sa.Column("vehicle_number", sa.String(20), nullable=True),
        sa.Column("shipment_reference", sa.String(), nullable=True),
        sa.Column("lane", sa.String(30), nullable=True),
        sa.Column("billed_weight_kg", sa.Float(), nullable=True),
        sa.Column("rate_per_kg", sa.Numeric(12, 4), nullable=True),
        sa.Column("billing_unit", sa.String(20), nullable=True),
        sa.Column("base_charge", MONEY, nullable=True),
        sa.Column("fuel_surcharge", MONEY, nullable=True),
        sa.Column("extra_charges", sa.JSON(), nullable=True),
        sa.Column("contract_id", sa.String(), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("payable_amount", MONEY, nullable=True),
        sa.Column("disputed_amount", MONEY, nullable=True),
        sa.Column("held_amount", MONEY, nullable=True),
        sa.Column("unverified_amount", MONEY, nullable=True),
        sa.Column("charges", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("tenant_id", "freight_bill_id", "line_number", name="pk_freight_bill_lines"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "freight_bill_id"], ["freight_bills.tenant_id", "freight_bills.id"],
            name="fk_freight_bill_lines_bill", ondelete="CASCADE",
        ),
    )
    op.create_index("ix_freight_bill_lines_shipment", "freight_bill_lines", ["tenant_id", "shipment_reference"])


def downgrade():
    op.drop_table("freight_bill_lines")
    op.drop_column("freight_bills", "line_count")
