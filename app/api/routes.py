"""
API routes: freight bill intake, lifecycle, review, disputes, admin tools and metrics.

Every route is scoped to the caller's own tenant (``current_tenant``). Reads
need any role; intake, corrections, re-audits, reviews and dispute resolution
need reviewer; deletes and admin tools need admin.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.bill_filters import BillFilters
from app.api.dates import bill_date, date_param
from app.api.extra_charges import ExtraCharge
from app.auth import (
    AuthenticatedUser,
    current_tenant,
    require_admin,
    require_manager,
    require_user,
    require_workspace_owner,
)
from app.config import get_settings
from app.db.session import get_db
from app.models.db_models import LINE_INPUT_FIELDS, AuditLog, FreightBill, FreightBillStatus
from app.observability import current_correlation_id
from app.workflows import FREIGHT_AUDIT, SUPPORTED_WORKFLOWS, is_supported_workflow
from app.services.admin_data_service import clear_all_data
from app.services.bill_export import LAYOUTS, stream_bills_csv
from app.services.bill_lines import line_values, load_lines, mirror_single_line, replace_lines
from app.services.bill_views import bill_detail, bill_summary
from app.services.checkpoint_cleanup import forget_threads
from app.services.demo_data_service import clear_demo_data, load_demo_data, reset_demo_workspace
from app.services.freight_service import (
    INGEST_ALLOWED_FIELDS,
    BillNotFound,
    InvalidBillState,
    apply_reviewer_decision,
    create_bill,
    find_by_idempotency_key,
    find_duplicate_bill,
    get_audit_entries,
    get_bill,
    list_review_queue,
    reset_for_reaudit,
    submitted_carrier_id,
)
from app.services.graph_service import deferred_graph_refresh, get_graph_service, refresh_graph
from app.services.throttle import SlidingWindowLimiter
from app.services.metrics_service import get_metrics
from app.worker.tasks import enqueue_bill, enqueue_review_resume

logger = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter()

EDITABLE_STATUSES = {
    FreightBillStatus.awaiting_review,
    FreightBillStatus.disputed,
    FreightBillStatus.rejected,
    FreightBillStatus.failed,
}


MAX_EXTRA_FIELDS = 20
MAX_EXTRA_BYTES = 4000
MAX_LINES_PER_BILL = 500


class BillLineIn(BaseModel):
    """One lorry receipt on a bill, before GST."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lr_number: str | None = Field(default=None, max_length=60)
    vehicle_number: str | None = Field(default=None, max_length=20)
    shipment_reference: str | None = None
    lane: str = Field(min_length=3, max_length=30)
    billed_weight_kg: float = Field(gt=0, allow_inf_nan=False)
    rate_per_kg: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    billing_unit: str = Field(default="kg", min_length=1, max_length=20)
    base_charge: float = Field(ge=0, allow_inf_nan=False)
    fuel_surcharge: float = Field(default=0, ge=0, allow_inf_nan=False)
    extra_charges: list[ExtraCharge] | None = Field(default=None, max_length=20)


# A one-line bill may send these on the bill itself; the first four are then required.
REQUIRED_LINE_FIELDS = ("lane", "billed_weight_kg", "base_charge", "fuel_surcharge")


class FreightBillIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = None
    workflow_type: str = Field(default=FREIGHT_AUDIT, min_length=1, max_length=50)
    idempotency_key: str | None = Field(default=None, max_length=100)
    carrier_id: str | None = None
    carrier_name: str = Field(min_length=1, max_length=200)
    bill_number: str = Field(min_length=1, max_length=100)
    bill_date: str = Field(min_length=10, max_length=20)
    lines: list[BillLineIn] | None = Field(default=None, min_length=1, max_length=MAX_LINES_PER_BILL,
                                           description="One entry per lorry receipt. Leave out for a bill with one, "
                                                       "and send its fields on the bill.")
    lr_number: str | None = Field(default=None, max_length=60)
    vehicle_number: str | None = Field(default=None, max_length=20)
    shipment_reference: str | None = None
    lane: str | None = Field(default=None, min_length=3, max_length=30)
    billed_weight_kg: float | None = Field(default=None, gt=0)
    rate_per_kg: float | None = Field(default=None, gt=0)
    billing_unit: str = Field(default="kg", min_length=1, max_length=20)
    base_charge: float | None = Field(default=None, ge=0)
    fuel_surcharge: float | None = Field(default=None, ge=0)
    extra_charges: list[ExtraCharge] | None = Field(default=None, max_length=20)
    gst_amount: float = Field(ge=0)
    total_amount: float = Field(gt=0)

    @model_validator(mode="after")
    def lines_or_line_fields(self) -> "FreightBillIn":
        if self.lines:
            both = sorted(f for f in self.model_fields_set & set(LINE_INPUT_FIELDS) if getattr(self, f) is not None)
            if both:
                raise ValueError(f"Send {', '.join(both)} on each line, not on the bill, when the bill has lines")
        else:
            missing = [f for f in REQUIRED_LINE_FIELDS if getattr(self, f) is None]
            if missing:
                raise ValueError(f"{', '.join(missing)} required (or send lines)")
        return self

    @model_validator(mode="after")
    def bound_extra_fields(self) -> "FreightBillIn":
        # Extra ERP fields are kept as evidence; bound them so a payload cannot
        # be used to fill the database.
        extra = self.model_extra or {}
        if len(extra) > MAX_EXTRA_FIELDS:
            raise ValueError(f"At most {MAX_EXTRA_FIELDS} extra fields per bill")
        if any(len(key) > 64 for key in extra):
            raise ValueError("Extra field names must be at most 64 characters")
        if len(json.dumps(extra, default=str)) > MAX_EXTRA_BYTES:
            raise ValueError(f"Extra fields must total at most {MAX_EXTRA_BYTES} characters")
        return self

    @field_validator("bill_date", mode="before")
    @classmethod
    def normalize_bill_date(cls, value: object) -> str:
        return bill_date(value)


class ReviewDecisionIn(BaseModel):
    # approve_payable pays the amount the audit supports and leaves the rest unpaid.
    reviewer_decision: Literal["approve", "approve_payable", "dispute", "reject"]
    reviewer_notes: str | None = Field(default=None, max_length=4000)


class FreightBillPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    carrier_id: str | None = None
    carrier_name: str | None = Field(default=None, min_length=1, max_length=200)
    bill_number: str | None = Field(default=None, min_length=1, max_length=100)
    bill_date: str | None = None
    lines: list[BillLineIn] | None = Field(default=None, min_length=1, max_length=MAX_LINES_PER_BILL,
                                           description="Replaces every line of the bill")
    lr_number: str | None = Field(default=None, max_length=60)
    vehicle_number: str | None = Field(default=None, max_length=20)
    shipment_reference: str | None = None
    lane: str | None = Field(default=None, min_length=3, max_length=30)
    billed_weight_kg: float | None = Field(default=None, gt=0)
    rate_per_kg: float | None = Field(default=None, gt=0)
    billing_unit: str | None = Field(default=None, min_length=1, max_length=20)
    base_charge: float | None = Field(default=None, ge=0)
    fuel_surcharge: float | None = Field(default=None, ge=0)
    extra_charges: list[ExtraCharge] | None = Field(default=None, max_length=20)
    gst_amount: float | None = Field(default=None, ge=0)
    total_amount: float | None = Field(default=None, gt=0)
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("bill_date", mode="before")
    @classmethod
    def normalize_bill_date(cls, value: object) -> str | None:
        if value in (None, ""):
            return None
        return bill_date(value)


class ResolveDisputeIn(BaseModel):
    outcome: Literal["credit_note", "withdrawn", "upheld"]
    approved_amount: float | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=4000)


