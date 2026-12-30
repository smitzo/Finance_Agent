"""
Audit context from PostgreSQL, the system of record.

Every fact that decides money (carrier, contracts, shipment, BOLs, prior bills
on the shipment, duplicates) is read here, so reference-data edits apply
immediately and outcomes do not depend on which worker finishes first. Facts for all lines of a bill are read
together, so a long bill needs no more queries than a short one.

"Earlier" means ingested earlier: ordered by (created_at, id). A later bill is
the duplicate or the over-bill, never the bill that arrived first. Within one
bill, an earlier line counts as billed before a later one.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import Row, and_, or_, select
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
from app.agent.rules import normalize_bill_number, pick_rate_row, rating_weight
from app.services.duplicates import CarrierIdentity, find_duplicate_bills, normalized_column
from app.tenancy import normalize_tenant_id


@dataclass
class LineContext:
    """What our records say about one line."""
    bill: dict                          # the bill with this line's shipment, weight and charges
    contracts: list[dict] = field(default_factory=list)
    shipment: dict | None = None
    bols: list[dict] = field(default_factory=list)
    prior_bill_ids: list[str] = field(default_factory=list)
    prior_lines: list[int] = field(default_factory=list)   # earlier lines of this bill on the same shipment
    prior_billed_weight: float = 0.0
    prior_extra_charges: dict[str, float] = field(default_factory=dict)
    lr_billed_on: list[str] = field(default_factory=list)

    def claimed_before(self, claim: "Claim") -> None:
        if claim.bill_id is None:
            self.prior_lines.append(claim.line_number)
        elif claim.bill_id not in self.prior_bill_ids:
            self.prior_bill_ids.append(claim.bill_id)
        self.prior_billed_weight += claim.weight
        for kind, amount in claim.extras:
            self.prior_extra_charges[kind] = self.prior_extra_charges.get(kind, 0.0) + amount


@dataclass
class Claim:
    """A line that already bills a shipment; ``bill_id`` is None for the bill being audited."""
    bill_id: str | None
    line_number: int
    shipment_reference: str | None
    lr_number: str
    weight: float
    extras: list[tuple[str, float]]

    @property
    def label(self) -> str:
        return self.bill_id or f"line {self.line_number} of this bill"


@dataclass
class AuditContext:
    carrier: dict | None = None
    duplicate_bill_ids: list[str] = field(default_factory=list)
    lines: list[LineContext] = field(default_factory=list)


def line_bills(bill: dict) -> list[dict]:
    """The bill once per line, each with that line's shipment, weight and charges."""
    header = {key: value for key, value in bill.items() if key != "lines"}
    return [{**header, **line} for line in bill.get("lines") or [{"line_number": 1}]]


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


def contracts_for_lane(contracts: list[dict], bill: dict, shipment: dict | None, bols: list[dict]) -> list[dict]:
    """Contracts pricing the line's lane, each with the row for the shipment's weight (None when no slab covers it)."""
    results = []
    for contract in contracts:
        lane_rows = [row for row in contract["rate_card"] if row.get("lane") == bill["lane"]]
        if lane_rows:
            weight = rating_weight(bill, shipment, bols, contract)
            results.append({**contract, "rate_card": lane_rows, "matched_rate_row": pick_rate_row(lane_rows, weight)})
    return results


def _earlier_than(bill: Row):
    return or_(
        FreightBill.created_at < bill.created_at,
        and_(FreightBill.created_at == bill.created_at, FreightBill.id < bill.id),
    )


async def _shipments(db: AsyncSession, tenant_id: str, references: set[str]) -> dict[str, tuple[dict, list[dict]]]:
    """Shipment and its BOLs by ID, with the name of the carrier it was booked with."""
    if not references:
        return {}
    rows = (await db.execute(
        select(Shipment, Carrier.name)
        .outerjoin(Carrier, and_(Carrier.tenant_id == Shipment.tenant_id, Carrier.id == Shipment.carrier_id))
        .where(Shipment.tenant_id == tenant_id, Shipment.id.in_(references))
    )).all()
    found = {s.id: ({**shipment_dict(s), "carrier_name": name}, []) for s, name in rows}
    if found:
        for bol in (await db.execute(select(BillOfLading).where(
            BillOfLading.tenant_id == tenant_id, BillOfLading.shipment_id.in_(found),
        ).order_by(BillOfLading.delivery_date.asc(), BillOfLading.id.asc()))).scalars():
            found[bol.shipment_id][1].append(bol_dict(bol))
    return found


