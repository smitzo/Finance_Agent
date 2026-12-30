"""Agent execution service used exclusively by Celery workers.

A task carries only identifiers. The worker claims the bill atomically, loads
it from PostgreSQL (so corrections made before the run are honoured), runs or
resumes the durable LangGraph thread, and persists the outcome. Transient
infrastructure errors put the bill back to ``pending`` for a retry; anything
else marks it ``failed`` so an operator can re-audit it.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from langgraph.types import Command
from sqlalchemy import or_, update
from structlog.contextvars import bind_contextvars, clear_contextvars

from app.agent.checkpoint import delete_thread, get_agent
from app.config import get_settings
from app.db.session import AsyncSessionLocal
from app.models.db_models import AuditLog, FreightBill, FreightBillLine, FreightBillStatus
from app.services.bill_lines import line_values, load_lines
from app.services.freight_service import INGEST_ALLOWED_FIELDS, get_bill, persist_result
from app.services.graph_service import bill_properties, get_graph_service
from app.services.scoring_policy import active_policy

logger = logging.getLogger(__name__)
settings = get_settings()


class TransientAgentError(Exception):
    """Infrastructure failure worth retrying (database, broker, network)."""


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionError, TimeoutError, TransientAgentError)):
        return True
    name = type(exc).__name__
    return name in {"OperationalError", "InterfaceError", "ServiceUnavailable", "SessionExpired", "PoolTimeout"}


def _initial_state(bill_id: str, tenant_id: str, bill: dict) -> dict:
    return {
        "bill": bill,
        "bill_id": bill_id,
        "tenant_id": tenant_id,
        "carrier": None,
        "carrier_id": bill.get("carrier_id"),
        "all_candidate_contracts": [],
        "chosen_contract": None,
        "shipment": None,
        "bols": [],
        "prior_billed_weight": 0.0,
        "prior_bill_ids": [],
        "prior_extra_charges": {},
        "prior_lines": [],
        "lr_billed_on": [],
        "lines": [],
        "settlement": None,
        "existing_bill_ids": [],
        "graph_anomalies": [],
        "findings": [],
        "ambiguity_note": None,
        "contract_ambiguous": False,
        "confidence": 0.0,
        "decision": None,
        "explanation": None,
        "reviewer_decision": None,
        "reviewer_notes": None,
        "audit": [],
    }


def bill_payload(fb: FreightBill, lines: list[FreightBillLine] | None = None) -> dict:
    """The bill as the agent sees it: ingest fields, its lines, plus preserved extra fields."""
    data = {}
    for key in INGEST_ALLOWED_FIELDS:
        value = getattr(fb, key, None)
        if hasattr(value, "is_finite"):  # Decimal -> float for rule arithmetic and JSON checkpoints
            value = float(value)
        data[key] = value
    extra = (fb.evidence or {}).get("payload_extra_fields") or {}
    if lines:
        data["lines"] = [{"line_number": line.line_number, **line_values(line)} for line in lines]
    return {**extra, **data}


async def claim_bill(bill_id: str, tenant_id: str, thread_id: str, task_id: str | None) -> bool:
    """Move a pending bill to processing; also re-claims its own redelivered task."""
    async with AsyncSessionLocal() as db:
        conditions = [FreightBill.status == FreightBillStatus.pending]
        if task_id:
            conditions.append(
                (FreightBill.status == FreightBillStatus.processing) & (FreightBill.celery_task_id == task_id)
            )
        result = await db.execute(
            update(FreightBill)
            .where(FreightBill.id == bill_id, FreightBill.tenant_id == tenant_id, or_(*conditions))
            .values(
                status=FreightBillStatus.processing,
                thread_id=thread_id,
                celery_task_id=task_id,
                processing_started_at=datetime.utcnow(),
                processing_completed_at=None,
            )
            .returning(FreightBill.id)
        )
        claimed = result.first() is not None
        if claimed:
            fb = await get_bill(db, bill_id, tenant_id)
            if not (fb.evidence or {}).get("scoring_policy"):
                fb.evidence = {**(fb.evidence or {}), "scoring_policy": await active_policy(db, tenant_id)}
        await db.commit()
        return claimed


async def _forget_thread(thread_id: str) -> None:
    """The decision is persisted; the thread is no longer needed. Never fails the run."""
    try:
        await delete_thread(thread_id)
    except Exception as exc:  # the hourly sweep removes it instead
        logger.warning("Could not delete finished thread checkpoints: %s", exc)


async def _record_failure(bill_id: str, tenant_id: str, exc: BaseException, correlation_id: str, retrying: bool) -> None:
    async with AsyncSessionLocal() as db:
        fb = await get_bill(db, bill_id, tenant_id)
        if not fb:
            return
        if retrying:
            fb.status = FreightBillStatus.pending
            event = "agent_retry_scheduled"
        else:
            fb.status = FreightBillStatus.failed
            fb.decision = "error"
            fb.decision_reason = f"Agent error: {exc}"
            fb.processing_completed_at = datetime.utcnow()
            event = "agent_error"
        db.add(AuditLog(
            tenant_id=tenant_id,
            freight_bill_id=bill_id,
            event=event,
            detail={"error": str(exc)[:500], "error_type": type(exc).__name__, "correlation_id": correlation_id},
        ))
        await db.commit()


async def process_agent_for_bill(
    bill_id: str,
    tenant_id: str,
    correlation_id: str,
    task_id: str | None = None,
    can_retry: bool = False,
) -> str:
    """Run a new workflow for a pending bill. Returns completed|paused|skipped."""
    clear_contextvars()
    bind_contextvars(
        correlation_id=correlation_id,
        freight_bill_id=bill_id,
        tenant_id=tenant_id,
        celery_task_id=task_id,
    )
    thread_id = f"thread-{tenant_id}-{bill_id}-{uuid.uuid4().hex}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        if not await claim_bill(bill_id, tenant_id, thread_id, task_id):
            logger.info("Agent run skipped: bill is not pending (already claimed or finished)")
            return "skipped"
        logger.info("Agent run started")

        async with AsyncSessionLocal() as db:
            fb = await get_bill(db, bill_id, tenant_id)
            if fb is None:
                logger.warning("Agent run skipped: bill disappeared after claim")
                return "skipped"
            bill = bill_payload(fb, await load_lines(db, tenant_id, bill_id))
            policy_snapshot = fb.evidence["scoring_policy"]
            fb.correlation_id = correlation_id
            await db.commit()

        try:  # the projection is supplemental; never block an audit on it
            graph_service = get_graph_service()
            async with AsyncSessionLocal() as db:
                await graph_service.ensure_built(db, tenant_id)
            await graph_service.add_freight_bill(tenant_id, bill_id, bill_properties({**bill, "id": bill_id}))
        except Exception as exc:
            logger.warning("Graph projection update failed: %s", exc)

        agent = await get_agent()
        initial = {**_initial_state(bill_id, tenant_id, bill), "scoring_policy": policy_snapshot}
        async for _ in agent.astream(initial, config=config):
            pass
        state_snapshot = await agent.aget_state(config)
        interrupted = bool(getattr(state_snapshot, "next", None))
        async with AsyncSessionLocal() as db:
            await persist_result(db, bill_id, state_snapshot.values, interrupted=interrupted, tenant_id=tenant_id)
        logger.info("Agent run completed", extra={"interrupted": interrupted})
        if not interrupted:
            await _forget_thread(thread_id)
        return "paused" if interrupted else "completed"
    except Exception as exc:
        retrying = can_retry and is_transient(exc)
        logger.exception("Agent run failed (retrying=%s)", retrying)
        await _record_failure(bill_id, tenant_id, exc, correlation_id, retrying)
        raise
    finally:
        clear_contextvars()


async def resume_agent_for_bill(
    bill_id: str,
    tenant_id: str,
    thread_id: str,
    reviewer_decision: str,
    reviewer_notes: str | None,
    correlation_id: str,
    task_id: str | None = None,
    reviewer: str | None = None,
) -> str:
    """Resume an interrupted thread with the reviewer's decision."""
    clear_contextvars()
    bind_contextvars(
        correlation_id=correlation_id,
        freight_bill_id=bill_id,
        tenant_id=tenant_id,
        celery_task_id=task_id,
    )
    config = {"configurable": {"thread_id": thread_id}}

    try:
        async with AsyncSessionLocal() as db:
            fb = await get_bill(db, bill_id, tenant_id)
            if fb is None or fb.status != FreightBillStatus.processing or fb.thread_id != thread_id:
                logger.info("Agent resume skipped: bill is not waiting for this resume")
                return "skipped"

        agent = await get_agent()
        before = await agent.aget_state(config)
        if not getattr(before, "next", None):
            logger.info("Agent resume skipped: thread is not interrupted")
            return "skipped"
        persisted_events = len((before.values or {}).get("audit", []))
        logger.info("Agent resume started", extra={"reviewer_decision": reviewer_decision})

        resume_payload = {
            "reviewer_decision": reviewer_decision,
            "reviewer_notes": reviewer_notes or "",
            "reviewer": reviewer,
        }
        async for _ in agent.astream(Command(resume=resume_payload), config=config):
            pass
        state_snapshot = await agent.aget_state(config)
        async with AsyncSessionLocal() as db:
            await persist_result(
                db,
                bill_id,
                state_snapshot.values,
                interrupted=False,
                tenant_id=tenant_id,
                audit_from=persisted_events,
            )
        logger.info("Agent resume completed")
        await _forget_thread(thread_id)
        return "completed"
    except Exception as exc:
        logger.exception("Agent resume failed")
        async with AsyncSessionLocal() as db:
            fb = await get_bill(db, bill_id, tenant_id)
            if fb is not None and fb.status == FreightBillStatus.processing:
                # The thread is still interrupted; put the bill back in the queue.
                fb.status = FreightBillStatus.awaiting_review
                db.add(AuditLog(
                    tenant_id=tenant_id,
                    freight_bill_id=bill_id,
                    event="review_resume_failed",
                    detail={"error": str(exc)[:500], "correlation_id": correlation_id},
                ))
                await db.commit()
        raise
    finally:
        clear_contextvars()
