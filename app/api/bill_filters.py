"""Query filters shared by the freight bill list and its CSV export."""

from __future__ import annotations

from fastapi import HTTPException, Query
from sqlalchemy import or_

from app.api.dates import date_range
from app.models.db_models import FreightBill, FreightBillLine, FreightBillStatus
from app.services.bill_lines import has_line

SORTS = {
    "created_at": FreightBill.created_at,
    "updated_at": FreightBill.updated_at,
    "bill_date": FreightBill.bill_date,
    "bill_number": FreightBill.bill_number,
    "total_amount": FreightBill.total_amount,
    "confidence_score": FreightBill.confidence_score,
    "risk_score": FreightBill.risk_score,
    "carrier_name": FreightBill.carrier_name,
}


class BillFilters:
    """Parsed list filters; invalid values are rejected with 422 before any query runs."""

    def __init__(
        self,
        status: str | None = Query(None, description="Comma-separated statuses"),
        q: str | None = Query(None, max_length=100),
        carrier_id: str | None = None,
        shipment_reference: str | None = None,
        date_from: str | None = Query(None, description="Bill date from (inclusive)"),
        date_to: str | None = Query(None, description="Bill date to (inclusive)"),
        resolved: bool | None = Query(None, description="Only bills whose dispute was resolved (true) or not (false)"),
        sort: str = "-created_at",
    ) -> None:
        self._conditions = []
        if status:
            try:
                statuses = [FreightBillStatus(s.strip()) for s in status.split(",") if s.strip()]
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"Unknown status in '{status}'") from exc
            if statuses:
                self._conditions.append(FreightBill.status.in_(statuses))
        if q:
            like = f"%{q.strip()}%"
            self._conditions.append(or_(
                FreightBill.id.ilike(like),
                FreightBill.bill_number.ilike(like),
                FreightBill.carrier_name.ilike(like),
                has_line(or_(
                    FreightBillLine.shipment_reference.ilike(like),
                    FreightBillLine.lr_number.ilike(like),
                    FreightBillLine.vehicle_number.ilike(like),
                    FreightBillLine.lane.ilike(like),
                )),
            ))
        if carrier_id:
            self._conditions.append(FreightBill.carrier_id == carrier_id)
        if shipment_reference:
            self._conditions.append(has_line(FreightBillLine.shipment_reference == shipment_reference))
        if resolved is not None:
            self._conditions.append(FreightBill.resolution.is_not(None) if resolved else FreightBill.resolution.is_(None))
        self._conditions += date_range(FreightBill.bill_date, date_from, date_to, named=False)

        key = sort.lstrip("-+ ")
        if key not in SORTS:
            raise HTTPException(status_code=422, detail=f"sort must be one of {sorted(SORTS)} (prefix '-' for descending)")
        column = SORTS[key]
        self.order_by = (
            column.desc().nulls_last() if sort.startswith("-") else column.asc().nulls_last(),
            FreightBill.created_at.asc(),
            FreightBill.id.asc(),
        )

    def where(self, tenant_id: str) -> list:
        return [FreightBill.tenant_id == tenant_id, *self._conditions]