def _claim(bill_id: str, reviewer_decision: str | None, line: FreightBillLine) -> Claim | None:
    """What an earlier line still claims. A bill paid only in part gave up the rest."""
    extras = [(extra["type"], extra["amount"]) for extra in line.extra_charges or []]
    if reviewer_decision == "approve_payable" and line.payable_amount is not None:
        if not line.payable_amount:
            return None
        extras = [(c["type"], c["payable"]) for c in line.charges or [] if c["type"] not in ("base", "fuel")]
    return Claim(bill_id, line.line_number, line.shipment_reference, normalize_bill_number(line.lr_number),
                 float(line.billed_weight_kg or 0), extras)


async def _earlier_claims(
    db: AsyncSession, tenant_id: str, bill_id: str, this_bill: Row | None,
    carrier_id: str | None, references: set[str], receipts: set[str],
) -> list[Claim]:
    """Lines of earlier bills on the same shipments, or from the same carrier with the same lorry receipt."""
    shipment, receipt = FreightBillLine.shipment_reference.in_(references), None
    if receipts and carrier_id:
        receipt = normalized_column(FreightBillLine.lr_number).in_(receipts)
    if receipt is not None:
        # "shipment, or receipt and carrier", with the lines' own conditions together so both indexes apply.
        same = and_(or_(shipment, receipt), or_(shipment, FreightBill.carrier_id == carrier_id))
    elif references:
        same = shipment
    else:
        return []
    query = (
        select(FreightBill.id, FreightBill.reviewer_decision, FreightBillLine)
        .join(FreightBillLine, and_(FreightBillLine.tenant_id == FreightBill.tenant_id,
                                    FreightBillLine.freight_bill_id == FreightBill.id))
        .where(FreightBill.tenant_id == tenant_id, FreightBill.id != bill_id,
               FreightBill.status != FreightBillStatus.rejected, same)
        .order_by(FreightBill.created_at.asc(), FreightBill.id.asc(), FreightBillLine.line_number.asc())
    )
    if this_bill is not None and this_bill.created_at is not None:
        query = query.where(_earlier_than(this_bill))
    claims = [_claim(*row) for row in (await db.execute(query)).all()]
    return [claim for claim in claims if claim]


async def load_audit_context(
    db: AsyncSession,
    tenant_id: str,
    bill_id: str,
    bill: dict,
    carrier_id: str | None,
) -> AuditContext:
    tenant_id = normalize_tenant_id(tenant_id)
    ctx = AuditContext(carrier=await get_carrier(db, tenant_id, carrier_id))
    this_bill = (await db.execute(select(FreightBill.id, FreightBill.created_at).where(
        FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id,
    ))).first()

    bills = line_bills(bill)
    references = {b["shipment_reference"] for b in bills if b.get("shipment_reference")}
    shipments = await _shipments(db, tenant_id, references)
    receipts = {normalize_bill_number(b.get("lr_number")) for b in bills} - {""}
    claims = await _earlier_claims(db, tenant_id, bill_id, this_bill, carrier_id, references, receipts)
    contracts = [contract_dict(cc) for cc in (await db.execute(select(CarrierContract).where(
        CarrierContract.tenant_id == tenant_id, CarrierContract.carrier_id == carrier_id,
    ).order_by(CarrierContract.effective_date.asc(), CarrierContract.id.asc()))).scalars()] if carrier_id else []

    by_shipment: dict[str, list[Claim]] = {}
    by_receipt: dict[str, list[Claim]] = {}

    def record(claim: Claim) -> None:
        if claim.shipment_reference:
            by_shipment.setdefault(claim.shipment_reference, []).append(claim)
        if claim.lr_number:
            by_receipt.setdefault(claim.lr_number, []).append(claim)

    for claim in claims:
        record(claim)
    for number, item in enumerate(bills, start=1):
        line = LineContext(bill=item)
        reference, receipt = item.get("shipment_reference"), normalize_bill_number(item.get("lr_number"))
        line.shipment, line.bols = shipments.get(reference, (None, []))
        for claim in by_shipment.get(reference, []) if reference else []:
            line.claimed_before(claim)
        if receipt and line.shipment is None:
            line.lr_billed_on = list(dict.fromkeys(claim.label for claim in by_receipt.get(receipt, [])))
        if item.get("lane"):
            line.contracts = contracts_for_lane(contracts, item, line.shipment, line.bols)
        ctx.lines.append(line)
        record(Claim(None, item.get("line_number") or number, reference, receipt, float(item.get("billed_weight_kg") or 0),
                     [(extra["type"], extra["amount"]) for extra in item.get("extra_charges") or []]))

    earlier = (_earlier_than(this_bill),) if this_bill is not None and this_bill.created_at is not None else ()
    record_name = ctx.carrier.get("name") if ctx.carrier else None
    duplicates = await find_duplicate_bills(
        db, tenant_id, bill.get("bill_number"),
        CarrierIdentity.of(carrier_id, bill.get("carrier_name"), record_name),
        exclude_bill_id=bill_id, include_rejected=False, extra_conditions=earlier,
    )
    ctx.duplicate_bill_ids = duplicates
    return ctx
