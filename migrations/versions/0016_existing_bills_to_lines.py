"""Give every existing bill its one line.

Copies each bill's own shipment, weight and charges. Bills that already have a
line are left alone, so running it again changes nothing.
"""
import sqlalchemy as sa
from alembic import op

revision = "0016_existing_bills_to_lines"
down_revision = "0015_bill_lines"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    connection.execute(sa.text("""
        INSERT INTO freight_bill_lines (
            tenant_id, freight_bill_id, line_number, shipment_reference, lane, billed_weight_kg,
            rate_per_kg, billing_unit, base_charge, fuel_surcharge, extra_charges
        )
        SELECT tenant_id, id, 1, shipment_reference, lane, billed_weight_kg,
               rate_per_kg, billing_unit, base_charge, fuel_surcharge, extra_charges
        FROM freight_bills b
        WHERE NOT EXISTS (
            SELECT 1 FROM freight_bill_lines l WHERE l.tenant_id = b.tenant_id AND l.freight_bill_id = b.id
        )
    """))


def downgrade():
    """Nothing to undo: the bills were not changed, and 0015 drops the lines."""
