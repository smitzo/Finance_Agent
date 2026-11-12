"""scope record identifiers per workspace

Carriers, contracts, shipments, bills of lading and freight bills are keyed by
``(tenant_id, id)``, and the references between them include the tenant, so
two workspaces can use the same identifiers and a row can never reference
another workspace's record.

Revision ID: 0007_tenant_scoped_identifiers
Revises: 0006_accounts_money_disputes
Create Date: 2026-12-11
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0007_tenant_scoped_identifiers"
down_revision = "0006_accounts_money_disputes"
branch_labels = None
depends_on = None

TABLES = ("carriers", "carrier_contracts", "shipments", "bills_of_lading", "freight_bills")

# (table, old constraint, new constraint, local columns, referenced table)
FOREIGN_KEYS = (
    ("carrier_contracts", "carrier_contracts_carrier_id_fkey", "fk_carrier_contracts_carrier", "carrier_id", "carriers"),
    ("shipments", "shipments_carrier_id_fkey", "fk_shipments_carrier", "carrier_id", "carriers"),
    ("shipments", "shipments_contract_id_fkey", "fk_shipments_contract", "contract_id", "carrier_contracts"),
    ("bills_of_lading", "bills_of_lading_shipment_id_fkey", "fk_bills_of_lading_shipment", "shipment_id", "shipments"),
    ("audit_logs", "audit_logs_freight_bill_id_fkey", "fk_audit_logs_freight_bill", "freight_bill_id", "freight_bills"),
)


def _assert_same_tenant_references() -> None:
    """Refuse to migrate if a row references another workspace's record."""
    bind = op.get_bind()
    for table, _old, _new, column, target in FOREIGN_KEYS:
        mismatched = bind.execute(sa.text(
            f"SELECT count(*) FROM {table} t JOIN {target} r ON r.id = t.{column} "
            f"WHERE r.tenant_id <> t.tenant_id"
        )).scalar_one()
        if mismatched:
            raise RuntimeError(
                f"{mismatched} row(s) in {table}.{column} reference a {target} row of another tenant; "
                "fix them before upgrading"
            )


def upgrade() -> None:
    _assert_same_tenant_references()
    for table, old, _new, _column, _target in FOREIGN_KEYS:
        op.drop_constraint(old, table, type_="foreignkey")
    for table in TABLES:
        op.drop_constraint(f"{table}_pkey", table, type_="primary")
        op.create_primary_key(f"pk_{table}", table, ["tenant_id", "id"])
    for table, _old, new, column, target in FOREIGN_KEYS:
        op.create_foreign_key(new, table, target, ["tenant_id", column], ["tenant_id", "id"])


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        shared = bind.execute(sa.text(
            f"SELECT count(*) FROM (SELECT id FROM {table} GROUP BY id HAVING count(*) > 1) d"
        )).scalar_one()
        if shared:
            raise RuntimeError(f"{shared} {table} ID(s) are used by more than one tenant; cannot restore global keys")
    for table, _old, new, _column, _target in FOREIGN_KEYS:
        op.drop_constraint(new, table, type_="foreignkey")
    for table in TABLES:
        op.drop_constraint(f"pk_{table}", table, type_="primary")
        op.create_primary_key(f"{table}_pkey", table, ["id"])
    for table, old, _new, column, target in FOREIGN_KEYS:
        op.create_foreign_key(old, table, target, [column], ["id"])
