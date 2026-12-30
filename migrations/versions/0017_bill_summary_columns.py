"""Store what lists and the dashboard show of a bill's evidence; index lorry receipts.

The evidence of a long bill is hundreds of kilobytes, read only to show its
issues and payable amount. Both are now columns, filled here from the saved
evidence of existing bills.

Also drops four indexes no query needs: shipment lookups use the lines, and
the others start with the tenant, as another index of the same table does.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0017_bill_summary_columns"
down_revision = "0016_existing_bills_to_lines"
branch_labels = None
depends_on = None

NORMALIZED_RECEIPT = "regexp_replace(upper(lr_number), '[^A-Z0-9]', '', 'g')"


def upgrade():
    op.add_column("freight_bills", sa.Column("payable_amount", sa.Numeric(14, 2), nullable=True))
    op.add_column("freight_bills", sa.Column("issues", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("freight_bills", sa.Column("issue_codes", ARRAY(sa.Text()), nullable=False, server_default="{}"))
    # Errors before warnings, each in saved order; the first 20 with their text, every code.
    op.execute("""
        UPDATE freight_bills b
        SET payable_amount = CAST(b.evidence->'settlement'->>'payable' AS numeric),
            issues = COALESCE(found.issues, '[]'::json),
            issue_codes = COALESCE(found.codes, '{}')
        FROM (
            SELECT tenant_id, id,
                   json_agg(issue ORDER BY place) FILTER (WHERE code IS NOT NULL AND place <= 20) AS issues,
                   array_agg(code ORDER BY place) FILTER (WHERE code IS NOT NULL) AS codes
            FROM (
                SELECT s.tenant_id, s.id, f.value->>'code' AS code,
                       row_number() OVER (PARTITION BY s.tenant_id, s.id
                                          ORDER BY f.value->>'severity' <> 'error', f.number) AS place,
                       CASE WHEN COALESCE(f.value->>'line', '0') = '0'
                            THEN json_build_object('code', f.value->'code', 'severity', f.value->'severity',
                                                   'message', f.value->'message')
                            ELSE json_build_object('code', f.value->'code', 'severity', f.value->'severity',
                                                   'message', f.value->'message', 'line', f.value->'line')
                       END AS issue
                FROM freight_bills s
                LEFT JOIN LATERAL json_array_elements(
                    CASE WHEN json_typeof(s.evidence->'findings') = 'array' THEN s.evidence->'findings' ELSE '[]'::json END
                ) WITH ORDINALITY AS f(value, number) ON f.value->>'severity' IN ('error', 'warn')
                WHERE json_typeof(s.evidence) = 'object'
            ) numbered
            GROUP BY tenant_id, id
        ) found
        WHERE b.tenant_id = found.tenant_id AND b.id = found.id
    """)
    op.create_index("ix_freight_bill_lines_receipt", "freight_bill_lines", ["tenant_id", sa.text(NORMALIZED_RECEIPT)])
    op.drop_index("ix_freight_bills_tenant_shipment_created", table_name="freight_bills")
    op.drop_index("ix_freight_bills_tenant_workflow_status", table_name="freight_bills")
    op.drop_index("ix_partner_firms_tenant_type", table_name="partner_firms")
    op.drop_index("ix_companies_tenant_status", table_name="companies")


def downgrade():
    op.create_index("ix_companies_tenant_status", "companies", ["tenant_id", "status"])
    op.create_index("ix_partner_firms_tenant_type", "partner_firms", ["tenant_id", "firm_type"])
    op.create_index("ix_freight_bills_tenant_workflow_status", "freight_bills", ["tenant_id", "workflow_type", "status"])
    op.create_index("ix_freight_bills_tenant_shipment_created", "freight_bills",
                    ["tenant_id", "shipment_reference", "created_at"])
    op.drop_index("ix_freight_bill_lines_receipt", table_name="freight_bill_lines")
    op.drop_column("freight_bills", "issue_codes")
    op.drop_column("freight_bills", "issues")
    op.drop_column("freight_bills", "payable_amount")