async def _ingest_one_bill(
    payload: FreightBillIn,
    db: AsyncSession,
    tenant_id: str,
    queue_agent: bool = True,
) -> dict:
    bill_id = payload.id or f"FB-{uuid.uuid4().hex[:8].upper()}"

    # Bill IDs are unique per workspace; other workspaces may reuse them.
    taken = (await db.execute(select(FreightBill.id).where(
        FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id,
    ))).first()
    if taken:
        return {
            "id": bill_id,
            "accepted": False,
            "status": "duplicate_id",
            "error": f"Freight bill ID {bill_id} is already in use; send another ID or leave it blank",
        }

    bill_data = payload.model_dump()
    if bill_data["lines"] is None:
        bill_data["lines"] = [{field: bill_data[field] for field in LINE_INPUT_FIELDS}]
    for field in LINE_INPUT_FIELDS:
        bill_data.pop(field)
    bill_data["id"] = bill_id
    bill_data["tenant_id"] = tenant_id
    if not is_supported_workflow(bill_data["workflow_type"]):
        return {
            "id": bill_id,
            "accepted": False,
            "status": "unsupported_workflow",
            "error": (
                f"Unsupported workflow_type '{bill_data['workflow_type']}'. "
                f"Supported workflows: {sorted(SUPPORTED_WORKFLOWS)}"
            ),
        }

    existing_idempotent_bill = await find_by_idempotency_key(
        db,
        tenant_id=tenant_id,
        workflow_type=bill_data["workflow_type"],
        idempotency_key=bill_data.get("idempotency_key"),
    )
    if existing_idempotent_bill:
        return {
            "id": existing_idempotent_bill.id,
            "accepted": True,
            "status": existing_idempotent_bill.status.value if existing_idempotent_bill.status else "unknown",
            "message": "Idempotent request already accepted",
        }

    duplicate = await find_duplicate_bill(
        db=db,
        tenant_id=tenant_id,
        bill_number=bill_data["bill_number"],
        carrier_id=bill_data.get("carrier_id"),
        carrier_name=bill_data.get("carrier_name"),
    )
    if duplicate:
        logger.info(
            "[%s] Duplicate bill detected before agent run (matches existing id=%s)",
            bill_id,
            duplicate.id,
        )
        return {
            "id": bill_id,
            "accepted": False,
            "status": "duplicate_bill",
            "error": (
                f"Duplicate bill_number '{bill_data['bill_number']}' "
                f"for carrier (existing id={duplicate.id})"
            ),
        }
    extra_keys = sorted(bill_data.keys() - INGEST_ALLOWED_FIELDS - {"lines"})
    logger.info("[%s] Ingest request received (extra_keys=%s)", bill_id, extra_keys)

    correlation_id = current_correlation_id()
    freight_bill = await create_bill(db, bill_data, tenant_id)
    freight_bill.correlation_id = correlation_id
    db.add(AuditLog(
        tenant_id=tenant_id,
        freight_bill_id=bill_id,
        event="bill_ingested",
        detail={"source": "api", "correlation_id": correlation_id},
    ))
    await db.commit()

    if queue_agent:
        freight_bill.celery_task_id = enqueue_bill(bill_id, tenant_id, correlation_id)
        await db.commit()
    return {
        "id": bill_id,
        "accepted": True,
        "status": "pending",
        "message": "Bill ingested and queued for agent processing",
        "_bill_data": bill_data,
        "_correlation_id": correlation_id,
    }


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


@router.get("/health/db")
async def health_db(db: AsyncSession = Depends(get_db)) -> dict:
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected", "timestamp": datetime.utcnow().isoformat()}


@router.get("/health/graph")
async def health_graph() -> dict:
    graph_service = get_graph_service()
    result = await graph_service.health()
    return {**result, "timestamp": datetime.utcnow().isoformat()}


@router.get("/workflows")
async def list_workflows() -> list[dict]:
    return [
        {
            "name": workflow.name,
            "description": workflow.description,
            "agent": workflow.agent,
        }
        for workflow in SUPPORTED_WORKFLOWS.values()
    ]


