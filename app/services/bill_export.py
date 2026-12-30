"""
CSV exports of freight bills, streamed from PostgreSQL.

Rows are read with a server-side cursor and written in chunks, so an export
of any size is complete and never held in memory (the browser used to page
through the list API and stopped at 5,000 bills). Text cells that a
spreadsheet would run as a formula are prefixed with an apostrophe, as the
frontend's CSV writer does.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, select

from app.models.db_models import FreightBill, FreightBillLine
from app.services.bill_views import bill_issues

CHUNK_ROWS = 500
_FORMULA_START = re.compile(r"^\s*[=+\-@\t\r]")


def _cell(value) -> object:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return int(value)  # 1200, not 1200.0, as the browser export wrote it
    if isinstance(value, str) and _FORMULA_START.match(value):
        return f"'{value}"
    return value


def _status(fb: FreightBill) -> str | None:
    return fb.status.value if fb.status else None


def _approval(fb: FreightBill) -> str:
    if fb.resolution:
        return f"dispute_{fb.resolution}"
    return "reviewer" if fb.reviewed_by else "automatic"


def _approved_at(fb: FreightBill) -> datetime | None:
    """When the bill was approved, by the same route as ``_approval``."""
    if fb.resolution:
        return fb.resolved_at
    if fb.reviewed_by:
        return fb.reviewed_at
    return fb.processing_completed_at


@dataclass(frozen=True)
class ExportLayout:
    """Columns read the bill, or the bill and one of its lines for a layout with a row per line."""
    filename: str
    columns: tuple[tuple[str, Callable[..., object]], ...]
    per_line: bool = False


def _line_notes(key: str) -> Callable[[FreightBill, FreightBillLine], str]:
    """Reasons or missing records of a line's charges, each once."""
    return lambda fb, line: "; ".join(dict.fromkeys(c[key] for c in line.charges or [] if c.get(key)))


LAYOUTS = {
    "invoices": ExportLayout("invoices", (
        ("id", lambda fb: fb.id),
        ("bill_number", lambda fb: fb.bill_number),
        ("bill_date", lambda fb: fb.bill_date),
        ("carrier_id", lambda fb: fb.carrier_id),
        ("carrier_name", lambda fb: fb.carrier_name),
        ("shipment_reference", lambda fb: fb.shipment_reference),
        ("lane", lambda fb: fb.lane),
        ("total_amount", lambda fb: fb.total_amount),
        ("approved_amount", lambda fb: fb.approved_amount),
        ("status", _status),
        ("decision", lambda fb: fb.decision),
        ("confidence_score", lambda fb: fb.confidence_score),
        ("top_issue", lambda fb: next((i["code"] for i in bill_issues(fb)), None)),
        ("lorry_receipts", lambda fb: fb.line_count),
        ("payable_amount", lambda fb: ((fb.evidence or {}).get("settlement") or {}).get("payable")),
    )),
    "lines": ExportLayout("lorry-receipts", (
        ("invoice_id", lambda fb, line: fb.id),
        ("bill_number", lambda fb, line: fb.bill_number),
        ("bill_date", lambda fb, line: fb.bill_date),
        ("carrier_id", lambda fb, line: fb.carrier_id),
        ("carrier_name", lambda fb, line: fb.carrier_name),
        ("status", lambda fb, line: _status(fb)),
        ("line_number", lambda fb, line: line.line_number),
        ("lr_number", lambda fb, line: line.lr_number),
        ("vehicle_number", lambda fb, line: line.vehicle_number),
        ("shipment_reference", lambda fb, line: line.shipment_reference),
        ("lane", lambda fb, line: line.lane),
        ("billed_weight_kg", lambda fb, line: line.billed_weight_kg),
        ("base_charge", lambda fb, line: line.base_charge),
        ("fuel_surcharge", lambda fb, line: line.fuel_surcharge),
        ("extra_charges", lambda fb, line: "; ".join(f"{e['type']}:{e['amount']:g}" for e in line.extra_charges or [])),
        ("result", lambda fb, line: line.outcome),
        ("payable_before_gst", lambda fb, line: line.payable_amount),
        ("disputed_before_gst", lambda fb, line: line.disputed_amount),
        ("held_before_gst", lambda fb, line: line.held_amount),
        ("unverified_before_gst", lambda fb, line: line.unverified_amount),
        ("reason", _line_notes("reason")),
        ("missing_record", _line_notes("missing")),
    ), per_line=True),
    "payment": ExportLayout("approved-for-payment", (
        ("invoice_id", lambda fb: fb.id),
        ("bill_number", lambda fb: fb.bill_number),
        ("bill_date", lambda fb: fb.bill_date),
        ("carrier_id", lambda fb: fb.carrier_id),
        ("carrier_name", lambda fb: fb.carrier_name),
        ("lane", lambda fb: fb.lane),
        ("shipment_reference", lambda fb: fb.shipment_reference),
        ("invoice_total", lambda fb: fb.total_amount),
        ("approved_amount", lambda fb: fb.approved_amount if fb.approved_amount is not None else fb.total_amount),
        ("approval", _approval),
        ("reviewed_by", lambda fb: fb.reviewed_by),
        ("approved_at", _approved_at),
    )),
}


def _csv_text(rows: list[list[object]]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue()


async def stream_bills_csv(session_factory, layout: ExportLayout, where: list, order_by: tuple) -> AsyncIterator[str]:
    """Header line, then rows in chunks, from a session of its own (the request's may be closed)."""
    yield _csv_text([[name for name, _ in layout.columns]])
    async with session_factory() as db:
        query = select(FreightBill)
        if layout.per_line:
            query = select(FreightBill, FreightBillLine).join(FreightBillLine, and_(
                FreightBillLine.tenant_id == FreightBill.tenant_id, FreightBillLine.freight_bill_id == FreightBill.id))
            order_by = (*order_by, FreightBillLine.line_number)
        result = await db.stream(query.where(*where).order_by(*order_by).execution_options(yield_per=CHUNK_ROWS))
        chunk: list[list[object]] = []
        async for row in result:
            chunk.append([_cell(read(*row)) for _, read in layout.columns])
            if len(chunk) >= CHUNK_ROWS:
                yield _csv_text(chunk)
                chunk.clear()
        if chunk:
            yield _csv_text(chunk)
