"""A bill's lines, one per lorry receipt, and the totals the bill keeps of them."""

from __future__ import annotations

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import LINE_INPUT_FIELDS, FreightBill, FreightBillLine

SUMMED = ("billed_weight_kg", "base_charge", "fuel_surcharge")
# On the bill only when every line agrees; otherwise the lines are the only answer.
SHARED = ("shipment_reference", "lane", "rate_per_kg", "billing_unit")


def line_values(line: FreightBillLine) -> dict:
    return {field: getattr(line, field) for field in LINE_INPUT_FIELDS}


def header_totals(lines: list[dict]) -> dict:
    """The bill's own columns for these lines."""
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
    )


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