@router.post("/admin/rebuild-graph", tags=["Admin"], summary="Rebuild in-memory graph")
async def rebuild_graph(
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
    _: AuthenticatedUser = Depends(require_workspace_owner),
) -> dict:
    graph_service = get_graph_service()
    await graph_service.build(db, tenant_id)
    return {"status": "ok", "tenant_id": tenant_id, "message": "Graph rebuilt from database"}


demo_reset_limiter = SlidingWindowLimiter(1, 120)


@router.post("/admin/demo/load", status_code=202, tags=["Admin"], summary="Load and process demo data")
async def load_and_process_demo_data(
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
    user: AuthenticatedUser = Depends(require_admin),
) -> dict:
    if user.is_demo:
        # The shared demo resets completely, and at most once per interval for
        # everyone, so one visitor cannot keep wiping what others are doing.
        if wait := demo_reset_limiter.allow(tenant_id):
            raise HTTPException(
                status_code=429,
                detail=f"The demo was reset moments ago. Try again in {wait} seconds.",
                headers={"Retry-After": str(wait)},
            )
        result = await reset_demo_workspace(db, tenant_id)
        if result is None:
            raise HTTPException(status_code=409, detail="The demo is being reset; refresh in a few seconds.")
    else:
        result = await load_demo_data(db, tenant_id)

    graph_service = get_graph_service()
    await graph_service.build(db, tenant_id)

    correlation_id = current_correlation_id()
    for bill_data in result["bill_payloads"]:
        task_id = enqueue_bill(bill_data["id"], tenant_id, correlation_id)
        freight_bill = await get_bill(db, bill_data["id"], tenant_id)
        if freight_bill:
            freight_bill.correlation_id = correlation_id
            freight_bill.celery_task_id = task_id
    await db.commit()

    return {
        "status": "processing",
        "message": (
            f"Demo data loaded and {len(result['bill_payloads'])} freight bills queued. "
            "Audits finish over the next minute or two."
        ),
        "loaded": result["loaded"],
        "removed_before_load": result["removed"],
        "deterministic_bill_ids": [
            item["bill_id"] for item in result["bill_scenarios"]
            if item["category"] == "deterministic"
        ],
        "llm_bill_ids": [
            item["bill_id"] for item in result["bill_scenarios"]
            if item["category"] == "llm"
        ],
        "edge_case_bill_ids": [
            item["bill_id"] for item in result["bill_scenarios"]
            if item["category"] == "edge"
        ],
        "scenario_catalog": result["bill_scenarios"],
    }


@router.delete("/admin/demo", tags=["Admin"], summary="Remove demo data")
async def remove_demo_data(
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
    _: AuthenticatedUser = Depends(require_workspace_owner),
) -> dict:
    removed = await clear_demo_data(db, tenant_id)
    graph_service = get_graph_service()
    await graph_service.build(db, tenant_id)
    return {
        "status": "ok",
        "message": "Demo data removed. Seed and non-demo records were not touched.",
        "removed": removed,
    }


@router.delete("/admin/data", tags=["Admin"], summary="Remove all application data")
async def remove_all_data(
    confirm: str | None = None,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
    _: AuthenticatedUser = Depends(require_workspace_owner),
) -> dict:
    if confirm != "DELETE_ALL":
        raise HTTPException(
            status_code=400,
            detail="Pass confirm=DELETE_ALL to delete all application data.",
        )

    removed = await clear_all_data(db, tenant_id)
    graph_service = get_graph_service()
    await graph_service.build(db, tenant_id)
    return {
        "status": "ok",
        "message": "All application data removed. Database schema remains intact.",
        "removed": removed,
    }


# One request stays well inside a request timeout; the operator app sends 200.
MAX_BULK_BILLS = 500


