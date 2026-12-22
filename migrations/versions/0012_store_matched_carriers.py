"""Store the carrier each audit matched from the printed carrier name.

Audits used to resolve a printed carrier name to a known carrier without
saving it, so later duplicate checks, carrier filters and per-carrier totals
never saw the bill's carrier. This backfills ``carrier_id`` from the latest
``carrier_name_matched`` audit event of each finished bill, when that carrier
still exists and no other bill from it already holds the same bill number
(only the earliest such bill gets it, as the unique key allows one). Bills
that are pending or being audited are skipped; their audit stores the match.
"""
from alembic import op

revision = "0012_store_matched_carriers"
down_revision = "0011_drop_feedback"
branch_labels = None
depends_on = None


BACKFILL = """
        WITH latest_match AS (
            SELECT DISTINCT ON (a.tenant_id, a.freight_bill_id)
                   a.tenant_id, a.freight_bill_id AS bill_id,
                   a.detail ->> 'matched_to' AS carrier_id, a.detail ->> 'method' AS method
            FROM audit_logs a
            WHERE a.event = 'carrier_name_matched' AND a.detail ->> 'matched_to' IS NOT NULL
            ORDER BY a.tenant_id, a.freight_bill_id, a.created_at DESC, a.id DESC
        ),
        candidates AS (
            SELECT b.tenant_id, b.id, b.bill_number, b.carrier_name, m.carrier_id, m.method,
                   row_number() OVER (
                       PARTITION BY b.tenant_id, m.carrier_id, b.bill_number ORDER BY b.created_at, b.id
                   ) AS position
            FROM freight_bills b
            JOIN latest_match m ON m.tenant_id = b.tenant_id AND m.bill_id = b.id
            JOIN carriers c ON c.tenant_id = b.tenant_id AND c.id = m.carrier_id
            WHERE b.carrier_id IS NULL AND b.status NOT IN ('pending', 'processing')
        )
        UPDATE freight_bills b
        SET carrier_id = c.carrier_id,
            evidence = (
                COALESCE(b.evidence::jsonb, '{}'::jsonb)
                || jsonb_build_object('carrier_match', jsonb_build_object(
                    'carrier_id', c.carrier_id, 'printed_name', c.carrier_name,
                    'method', c.method, 'backfilled', true))
            )::json
        FROM candidates c
        WHERE b.tenant_id = c.tenant_id AND b.id = c.id AND c.position = 1
          AND NOT EXISTS (
              SELECT 1 FROM freight_bills h
              WHERE h.tenant_id = c.tenant_id AND h.carrier_id = c.carrier_id AND h.bill_number = c.bill_number
          )
"""


def upgrade():
    op.execute(BACKFILL)


def downgrade():
    op.execute(
        """
        UPDATE freight_bills
        SET carrier_id = NULL, evidence = (evidence::jsonb - 'carrier_match')::json
        WHERE evidence::jsonb -> 'carrier_match' ->> 'backfilled' = 'true'
          AND carrier_id = evidence::jsonb -> 'carrier_match' ->> 'carrier_id'
        """
    )
