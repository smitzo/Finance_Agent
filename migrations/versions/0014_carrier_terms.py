"""Agreed extra charges and volumetric weight.

Bills carry their extra charges, contracts the agreed ones and the volumetric
divisor, shipments the services used and the volume. All optional: existing
rows keep their meaning.
"""
import sqlalchemy as sa
from alembic import op

revision = "0014_carrier_terms"
down_revision = "0013_bill_number_index"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("freight_bills", sa.Column("extra_charges", sa.JSON(), nullable=True))
    op.add_column("carrier_contracts", sa.Column("extra_charges", sa.JSON(), nullable=True))
    op.add_column("carrier_contracts", sa.Column("volumetric_divisor", sa.Float(), nullable=True))
    op.add_column("shipments", sa.Column("extra_services", sa.JSON(), nullable=True))
    op.add_column("shipments", sa.Column("volume_m3", sa.Float(), nullable=True))


def downgrade():
    op.drop_column("shipments", "volume_m3")
    op.drop_column("shipments", "extra_services")
    op.drop_column("carrier_contracts", "volumetric_divisor")
    op.drop_column("carrier_contracts", "extra_charges")
    op.drop_column("freight_bills", "extra_charges")
