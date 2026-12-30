"""
Freight Service
===============
Service layer for freight bill database operations.
Keeps route handlers thin — all DB logic lives here.
"""

from __future__ import annotations
import logging
from datetime import datetime

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.agent.scoring import unique_findings
from app.agent.settlement import summary
from app.models.db_models import FreightBill, FreightBillStatus, AuditLog
from app.services.bill_lines import clear_settlement, header_totals, store_settlement
from app.services.checkpoint_cleanup import forget_threads
from app.services.duplicates import carrier_identity, find_duplicate_bills
from app.tenancy import normalize_tenant_id

logger = logging.getLogger(__name__)

INGEST_ALLOWED_FIELDS = {
    "id",
    "tenant_id",
    "workflow_type",
    "idempotency_key",
    "carrier_id",
    "carrier_name",
    "bill_number",
    "bill_date",
    "shipment_reference",
    "lane",
    "billed_weight_kg",
    "rate_per_kg",
    "billing_unit",
    "base_charge",
    "fuel_surcharge",
    "extra_charges",
    "gst_amount",
    "total_amount",
}


def _map_decision_to_status(decision: str | None) -> FreightBillStatus:
    value = (decision or "").strip().lower()
    if value in {"auto_approve", "approve", "approved", "approve_payable"}:
        return FreightBillStatus.approved
    if value in {"dispute", "disputed"}:
        return FreightBillStatus.disputed
    if value in {"reject", "rejected"}:
        return FreightBillStatus.rejected
    return FreightBillStatus.awaiting_review


async def get_bill(db: AsyncSession, bill_id: str, tenant_id: str | None = None) -> FreightBill | None:
    tenant_id = normalize_tenant_id(tenant_id)
    result = await db.execute(
        select(FreightBill).where(FreightBill.id == bill_id, FreightBill.tenant_id == tenant_id)
    )
    return result.scalars().first()