async def _check_bill_quota(db: AsyncSession, tenant_id: str, adding: int) -> None:
    """Bound how many bills one workspace can add: they share the queue, database and model budget."""
    if tenant_id == settings.demo_tenant_id:
        total = (await db.execute(
            select(func.count()).select_from(FreightBill).where(FreightBill.tenant_id == tenant_id)
        )).scalar_one()
        if total + adding > settings.demo_workspace_max_bills:
            raise HTTPException(
                status_code=422,
                detail=f"The shared demo holds at most {settings.demo_workspace_max_bills} invoices. "
                       "Create your own workspace to import more.",
            )
        return
    since = datetime.utcnow() - timedelta(days=1)
    recent = (await db.execute(
        select(func.count()).select_from(FreightBill)
        .where(FreightBill.tenant_id == tenant_id, FreightBill.created_at >= since)
    )).scalar_one()
    if recent + adding > settings.workspace_bills_per_day:
        raise HTTPException(
            status_code=429,
            detail=f"A workspace can add up to {settings.workspace_bills_per_day} invoices per 24 hours "
                   f"({recent} added so far). Try the rest later.",
            headers={"Retry-After": "3600"},
        )


@router.post("/freight-bills", status_code=202)
async def ingest_freight_bill(
    payload: FreightBillIn | list[FreightBillIn],
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
    _: AuthenticatedUser = Depends(require_user),
) -> dict:
    await _check_bill_quota(db, tenant_id, 1 if isinstance(payload, FreightBillIn) else len(payload))
    # Backward-compatible single ingest
    if isinstance(payload, FreightBillIn):
        result = await _ingest_one_bill(payload, db, tenant_id)
        if not result["accepted"]:
            raise HTTPException(status_code=409, detail=result["error"])
        return {
            "id": result["id"],
            "status": result["status"],
            "message": result["message"],
        }

    # Bulk ingest
    if not payload:
        raise HTTPException(status_code=400, detail="Payload list is empty")
    if len(payload) > MAX_BULK_BILLS:
        raise HTTPException(
            status_code=422,
            detail=f"Send at most {MAX_BULK_BILLS} bills per request ({len(payload)} received); split the batch.",
        )

    results: list[dict] = []
    accepted_bill_items: list[dict] = []
    for item in payload:
        try:
            result = await _ingest_one_bill(item, db, tenant_id, queue_agent=False)
            if result.get("accepted") and result.get("_bill_data"):
                accepted_bill_items.append({
                    "bill": result["_bill_data"],
                    "correlation_id": result["_correlation_id"],
                })
            result.pop("_bill_data", None)
            result.pop("_correlation_id", None)
            results.append(result)
        except Exception as exc:
            await db.rollback()
            failed_id = item.id or "unknown"
            logger.exception("[%s] Bulk ingest failed: %s", failed_id, exc)
            # Internal error text can expose SQL or schema details; the log has it.
            results.append({
                "id": failed_id,
                "accepted": False,
                "status": "error",
                "error": f"This bill could not be stored. Reference: {current_correlation_id()}",
            })

    accepted = sum(1 for r in results if r.get("accepted"))
    rejected = len(results) - accepted
    for item in accepted_bill_items:
        bill_data = item["bill"]
        task_id = enqueue_bill(bill_data["id"], tenant_id, item["correlation_id"])
        freight_bill = await get_bill(db, bill_data["id"], tenant_id)
        if freight_bill:
            freight_bill.celery_task_id = task_id
    if accepted_bill_items:
        await db.commit()
    return {
        "total": len(results),
        "accepted": accepted,
        "rejected": rejected,
        "items": results,
    }


