"""A bill's lines, one per lorry receipt, and the totals the bill keeps of them."""

from __future__ import annotations

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import LINE_INPUT_FIELDS, FreightBill, FreightBillLine

SUMMED = ("billed_weight_kg", "base_charge", "fuel_surcharge")
# On the bill only when every line agrees; otherwise the lines are the only answer.
SHARED = ("shipment_reference", "lane", "rate_per_kg", "billing_unit")


def line_values(line: FreightBillLine) -> dict:
    return {field: getattr(line, field) for field in LINE_INPUT_FIELDS}


def header_totals(lines: list[dict]) -> dict:
    """The bill's own columns for these lines. A single line is simply repeated."""
    if len(lines) == 1:
        return {**{field: lines[0].get(field) for field in FreightBill.LINE_FIELDS_ON_BILL}, "line_count": 1}
    totals: dict = {field: round(sum(float(line.get(field) or 0) for line in lines), 3) for field in SUMMED}
    for field in SHARED:
        values = {line.get(field) for line in lines}
        totals[field] = values.pop() if len(values) == 1 else None
    totals["billing_unit"] = totals["billing_unit"] or "mixed"
    extras: dict[str, float] = {}
    for extra in (extra for line in lines for extra in line.get("extra_charges") or []):
        extras[extra["type"]] = round(extras.get(extra["type"], 0.0) + extra["amount"], 2)
    totals["extra_charges"] = [{"type": kind, "amount": amount} for kind, amount in extras.items()] or None
    totals["line_count"] = len(lines)
    return totals


def has_line(*conditions):
    """Bills with at least one line matching; the bill's own shipment and lane may be empty."""
    return exists().where(
        FreightBillLine.tenant_id == FreightBill.tenant_id, FreightBillLine.freight_bill_id == FreightBill.id, *conditions,
    ).correlate(FreightBill)  # also right in a query that joins the lines itself


async def load_lines(db: AsyncSession, tenant_id: str, bill_id: str) -> list[FreightBillLine]:
    return list((await db.execute(
        select(FreightBillLine)
        .where(FreightBillLine.tenant_id == tenant_id, FreightBillLine.freight_bill_id == bill_id)
        .order_by(FreightBillLine.line_number)
    )).scalars())


def mirror_single_line(fb: FreightBill, line: FreightBillLine) -> None:
    """A one-line bill's line repeats the bill's own columns after a correction."""
    for field in FreightBill.LINE_FIELDS_ON_BILL:
        setattr(line, field, getattr(fb, field))


async def replace_lines(db: AsyncSession, fb: FreightBill, lines: list[dict]) -> list[FreightBillLine]:
    """Swap a bill's lines and refresh the totals it keeps of them."""
    await db.execute(delete(FreightBillLine).where(
        FreightBillLine.tenant_id == fb.tenant_id, FreightBillLine.freight_bill_id == fb.id,
    ))
    rows = [FreightBillLine(tenant_id=fb.tenant_id, freight_bill_id=fb.id, line_number=number, **line)
            for number, line in enumerate(lines, start=1)]
    db.add_all(rows)
    for field, value in header_totals(lines).items():
        setattr(fb, field, value)
    await db.flush()
    return rows


async def store_settlement(db: AsyncSession, tenant_id: str, bill_id: str, settled: dict) -> None:
    """Write the audit's result on each line."""
    results = {line["line_number"]: line for line in settled["lines"]}
    for row in await load_lines(db, tenant_id, bill_id):
        line = results.get(row.line_number)
        if line is None:
            continue
        row.contract_id, row.outcome, row.charges = line["contract_id"], line["outcome"], line["charges"]
        row.payable_amount, row.disputed_amount = line["payable"], line["disputed"]
        row.held_amount, row.unverified_amount = line["held"], line["unverified"]


async def clear_settlement(db: AsyncSession, tenant_id: str, bill_id: str) -> None:
    await db.execute(
        update(FreightBillLine)
        .where(FreightBillLine.tenant_id == tenant_id, FreightBillLine.freight_bill_id == bill_id)
        .values(contract_id=None, outcome=None, charges=None, payable_amount=None, disputed_amount=None,
                held_amount=None, unverified_amount=None)
    )
