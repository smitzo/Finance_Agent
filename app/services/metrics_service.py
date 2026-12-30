"""Workspace metrics computed in SQL.

Value definitions (rupees, bill totals as billed):
- billed_value: every bill received.
- approved_value: what was cleared to pay (``approved_amount``; for a credit
  note that is the reduced amount).
- held_value: bills waiting on a person: awaiting review, disputed or failed.
- disputed_value: the part of held_value sent back to carriers (status disputed).
- recovered_value: overbilling avoided through disputes: the credit-note
  difference plus withdrawn disputed bills. Bills rejected at review are
  reported separately as rejected_value, since a rejection may be re-billed.
- auto_approval_rate: auto-approved bills over bills whose audit finished.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, case, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import FreightBill, FreightBillLine, FreightBillStatus
from app.tenancy import normalize_tenant_id

HELD_STATUSES = (FreightBillStatus.awaiting_review, FreightBillStatus.disputed, FreightBillStatus.failed)
IN_FLIGHT_STATUSES = (FreightBillStatus.pending, FreightBillStatus.processing)

_TOP_EXCEPTIONS_SQL = text("""
    SELECT f.value->>'code' AS code, count(*) AS n
    FROM freight_bills b
    CROSS JOIN LATERAL json_array_elements(
        CASE WHEN json_typeof(b.evidence->'findings') = 'array' THEN b.evidence->'findings' ELSE '[]'::json END
    ) AS f(value)
    WHERE b.tenant_id = :tenant_id AND f.value->>'severity' IN ('error', 'warn')
      AND (CAST(:date_from AS text) IS NULL OR b.bill_date >= CAST(:date_from AS text))
      AND (CAST(:date_to AS text) IS NULL OR b.bill_date <= CAST(:date_to AS text))
      AND (CAST(:carrier_id AS text) IS NULL OR b.carrier_id = CAST(:carrier_id AS text))
    GROUP BY 1
    ORDER BY n DESC, code
    LIMIT :limit
