"""
Duplicate-invoice matching shared by intake, bill edits and the audit.

Two bills are the same invoice when their bill numbers match once case and
punctuation are ignored and they come from the same carrier. "Same carrier"
means equal carrier IDs when both bills have one; otherwise the carrier names
must match once case, punctuation, M/s prefixes and legal suffixes are
ignored. A bill's names are its printed carrier name and, when its carrier is
known, that carrier's name on record, so "M/s Atlas Freight", "Atlas Freight
Pvt Ltd" and a bill filed under the Atlas Freight carrier ID all agree.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.rules import carrier_name_key, normalize_bill_number
from app.models.db_models import Carrier, FreightBill, FreightBillStatus


@dataclass(frozen=True)
class CarrierIdentity:
    """Who issued a bill, as far as duplicate detection can tell."""

    carrier_id: str | None
    name_keys: frozenset[str]

    @classmethod
    def of(cls, carrier_id: str | None, *names: str | None) -> "CarrierIdentity":
        keys = frozenset(k for k in (carrier_name_key(n) for n in names) if k)
        return cls(carrier_id or None, keys)

    def same_as(self, other: "CarrierIdentity") -> bool:
        if self.carrier_id and other.carrier_id:
            return self.carrier_id == other.carrier_id
        return bool(self.name_keys & other.name_keys)


async def carrier_identity(
    db: AsyncSession, tenant_id: str, carrier_id: str | None, printed_name: str | None,
) -> CarrierIdentity:
    """The identity of an incoming bill, adding the carrier's name on record when its ID is known."""
    record_name = None
    if carrier_id:
        record_name = (await db.execute(select(Carrier.name).where(
            Carrier.tenant_id == tenant_id, Carrier.id == carrier_id,
        ))).scalar_one_or_none()
    return CarrierIdentity.of(carrier_id, printed_name, record_name)


def normalized_column(column):
    """A number without case or punctuation, written exactly as the expression indexes on
    bill numbers and lorry receipts (inline constants, not bind parameters, so the planner
    can match them)."""
    return func.regexp_replace(
        func.upper(column), literal_column("'[^A-Z0-9]'"), literal_column("''"), literal_column("'g'"),
    )


async def find_duplicate_bills(
    db: AsyncSession,
    tenant_id: str,
    bill_number: str | None,
    carrier: CarrierIdentity,
    *,
    exclude_bill_id: str | None = None,
    include_rejected: bool = True,
    extra_conditions: tuple = (),
) -> list[str]:
    """IDs of the bills with the same normalized number from the same carrier, oldest first."""
    normalized = normalize_bill_number(bill_number)
    if not normalized:
        return []
    query = (
        select(FreightBill.id, FreightBill.carrier_id, FreightBill.carrier_name, Carrier.name)
        .outerjoin(Carrier, and_(Carrier.tenant_id == FreightBill.tenant_id, Carrier.id == FreightBill.carrier_id))
        .where(FreightBill.tenant_id == tenant_id, normalized_column(FreightBill.bill_number) == normalized, *extra_conditions)
    )
    if exclude_bill_id:
        query = query.where(FreightBill.id != exclude_bill_id)
    if not include_rejected:
        query = query.where(FreightBill.status != FreightBillStatus.rejected)
    rows = (await db.execute(query.order_by(FreightBill.created_at.asc(), FreightBill.id.asc()))).all()
    return [
        bill_id for bill_id, carrier_id, printed_name, record_name in rows
        if carrier.same_as(CarrierIdentity.of(carrier_id, printed_name, record_name))
    ]