async def list_review_queue(
    db: AsyncSession,
    tenant_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[FreightBill]:
    tenant_id = normalize_tenant_id(tenant_id)
    result = await db.execute(
        select(FreightBill)
        .where(FreightBill.tenant_id == tenant_id, FreightBill.status == FreightBillStatus.awaiting_review)
        .order_by(FreightBill.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


async def create_bill(db: AsyncSession, bill_data: dict, tenant_id: str | None = None) -> FreightBill:
    tenant_id = normalize_tenant_id(tenant_id or bill_data.get("tenant_id"))
    bill_data = {**bill_data, "tenant_id": tenant_id}
    lines = bill_data.pop("lines", None)
    known_data = {k: v for k, v in bill_data.items() if k in INGEST_ALLOWED_FIELDS}
    extra_data = {k: v for k, v in bill_data.items() if k not in INGEST_ALLOWED_FIELDS}

    if lines:
        known_data.update(header_totals(lines))
    fb = FreightBill(lines=lines, **known_data)
    if extra_data:
        fb.evidence = {"payload_extra_fields": extra_data}
        logger.info("[%s] Preserved %d extra payload fields in evidence", known_data.get("id", "unknown"), len(extra_data))
    db.add(fb)
    await db.flush()
    return fb


async def find_duplicate_bill(
    db: AsyncSession,
    tenant_id: str | None,
    bill_number: str,
    carrier_id: str | None,
    carrier_name: str | None,
    exclude_bill_id: str | None = None,
) -> FreightBill | None:
    """The earliest bill with the same normalized number from the same carrier (see ``duplicates``)."""
    tenant_id = normalize_tenant_id(tenant_id)
    carrier = await carrier_identity(db, tenant_id, carrier_id, carrier_name)
    matches = await find_duplicate_bills(db, tenant_id, bill_number, carrier, exclude_bill_id=exclude_bill_id)
    return matches[0] if matches else None


async def find_by_idempotency_key(
    db: AsyncSession,
    tenant_id: str | None,
    workflow_type: str,
    idempotency_key: str | None,
) -> FreightBill | None:
    if not idempotency_key:
        return None
    tenant_id = normalize_tenant_id(tenant_id)
    result = await db.execute(
        select(FreightBill).where(
            FreightBill.tenant_id == tenant_id,
            FreightBill.workflow_type == workflow_type,
            FreightBill.idempotency_key == idempotency_key,
        )
    )
    return result.scalars().first()


async def persist_result(
    db: AsyncSession,
    bill_id: str,
    state: dict,
    interrupted: bool,
    tenant_id: str | None = None,
    audit_from: int = 0,
) -> None:
    """Write agent findings, decision, confidence and status back to Postgres.

    ``audit_from`` skips audit events already persisted for this thread (a
    resumed thread's state still contains every earlier event).
    """
    tenant_id = normalize_tenant_id(tenant_id or state.get("tenant_id"))
    fb = await get_bill(db, bill_id, tenant_id)
    if not fb:
        logger.warning(f"persist_result: bill {bill_id} not found")
        return

    findings = unique_findings(state.get("findings", []))
    many = bool(state.get("lines"))
    settled = state.get("settlement")
    decision = state.get("reviewer_decision") or state.get("decision")
    confidence = state.get("confidence", 0.0)
    explanation = state.get("explanation", "")
    audit_events = state.get("audit", [])

    if interrupted and not explanation:
        # The agent writes its explanation after the review step; say now why it paused.
        problems = [f for f in findings if f.get("severity") in ("error", "warn") and f.get("message")]
        if many:
            problems.sort(key=lambda f: f["severity"] != "error")
        issues = [f"Line {f['line']}: {f['message']}" if f.get("line") else f["message"] for f in problems]
        explanation = (
            "Paused for review: " + "; ".join(issues[:3]) + ("." if not issues[-1].endswith(".") else "")
            if issues
            else f"Paused for review: confidence {confidence:.0%} is below the automatic approval threshold."
        )
        if many and settled:
            explanation = f"{summary(settled)}. {explanation}"

    fb.confidence_score = confidence
    fb.risk_score = (state.get("risk_assessment") or {}).get("score")
    fb.decision = decision
    fb.decision_reason = explanation
    existing_evidence = fb.evidence or {}
    result_evidence = {
        # Hundreds of lines would store thousands of passed checks; their amounts say the same.
        "findings": [f for f in findings if not (f.get("line") and f["severity"] == "ok")],
        "scoring_policy": state.get("scoring_policy", existing_evidence.get("scoring_policy")),
        "risk_assessment": state.get("risk_assessment"),
        "contract_ambiguous": bool(state.get("contract_ambiguous")),
        "chosen_contract": state.get("chosen_contract"),
        "ambiguity_note": state.get("ambiguity_note"),
        "shipment": state.get("shipment"),
        "bols_count": len(state.get("bols", [])),
        "prior_billed_weight": state.get("prior_billed_weight", 0),
        "prior_bill_ids": state.get("prior_bill_ids", []),
        "graph_anomalies": state.get("graph_anomalies", []),
    }
    if many:
        result_evidence["lines"] = [_line_evidence(part) for part in state["lines"]]
    else:
        existing_evidence = {k: v for k, v in existing_evidence.items() if k != "lines"}
    if settled:
        result_evidence["settlement"] = {k: v for k, v in settled.items() if k != "lines"}
        await store_settlement(db, tenant_id, bill_id, settled)
    matched_carrier_id = state.get("carrier_id") if not fb.carrier_id else None
    if matched_carrier_id:
        result_evidence["carrier_match"] = {
            "carrier_id": matched_carrier_id,
            "printed_name": fb.carrier_name,
            "method": next((ev.get("method") for ev in reversed(audit_events)
                            if ev.get("event") == "carrier_name_matched"), None),
        }
    fb.evidence = {**existing_evidence, **result_evidence}

    if interrupted:
        fb.status = FreightBillStatus.awaiting_review
    else:
        fb.status = _map_decision_to_status(decision)
    fb.approved_amount = fb.total_amount if fb.status == FreightBillStatus.approved else None
    if decision == "approve_payable":
        fb.approved_amount = settled["payable"]
    fb.processing_completed_at = datetime.utcnow()

    for ev in audit_events[audit_from:]:
        db.add(AuditLog(
            tenant_id=tenant_id,
            freight_bill_id=bill_id,
            event=ev.get("event", "unknown"),
            detail=ev,
        ))

    await db.commit()
    logger.info(f"[{bill_id}] Persisted: status={fb.status}, confidence={confidence:.2f}, decision={decision}")
    if matched_carrier_id:
        await adopt_matched_carrier(db, tenant_id, bill_id, matched_carrier_id)


def _line_evidence(part: dict) -> dict:
    """What decided one line of a long bill, without repeating whole records."""
    contract = part.get("chosen_contract")
    shipment = part.get("shipment")
    return {
        "line": part["bill"]["line_number"],
        "contract": {k: contract.get(k) for k in ("id", "effective_date", "expiry_date", "matched_rate_row")} if contract else None,
        "contract_ambiguous": bool(part.get("contract_ambiguous")),
        "ambiguity_note": part.get("ambiguity_note"),
        "shipment": {k: shipment.get(k) for k in ("id", "shipment_date", "status", "total_weight_kg")} if shipment else None,
        "bols_count": len(part.get("bols") or []),
        "delivered_weight_kg": round(sum(b.get("actual_weight_kg") or 0 for b in part.get("bols") or []), 3),
        "prior_billed_weight": part.get("prior_billed_weight", 0),
        "prior_bill_ids": part.get("prior_bill_ids") or [],
    }


async def adopt_matched_carrier(db: AsyncSession, tenant_id: str, bill_id: str, carrier_id: str) -> bool:
    """Store the carrier the audit matched by name, so later duplicate checks,
    filters and per-carrier totals see it.

    Skipped when another bill from that carrier already holds the same number
    (this bill is then its duplicate, and the unique key allows only one). A
    concurrent writer can still win the race; its unique violation is rolled
    back here and the bill keeps no carrier ID.
    """
    holder = aliased(FreightBill)
    statement = (
        update(FreightBill)
        .where(
            FreightBill.tenant_id == tenant_id,
            FreightBill.id == bill_id,
            FreightBill.carrier_id.is_(None),
            ~exists().where(
                holder.tenant_id == tenant_id,
                holder.carrier_id == carrier_id,
                holder.bill_number == FreightBill.bill_number,
            ),
        )
        .values(carrier_id=carrier_id)
        .execution_options(synchronize_session=False)
    )
    try:
        adopted = (await db.execute(statement)).rowcount == 1
        await db.commit()
    except IntegrityError:
        await db.rollback()
        adopted = False
    if not adopted:
        logger.info("[%s] Matched carrier %s not stored: another bill from it holds this number", bill_id, carrier_id)
    return adopted


def submitted_carrier_id(fb: FreightBill) -> str | None:
    """The bill's carrier ID unless the audit set it from the printed name."""
    match = (fb.evidence or {}).get("carrier_match") or {}
    return None if fb.carrier_id and fb.carrier_id == match.get("carrier_id") else fb.carrier_id


class BillNotFound(LookupError):
    pass


class InvalidBillState(ValueError):
    pass


async def _locked_bill(db: AsyncSession, bill_id: str, tenant_id: str) -> FreightBill:
    result = await db.execute(
        select(FreightBill)
        .where(FreightBill.id == bill_id, FreightBill.tenant_id == tenant_id)
        .with_for_update()
    )
    fb = result.scalars().first()
    if not fb:
        raise BillNotFound(f"Freight bill {bill_id} not found")
    return fb


async def apply_reviewer_decision(
    db: AsyncSession,
    bill_id: str,
    reviewer_decision: str,
    reviewer_notes: str | None,
    tenant_id: str | None = None,
    reviewer: str | None = None,
    correlation_id: str | None = None,
) -> FreightBill:
    """Accept one review under a row lock; a concurrent second decision gets InvalidBillState."""
    tenant_id = normalize_tenant_id(tenant_id)
    fb = await _locked_bill(db, bill_id, tenant_id)
    if fb.status == FreightBillStatus.failed:
        raise InvalidBillState(f"Bill {bill_id} failed during audit; re-audit it instead of reviewing")
    if fb.status != FreightBillStatus.awaiting_review or not fb.thread_id:
        raise InvalidBillState(f"Bill {bill_id} is not awaiting review (current: {fb.status.value if fb.status else 'unknown'})")

    if reviewer_decision == "approve_payable":
        payable = ((fb.evidence or {}).get("settlement") or {}).get("payable")
        if payable is None:
            raise InvalidBillState(f"Bill {bill_id} has no payable amount yet; re-audit it first")
        if not 0 < payable < float(fb.total_amount or 0):
            raise InvalidBillState(
                f"Bill {bill_id} has no part to pay separately: ₹{payable:,.2f} of ₹{float(fb.total_amount or 0):,.2f} is payable")

    fb.reviewer_decision = reviewer_decision
    fb.reviewer_notes = reviewer_notes
    fb.reviewed_by = reviewer
    fb.reviewed_at = datetime.utcnow()
    fb.status = FreightBillStatus.processing
    if correlation_id:
        fb.correlation_id = correlation_id

    db.add(AuditLog(
        tenant_id=tenant_id,
        freight_bill_id=bill_id,
        event="reviewer_decision_submitted",
        detail={"decision": reviewer_decision, "notes": reviewer_notes, "actor": reviewer,
                "correlation_id": correlation_id},
    ))
    await db.commit()
    return fb


STALE_PENDING_SECONDS = 120

RESULT_EVIDENCE_KEYS = {
    "findings", "chosen_contract", "ambiguity_note", "shipment", "bols_count",
    "prior_billed_weight", "prior_bill_ids", "graph_anomalies",
    "scoring_policy", "risk_assessment", "contract_ambiguous", "carrier_match", "settlement", "lines",
}


async def reset_for_reaudit(
    db: AsyncSession,
    bill_id: str,
    tenant_id: str | None,
    actor: str | None = None,
    correlation_id: str | None = None,
    reason: str = "reaudit_requested",
    changes: dict | None = None,
) -> FreightBill:
    """Clear the previous outcome and return the bill to pending for a fresh thread."""
    tenant_id = normalize_tenant_id(tenant_id)
    fb = await _locked_bill(db, bill_id, tenant_id)
    # A pending bill whose queue message was lost (publish failure, broker
    # flush) can be re-queued once it has been idle; the worker claim is atomic,
    # so a late original message is harmless.
    last_touch = fb.updated_at or fb.created_at
    stale_pending = (
        fb.status == FreightBillStatus.pending
        and last_touch is not None
        and (datetime.utcnow() - last_touch).total_seconds() >= STALE_PENDING_SECONDS
    )
    if fb.status in {FreightBillStatus.pending, FreightBillStatus.processing} and not stale_pending:
        raise InvalidBillState(f"Bill {bill_id} is already {fb.status.value}; wait for the current audit to finish")

    previous = {"status": fb.status.value if fb.status else None, "decision": fb.decision,
                "confidence": fb.confidence_score}
    fb.carrier_id = submitted_carrier_id(fb)  # match the printed name afresh
    fb.status = FreightBillStatus.pending
    fb.decision = None
    fb.confidence_score = None
    fb.risk_score = None
    fb.decision_reason = None
    fb.reviewer_decision = None
    fb.reviewer_notes = None
    fb.reviewed_by = None
    fb.reviewed_at = None
    await forget_threads(db, [fb.thread_id])
    fb.thread_id = None
    fb.processing_started_at = None
    fb.processing_completed_at = None
    fb.evidence = {k: v for k, v in (fb.evidence or {}).items() if k not in RESULT_EVIDENCE_KEYS} or None
    await clear_settlement(db, tenant_id, bill_id)
    if correlation_id:
        fb.correlation_id = correlation_id
    db.add(AuditLog(
        tenant_id=tenant_id,
        freight_bill_id=bill_id,
        event=reason,
        detail={"actor": actor, "previous": previous, "changes": changes, "correlation_id": correlation_id},
    ))
    await db.flush()
    return fb


async def get_audit_entries(
    db: AsyncSession, bill_id: str, tenant_id: str | None = None, limit: int | None = None,
) -> list[AuditLog]:
    tenant_id = normalize_tenant_id(tenant_id)
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.tenant_id == tenant_id, AuditLog.freight_bill_id == bill_id)
        .order_by(AuditLog.created_at.asc())
        .limit(limit)
    )
    return result.scalars().all()