@router.get("/freight-bills")
async def list_freight_bills(
    filters: BillFilters = Depends(),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    where = filters.where(tenant_id)
    total = (await db.execute(select(func.count()).select_from(FreightBill).where(*where))).scalar_one()
    rows = (await db.execute(
        select(FreightBill).where(*where).order_by(*filters.order_by).limit(limit).offset(offset)
    )).scalars().all()
    return {"items": [bill_summary(fb) for fb in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/freight-bills/export.csv", response_class=StreamingResponse)
async def export_freight_bills(
    layout: Literal["invoices", "payment", "lines"] = "invoices",
    filters: BillFilters = Depends(),
    tenant_id: str = Depends(current_tenant),
) -> StreamingResponse:
    """Every bill matching the list filters as CSV, streamed (no row limit)."""
    from app.db.session import AsyncSessionLocal

    chosen = LAYOUTS[layout]
    filename = f"{chosen.filename}-{datetime.utcnow().date().isoformat()}.csv"
    return StreamingResponse(
        stream_bills_csv(AsyncSessionLocal, chosen, filters.where(tenant_id), filters.order_by),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


async def _tenant_bill(db: AsyncSession, tenant_id: str, bill_id: str) -> FreightBill:
    fb = await get_bill(db, bill_id, tenant_id)
    if not fb:
        raise HTTPException(status_code=404, detail=f"Freight bill {bill_id} not found")
    return fb


@router.get("/freight-bills/{bill_id}")
async def get_freight_bill(
    bill_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    return bill_detail(await _tenant_bill(db, tenant_id, bill_id), await load_lines(db, tenant_id, bill_id))


# On the line only; everything else a one-line bill's line has is on the bill too.
RECEIPT_FIELDS = {"lr_number", "vehicle_number"}


def _comparable(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


@router.patch("/freight-bills/{bill_id}")
async def correct_freight_bill(
    bill_id: str,
    payload: FreightBillPatch,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Correct a held, rejected or failed bill and send it for a fresh audit."""
    tenant_id = user.tenant_id
    fb = await _tenant_bill(db, tenant_id, bill_id)
    if fb.status not in EDITABLE_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"Only bills awaiting review, disputed, rejected or failed can be edited (current: {fb.status.value})",
        )
    requested = payload.model_dump(exclude_unset=True)
    note = requested.pop("note", None)
    new_lines = [line.model_dump() for line in payload.lines or []]
    requested.pop("lines", None)
    lines = await load_lines(db, tenant_id, bill_id)
    line_fields = sorted(requested.keys() & set(LINE_INPUT_FIELDS))
    if line_fields and (new_lines or len(lines) > 1):
        raise HTTPException(status_code=422, detail=f"Send {', '.join(line_fields)} inside lines: this bill has several")
    changes = {}
    if new_lines:
        old_lines = [line_values(line) for line in lines]
        changed = [n for n in range(1, max(len(old_lines), len(new_lines)) + 1)
                   if old_lines[n - 1:n] != new_lines[n - 1:n]]
        if changed:
            changes["lines"] = {"from": f"{len(old_lines)} lines", "to": f"{len(new_lines)} lines", "changed": changed}
    for field, value in requested.items():
        if value is None and field not in {"carrier_id", "shipment_reference", "rate_per_kg", "lr_number", "vehicle_number"}:
            continue
        old = getattr(lines[0] if field in RECEIPT_FIELDS and lines else fb, field, None)
        if field == "extra_charges":
            old = old or []
        if _comparable(old) != _comparable(value):
            changes[field] = {"from": old, "to": value}
    if not changes:
        raise HTTPException(status_code=422, detail="No changes to apply")

    new_number = requested.get("bill_number", fb.bill_number)
    duplicate = await find_duplicate_bill(
        db, tenant_id, new_number,
        requested.get("carrier_id", submitted_carrier_id(fb)), requested.get("carrier_name", fb.carrier_name),
        exclude_bill_id=bill_id,
    )
    if duplicate:
        raise HTTPException(status_code=409, detail=f"Bill number {new_number} is already used by {duplicate.id}")

    try:
        fb = await reset_for_reaudit(
            db, bill_id, tenant_id, actor=user.username, correlation_id=current_correlation_id(),
            reason="bill_edited", changes={**changes, **({"note": note} if note else {})},
        )
        for field, change in changes.items():
            if field != "lines":
                setattr(lines[0] if field in RECEIPT_FIELDS else fb, field, change["to"])
        if "lines" in changes:
            lines = await replace_lines(db, fb, new_lines)
        elif len(lines) == 1:
            mirror_single_line(fb, lines[0])
        fb.approved_amount = None
        fb.resolution = fb.resolution_notes = fb.resolved_by = fb.resolved_at = None
        await db.commit()
    except InvalidBillState as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Another bill from this carrier already uses that number") from exc

    fb.celery_task_id = enqueue_bill(bill_id, tenant_id, fb.correlation_id or "")
    await db.commit()
    return bill_detail(fb, lines)


@router.delete("/freight-bills/{bill_id}", status_code=204)
async def delete_freight_bill(
    bill_id: str,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_admin),
) -> Response:
    fb = await _tenant_bill(db, user.tenant_id, bill_id)
    if fb.status == FreightBillStatus.processing:
        raise HTTPException(status_code=409, detail="This bill is being audited right now; try again in a moment")
    await db.execute(delete(AuditLog).where(AuditLog.tenant_id == user.tenant_id, AuditLog.freight_bill_id == bill_id))
    await forget_threads(db, [fb.thread_id])
    await db.delete(fb)
    await db.commit()
    logger.info("[%s] Freight bill deleted by %s", bill_id, user.username)
    await refresh_graph(db, user.tenant_id)
    return Response(status_code=204)


@router.get("/review-queue")
async def review_queue(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> list[dict]:
    """Oldest first. Kept for API clients; the app uses /freight-bills?status=awaiting_review."""
    bills = await list_review_queue(db, tenant_id, limit=limit, offset=offset)
    return [{**bill_summary(fb), "decision_reason": fb.decision_reason, "evidence": fb.evidence} for fb in bills]


@router.post("/review/{bill_id}", status_code=202)
async def submit_review(
    bill_id: str,
    payload: ReviewDecisionIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    tenant_id = user.tenant_id
    try:
        updated = await apply_reviewer_decision(
            db,
            bill_id=bill_id,
            reviewer_decision=payload.reviewer_decision,
            reviewer_notes=payload.reviewer_notes,
            tenant_id=tenant_id,
            reviewer=user.username,
            correlation_id=current_correlation_id(),
        )
    except BillNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidBillState as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    logger.info("[%s] Reviewer decision submitted (%s)", bill_id, payload.reviewer_decision)
    updated.celery_task_id = enqueue_review_resume(
        bill_id,
        tenant_id,
        updated.thread_id or "",
        payload.reviewer_decision,
        payload.reviewer_notes,
        updated.correlation_id or "",
        user.username,
    )
    await db.commit()
    return {"id": bill_id, "status": "processing", "message": "Review submitted and queued for agent resume"}


@router.post("/freight-bills/{bill_id}/reaudit", status_code=202)
async def reaudit_freight_bill(
    bill_id: str,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    tenant_id = user.tenant_id
    try:
        fb = await reset_for_reaudit(db, bill_id, tenant_id, actor=user.username,
                                     correlation_id=current_correlation_id())
        fb.approved_amount = None
        fb.resolution = fb.resolution_notes = fb.resolved_by = fb.resolved_at = None
    except BillNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidBillState as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # Commit before publishing so the worker's claim sees the pending status.
    await db.commit()
    fb.celery_task_id = enqueue_bill(bill_id, tenant_id, fb.correlation_id or "")
    await db.commit()
    return {"id": bill_id, "status": "pending", "message": "Bill queued for a fresh audit"}


@router.post("/freight-bills/{bill_id}/resolve-dispute")
async def resolve_dispute(
    bill_id: str,
    payload: ResolveDisputeIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    """Close a dispute: credit note (pay less), withdrawn (pay nothing) or upheld (pay in full)."""
    tenant_id = user.tenant_id
    fb = (await db.execute(
        select(FreightBill).where(FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id).with_for_update()
    )).scalars().first()
    if fb is None:
        raise HTTPException(status_code=404, detail=f"Freight bill {bill_id} not found")
    if fb.status != FreightBillStatus.disputed:
        raise HTTPException(status_code=409, detail=f"Bill {bill_id} is not disputed (current: {fb.status.value})")

    total = float(fb.total_amount or 0)
    if payload.outcome == "credit_note":
        if payload.approved_amount is None or not 0 < payload.approved_amount < total:
            raise HTTPException(
                status_code=422,
                detail=f"A credit note needs an approved amount above 0 and below the billed {total:.2f}",
            )
        fb.status, fb.approved_amount = FreightBillStatus.approved, round(payload.approved_amount, 2)
    elif payload.outcome == "upheld":
        fb.status, fb.approved_amount = FreightBillStatus.approved, total
    else:
        fb.status, fb.approved_amount = FreightBillStatus.rejected, None

    fb.resolution = payload.outcome
    fb.resolution_notes = payload.notes
    fb.resolved_by = user.username
    fb.resolved_at = datetime.utcnow()
    db.add(AuditLog(
        tenant_id=tenant_id,
        freight_bill_id=bill_id,
        event="dispute_resolved",
        detail={
            "actor": user.username,
            "outcome": payload.outcome,
            "billed_amount": total,
            "approved_amount": fb.approved_amount,
            "recovered_amount": round(total - float(fb.approved_amount or 0), 2),
            "notes": payload.notes,
            "correlation_id": current_correlation_id(),
        },
    ))
    await db.commit()
    return bill_detail(fb, await load_lines(db, tenant_id, bill_id))


def _actor(event: str, detail: dict | None) -> str:
    detail = detail or {}
    return detail.get("actor") or detail.get("reviewer") or ("system" if event != "bill_ingested" else "api")


@router.get("/freight-bills/{bill_id}/audit")
async def get_audit_log(
    bill_id: str,
    limit: int = Query(500, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> list[dict]:
    """Oldest first, at most `limit` entries."""
    await _tenant_bill(db, tenant_id, bill_id)
    entries = await get_audit_entries(db, bill_id, tenant_id, limit=limit)
    return [
        {"event": e.event, "detail": e.detail, "actor": _actor(e.event, e.detail), "created_at": e.created_at}
        for e in entries
    ]


@router.get("/metrics")
async def metrics(
    date_from: str | None = Query(None, description="Bill date from (inclusive)"),
    date_to: str | None = Query(None, description="Bill date to (inclusive)"),
    carrier_id: str | None = Query(None, max_length=80),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    return await get_metrics(
        db, tenant_id, date_from=date_param(date_from), date_to=date_param(date_to), carrier_id=carrier_id,
    )



# ── Bulk actions ─────────────────────────────────────────────────────────────

MAX_BULK_ACTION_IDS = 200


class BulkBillsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(min_length=1, max_length=MAX_BULK_ACTION_IDS)
    action: Literal["approve", "approve_payable", "dispute", "reject", "reaudit", "delete"]
    notes: str | None = Field(default=None, max_length=4000)


@router.post("/freight-bills/bulk", tags=["Bulk actions"])
async def bulk_freight_bills(
    payload: BulkBillsIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    """Apply one action to many bills with the single-bill rules; each id reports its own result."""
    if payload.action == "delete" and not user.has_role("admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    items = []
    with deferred_graph_refresh():
        for bill_id in dict.fromkeys(payload.ids):
            try:
                if payload.action == "reaudit":
                    await reaudit_freight_bill(bill_id, db, user)
                elif payload.action == "delete":
                    await delete_freight_bill(bill_id, db, user)
                else:
                    decision = ReviewDecisionIn(reviewer_decision=payload.action, reviewer_notes=payload.notes)
                    await submit_review(bill_id, decision, db, user)
                items.append({"id": bill_id, "ok": True})
            except HTTPException as exc:
                await db.rollback()
                items.append({"id": bill_id, "ok": False, "error": str(exc.detail)})
    if payload.action == "delete" and any(item["ok"] for item in items):
        await refresh_graph(db, user.tenant_id)
    succeeded = sum(item["ok"] for item in items)
    return {"action": payload.action, "succeeded": succeeded, "failed": len(items) - succeeded, "items": items}
