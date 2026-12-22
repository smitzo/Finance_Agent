"""Index duplicate lookups; drop two indexes that longer ones already cover.

Duplicate checks (intake, edits, every audit) compare the bill number with
case and punctuation removed; without an index on that expression each check
read every bill in the workspace. ``ix_freight_bills_tenant_shipment`` is a
prefix of ``ix_freight_bills_tenant_shipment_created``, and
``ix_freight_bills_tenant_id`` a prefix of the primary key ``(tenant_id, id)``,
so both only cost writes and space.
"""
import sqlalchemy as sa
from alembic import op

revision = "0013_bill_number_index"
down_revision = "0012_store_matched_carriers"
branch_labels = None
depends_on = None

NORMALIZED_NUMBER = "regexp_replace(upper(bill_number), '[^A-Z0-9]', '', 'g')"


def upgrade():
    op.create_index(
        "ix_freight_bills_tenant_bill_number_norm", "freight_bills", ["tenant_id", sa.text(NORMALIZED_NUMBER)],
    )
    op.drop_index("ix_freight_bills_tenant_shipment", table_name="freight_bills")
    op.drop_index("ix_freight_bills_tenant_id", table_name="freight_bills")


def downgrade():
    op.create_index("ix_freight_bills_tenant_id", "freight_bills", ["tenant_id"])
    op.create_index("ix_freight_bills_tenant_shipment", "freight_bills", ["tenant_id", "shipment_reference"])
    op.drop_index("ix_freight_bills_tenant_bill_number_norm", table_name="freight_bills")
