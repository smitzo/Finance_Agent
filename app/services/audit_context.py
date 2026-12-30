"""
Audit context from PostgreSQL, the system of record.

Every fact that decides money (carrier, contracts, shipment, BOLs, prior bills
on the shipment, duplicates) is read here rather than from the Neo4j
projection, so reference-data edits apply immediately and outcomes do not
depend on which worker finishes first.

"Earlier" means ingested earlier: ordered by (created_at, id). A later bill is
the duplicate or the over-bill, never the bill that arrived first.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import (
    BillOfLading,
    Carrier,
    CarrierContract,
    FreightBill,
    FreightBillLine,
    FreightBillStatus,
    Shipment,
)
from app.agent.rules import pick_rate_row, rating_weight
from app.services.duplicates import CarrierIdentity, find_duplicate_bills
from app.tenancy import normalize_tenant_id


@dataclass
class AuditContext:
    carrier: dict | None = None
    contracts: list[dict] = field(default_factory=list)
    shipment: dict | None = None
    bols: list[dict] = field(default_factory=list)
    prior_bill_ids: list[str] = field(default_factory=list)
    prior_billed_weight: float = 0.0
    prior_extra_charges: dict[str, float] = field(default_factory=dict)
    duplicate_bill_ids: list[str] = field(default_factory=list)


def _f(value) -> float | None:
    return float(value) if value is not None else None


def carrier_dict(c: Carrier) -> dict:
    return {"id": c.id, "type": "carrier", "tenant_id": c.tenant_id, "name": c.name,
            "code": c.carrier_code, "status": c.status}


def contract_dict(cc: CarrierContract) -> dict:
    return {
        "id": cc.id, "type": "contract", "tenant_id": cc.tenant_id, "carrier_id": cc.carrier_id,
        "effective_date": cc.effective_date, "expiry_date": cc.expiry_date, "status": cc.status,
        "notes": cc.notes, "rate_card": cc.rate_card or [],
        "extra_charges": cc.extra_charges or [], "volumetric_divisor": cc.volumetric_divisor,
    }


def shipment_dict(s: Shipment) -> dict:
    return {"id": s.id, "type": "shipment", "tenant_id": s.tenant_id, "carrier_id": s.carrier_id,
            "contract_id": s.contract_id, "lane": s.lane, "shipment_date": s.shipment_date,
            "status": s.status, "total_weight_kg": _f(s.total_weight_kg), "volume_m3": s.volume_m3,
            "extra_services": s.extra_services or [], "notes": s.notes}


def bol_dict(b: BillOfLading) -> dict:
    return {"id": b.id, "type": "bol", "tenant_id": b.tenant_id, "shipment_id": b.shipment_id,
            "delivery_date": b.delivery_date, "actual_weight_kg": _f(b.actual_weight_kg), "notes": b.notes}


async def list_carriers(db: AsyncSession, tenant_id: str) -> list[dict]:
    rows = (await db.execute(
        select(Carrier.id, Carrier.name).where(Carrier.tenant_id == normalize_tenant_id(tenant_id))
    )).all()
    return [{"id": r.id, "name": r.name} for r in rows]


async def get_carrier(db: AsyncSession, tenant_id: str, carrier_id: str | None) -> dict | None:
    if not carrier_id:
        return None
    row = (await db.execute(select(Carrier).where(
        Carrier.tenant_id == normalize_tenant_id(tenant_id), Carrier.id == carrier_id,
    ))).scalars().first()
    return carrier_dict(row) if row else None


async def contracts_for_lane(
    db: AsyncSession, tenant_id: str, carrier_id: str, bill: dict, shipment: dict | None, bols: list[dict],
) -> list[dict]:
    """Contracts pricing the bill's lane, each with the row for the shipment's weight (None when no slab covers it)."""
    rows = (await db.execute(select(CarrierContract).where(
        CarrierContract.tenant_id == normalize_tenant_id(tenant_id),
        CarrierContract.carrier_id == carrier_id,
    ).order_by(CarrierContract.effective_date.asc(), CarrierContract.id.asc()))).scalars().all()
    results = []
    for cc in rows:
        lane_rows = [row for row in cc.rate_card or [] if row.get("lane") == bill["lane"]]
        if lane_rows:
            contract = contract_dict(cc)
            weight = rating_weight(bill, shipment, bols, contract)
            results.append({**contract, "matched_rate_row": pick_rate_row(lane_rows, weight)})
    return results


def _earlier_than(bill: FreightBill):
    return or_(
        FreightBill.created_at < bill.created_at,
        and_(FreightBill.created_at == bill.created_at, FreightBill.id < bill.id),
    )


async def load_audit_context(
    db: AsyncSession,
    tenant_id: str,
    bill_id: str,
    bill: dict,
    carrier_id: str | None,
) -> AuditContext:
    tenant_id = normalize_tenant_id(tenant_id)
    ctx = AuditContext()
    ctx.carrier = await get_carrier(db, tenant_id, carrier_id)

    this_bill = (await db.execute(select(FreightBill).where(
        FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id,
    ))).scalars().first()

    shipment_ref = bill.get("shipment_reference")
    if shipment_ref:
        shipment = (await db.execute(select(Shipment).where(
            Shipment.tenant_id == tenant_id, Shipment.id == shipment_ref,
        ))).scalars().first()
        if shipment:
            booked_with = await get_carrier(db, tenant_id, shipment.carrier_id)
            ctx.shipment = {**shipment_dict(shipment), "carrier_name": (booked_with or {}).get("name")}
            bols = (await db.execute(select(BillOfLading).where(
                BillOfLading.tenant_id == tenant_id, BillOfLading.shipment_id == shipment_ref,
            ).order_by(BillOfLading.delivery_date.asc(), BillOfLading.id.asc()))).scalars().all()
            ctx.bols = [bol_dict(b) for b in bols]

        query = select(FreightBill.id, FreightBillLine.billed_weight_kg, FreightBillLine.extra_charges).join(
            FreightBillLine, and_(FreightBillLine.tenant_id == FreightBill.tenant_id,
                                  FreightBillLine.freight_bill_id == FreightBill.id),
        ).where(
            FreightBill.tenant_id == tenant_id,
            FreightBillLine.shipment_reference == shipment_ref,
            FreightBill.id != bill_id,
            FreightBill.status != FreightBillStatus.rejected,
        )
        if this_bill is not None and this_bill.created_at is not None:
            query = query.where(_earlier_than(this_bill))
        prior = (await db.execute(query.order_by(FreightBill.created_at.asc()))).all()
        ctx.prior_bill_ids = list(dict.fromkeys(r.id for r in prior))
        ctx.prior_billed_weight = float(sum(float(r.billed_weight_kg or 0) for r in prior))
        for extra in (extra for r in prior for extra in r.extra_charges or []):
            ctx.prior_extra_charges[extra["type"]] = ctx.prior_extra_charges.get(extra["type"], 0.0) + extra["amount"]

    if carrier_id and bill.get("lane"):
        ctx.contracts = await contracts_for_lane(db, tenant_id, carrier_id, bill, ctx.shipment, ctx.bols)

    earlier = (_earlier_than(this_bill),) if this_bill is not None and this_bill.created_at is not None else ()
    record_name = ctx.carrier.get("name") if ctx.carrier else None
    duplicates = await find_duplicate_bills(
        db, tenant_id, bill.get("bill_number"),
        CarrierIdentity.of(carrier_id, bill.get("carrier_name"), record_name),
        exclude_bill_id=bill_id, include_rejected=False, extra_conditions=earlier,
    )
    ctx.duplicate_bill_ids = [row.id for row in duplicates]
    return ctx