""")


_RECOVERED = case(
    (FreightBill.resolution == "credit_note", FreightBill.total_amount - FreightBill.approved_amount),
    (FreightBill.resolution == "withdrawn", FreightBill.total_amount),
    else_=0,
)


def _filters(tenant_id: str, date_from: str | None, date_to: str | None, carrier_id: str | None) -> list:
    conditions = [FreightBill.tenant_id == tenant_id]
    if date_from:
        conditions.append(FreightBill.bill_date >= date_from)
    if date_to:
        conditions.append(FreightBill.bill_date <= date_to)
    if carrier_id:
        conditions.append(FreightBill.carrier_id == carrier_id)
    return conditions


def _money(value) -> float:
    return round(float(value or 0), 2)


async def get_metrics(
    db: AsyncSession,
    tenant_id: str | None = None,
    days: int = 30,
    date_from: str | None = None,
    date_to: str | None = None,
    carrier_id: str | None = None,
) -> dict:
    """Workspace metrics; optional bill-date range (ISO dates) and carrier filters apply to every figure."""
    tenant_id = normalize_tenant_id(tenant_id)
    scope = and_(*_filters(tenant_id, date_from, date_to, carrier_id))
    held = FreightBill.status.in_(HELD_STATUSES)
    awaiting_review = FreightBill.status == FreightBillStatus.awaiting_review

    totals = (await db.execute(select(
        func.count(),
        func.avg(FreightBill.confidence_score),
        func.coalesce(func.sum(FreightBill.total_amount), 0),
        func.coalesce(func.sum(case((FreightBill.status == FreightBillStatus.approved, FreightBill.approved_amount), else_=0)), 0),
        func.coalesce(func.sum(case((held, FreightBill.total_amount), else_=0)), 0),
        func.coalesce(func.sum(case((FreightBill.status == FreightBillStatus.disputed, FreightBill.total_amount), else_=0)), 0),
        func.coalesce(func.sum(_RECOVERED), 0),
        func.coalesce(func.sum(case(
            ((FreightBill.status == FreightBillStatus.rejected) & FreightBill.resolution.is_(None), FreightBill.total_amount),
            else_=0,
        )), 0),
        func.sum(case((FreightBill.decision == "auto_approve", 1), else_=0)),
        func.sum(case((FreightBill.status.in_(IN_FLIGHT_STATUSES), 0), else_=1)),
        func.avg(func.extract("epoch", FreightBill.processing_completed_at - FreightBill.processing_started_at)),
        func.count().filter(awaiting_review),
        func.min(func.coalesce(FreightBill.processing_completed_at, FreightBill.created_at)).filter(awaiting_review),
    ).where(scope))).one()
    (total, avg_conf, billed, approved, held_value, disputed_value, recovered, rejected_value,
     auto_approved, finished, avg_processing, backlog, oldest) = totals

    # Status and decision counts in one pass: GROUPING(status) = 1 marks the decision rows.
    by_status: dict[str, int] = {}
    by_decision: dict[str, int] = {}
    for status, decision, decision_row, count in (await db.execute(
        select(FreightBill.status, FreightBill.decision, func.grouping(FreightBill.status), func.count())
        .where(scope)
        .group_by(func.grouping_sets(FreightBill.status, FreightBill.decision))
    )).all():
        if not decision_row:
            by_status[status.value if status else "unknown"] = count
        elif decision is not None:
            by_decision[decision] = count

    now = datetime.utcnow()
    oldest_hours = round((now - oldest).total_seconds() / 3600, 1) if oldest else None

    top_exceptions = [
        {"code": code, "count": n}
        for code, n in (await db.execute(_TOP_EXCEPTIONS_SQL, {
            "tenant_id": tenant_id, "limit": 8, "date_from": date_from, "date_to": date_to, "carrier_id": carrier_id,
        })).all()
    ]

    carrier_name = func.coalesce(func.max(FreightBill.carrier_name), "Unknown carrier")
    carriers = [
        {"carrier_id": cid, "carrier_name": name, "bills": n, "billed_value": _money(value), "held": int(h or 0)}
        for cid, name, n, value, h in (await db.execute(
            select(
                FreightBill.carrier_id,
                carrier_name,
                func.count(),
                func.coalesce(func.sum(FreightBill.total_amount), 0),
                func.sum(case((held, 1), else_=0)),
            )
            .where(scope)
            .group_by(FreightBill.carrier_id)
            .order_by(func.sum(FreightBill.total_amount).desc().nulls_last())
            .limit(10)
        )).all()
    ]

    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    day = func.date(FreightBill.created_at)
    daily = [
        {"date": d.isoformat(), "bills": n, "billed_value": _money(value), "held": int(h or 0)}
        for d, n, value, h in (await db.execute(
            select(day, func.count(), func.coalesce(func.sum(FreightBill.total_amount), 0),
                   func.sum(case((held, 1), else_=0)))
            .where(scope, FreightBill.created_at >= since)
            .group_by(day).order_by(day)
        )).all()
    ]

    month = func.substr(FreightBill.bill_date, 1, 7)
    monthly = [
        {"month": m, "bills": n, "billed_value": _money(value), "approved_value": _money(approved_m),
         "held": int(h or 0), "recovered_value": _money(recovered_m)}
        for m, n, value, approved_m, h, recovered_m in reversed((await db.execute(
            select(
                month,
                func.count(),
                func.coalesce(func.sum(FreightBill.total_amount), 0),
                func.coalesce(func.sum(case(
                    (FreightBill.status == FreightBillStatus.approved, FreightBill.approved_amount), else_=0,
                )), 0),
                func.sum(case((held, 1), else_=0)),
                func.coalesce(func.sum(_RECOVERED), 0),
            )
            .where(scope, FreightBill.bill_date.is_not(None), month != "")
            .group_by(month).order_by(month.desc()).limit(24)  # the latest 24 months, oldest first
        )).all())
    ]

    # A bill's total, GST included, belongs to its lanes in proportion to their freight.
    freight = func.nullif(FreightBill.base_charge + FreightBill.fuel_surcharge, 0)
    line_freight = FreightBillLine.base_charge + FreightBillLine.fuel_surcharge
    lane_value = func.coalesce(func.sum(
        FreightBill.total_amount * func.coalesce(line_freight / freight, 1.0 / FreightBill.line_count)
    ), 0)
    lanes = [
        {"lane": lane, "bills": n, "billed_value": _money(value), "held": int(h or 0)}
        for lane, n, value, h in (await db.execute(
            select(FreightBillLine.lane, func.count(FreightBill.id.distinct()), lane_value,
                   func.count(FreightBill.id.distinct()).filter(held))
            .select_from(FreightBill)
            .join(FreightBillLine, and_(FreightBillLine.tenant_id == FreightBill.tenant_id,
                                        FreightBillLine.freight_bill_id == FreightBill.id))
            .where(scope).group_by(FreightBillLine.lane)
            .order_by(lane_value.desc()).limit(8)
        )).all()
    ]

    return {
        "tenant_id": tenant_id,
        "filters": {"date_from": date_from, "date_to": date_to, "carrier_id": carrier_id},
        "total_bills": total,
        "by_status": by_status,
        "by_decision": by_decision,
        "avg_confidence_score": round(float(avg_conf), 3) if avg_conf is not None else None,
        "billed_value": _money(billed),
        "approved_value": _money(approved),
        "held_value": _money(held_value),
        "disputed_value": _money(disputed_value),
        "recovered_value": _money(recovered),
        "rejected_value": _money(rejected_value),
        "auto_approval_rate": round(auto_approved / finished, 4) if finished else None,
        "review_backlog": backlog,
        "oldest_review_age_hours": oldest_hours,
        "avg_processing_seconds": round(float(avg_processing), 2) if avg_processing is not None else None,
        "top_exceptions": top_exceptions,
        "carriers": carriers,
        "daily": daily,
        "monthly": monthly,
        "lanes": lanes,
    }
