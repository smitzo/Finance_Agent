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

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.rules import normalize_bill_number
from app.models.db_models import (
    BillOfLading,
    Carrier,
    CarrierContract,
    FreightBill,
    FreightBillStatus,
    Shipment,
)
from app.tenancy import normalize_tenant_id


@dataclass
class AuditContext:
    carrier: dict | None = None
    contracts: list[dict] = field(default_factory=list)
    shipment: dict | None = None
    bols: list[dict] = field(default_factory=list)
    prior_bill_ids: list[str] = field(default_factory=list)
    prior_billed_weight: float = 0.0
    duplicate_bill_ids: list[str] = field(default_factory=list)


def _f(value) -> float | None:
    return float(value) if value is not None else None


def carrier_dict(c: Carrier) -> dict:
    return {"id": c.id, "type": "carrier", "tenant_id": c.tenant_id, "name": c.name,
            "code": c.carrier_code, "status": c.status}


def contract_dict(cc: CarrierContract, rate_row: dict | None = None) -> dict:
    data = {
        "id": cc.id, "type": "contract", "tenant_id": cc.tenant_id, "carrier_id": cc.carrier_id,
        "effective_date": cc.effective_date, "expiry_date": cc.expiry_date, "status": cc.status,
        "notes": cc.notes, "rate_card": cc.rate_card or [],
    }
    if rate_row is not None:
        data["matched_rate_row"] = rate_row
    return data


def shipment_dict(s: Shipment) -> dict:
    return {"id": s.id, "type": "shipment", "tenant_id": s.tenant_id, "carrier_id": s.carrier_id,
            "contract_id": s.contract_id, "lane": s.lane, "shipment_date": s.shipment_date,
            "status": s.status, "total_weight_kg": _f(s.total_weight_kg), "notes": s.notes}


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


async def contracts_for_lane(db: AsyncSession, tenant_id: str, carrier_id: str, lane: str) -> list[dict]:
    rows = (await db.execute(select(CarrierContract).where(
        CarrierContract.tenant_id == normalize_tenant_id(tenant_id),
        CarrierContract.carrier_id == carrier_id,
    ).order_by(CarrierContract.effective_date.asc(), CarrierContract.id.asc()))).scalars().all()
    results = []
    for cc in rows:
        for row in cc.rate_card or []:
            if row.get("lane") == lane:
                results.append(contract_dict(cc, row))
                break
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

    if carrier_id and bill.get("lane"):
        ctx.contracts = await contracts_for_lane(db, tenant_id, carrier_id, bill["lane"])

    this_bill = (await db.execute(select(FreightBill).where(
        FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id,
    ))).scalars().first()

    shipment_ref = bill.get("shipment_reference")
    if shipment_ref:
        shipment = (await db.execute(select(Shipment).where(
            Shipment.tenant_id == tenant_id, Shipment.id == shipment_ref,
        ))).scalars().first()
        if shipment:
            ctx.shipment = shipment_dict(shipment)
            bols = (await db.execute(select(BillOfLading).where(
                BillOfLading.tenant_id == tenant_id, BillOfLading.shipment_id == shipment_ref,
            ).order_by(BillOfLading.delivery_date.asc(), BillOfLading.id.asc()))).scalars().all()
            ctx.bols = [bol_dict(b) for b in bols]

        query = select(FreightBill.id, FreightBill.billed_weight_kg).where(
            FreightBill.tenant_id == tenant_id,
            FreightBill.shipment_reference == shipment_ref,
            FreightBill.id != bill_id,
            FreightBill.status != FreightBillStatus.rejected,
        )
        if this_bill is not None and this_bill.created_at is not None:
            query = query.where(_earlier_than(this_bill))
        prior = (await db.execute(query.order_by(FreightBill.created_at.asc()))).all()
        ctx.prior_bill_ids = [r.id for r in prior]
        ctx.prior_billed_weight = float(sum(float(r.billed_weight_kg or 0) for r in prior))

    normalized = normalize_bill_number(bill.get("bill_number"))
    if normalized:
        dup_query = select(FreightBill.id, FreightBill.carrier_id, FreightBill.carrier_name).where(
            FreightBill.tenant_id == tenant_id,
            FreightBill.id != bill_id,
            FreightBill.status != FreightBillStatus.rejected,
            func.regexp_replace(func.upper(FreightBill.bill_number), "[^A-Z0-9]", "", "g") == normalized,
        )
        if this_bill is not None and this_bill.created_at is not None:
            dup_query = dup_query.where(_earlier_than(this_bill))
        incoming_name = (bill.get("carrier_name") or "").strip().lower()
        for row in (await db.execute(dup_query)).all():
            if carrier_id and row.carrier_id:
                same = row.carrier_id == carrier_id
            else:
                same = bool(incoming_name) and (row.carrier_name or "").strip().lower() == incoming_name
            if same:
                ctx.duplicate_bill_ids.append(row.id)
    return ctx
