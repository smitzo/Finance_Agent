"""Celery tasks and API-facing enqueue helpers."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Coroutine

from celery.signals import worker_process_shutdown

from app.agent.checkpoint import close_agent_runtime
from app.agent.execution import is_transient, process_agent_for_bill, resume_agent_for_bill
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)
_worker_loop: asyncio.AbstractEventLoop | None = None
MAX_RETRIES = 3


def _run(coroutine: Coroutine[Any, Any, Any]) -> Any:
    """Reuse one event loop per prefork child so async pools stay loop-bound."""
    global _worker_loop
    if _worker_loop is None or _worker_loop.is_closed():
        _worker_loop = asyncio.new_event_loop()
    return _worker_loop.run_until_complete(coroutine)


@celery_app.task(bind=True, name="freightflow.process_bill", max_retries=MAX_RETRIES)
def process_bill_task(self, bill_id: str, tenant_or_bill: str | dict, correlation_id: str) -> dict:
    # Messages queued by older releases carried the whole bill dict.
    tenant_id = tenant_or_bill.get("tenant_id", "default") if isinstance(tenant_or_bill, dict) else tenant_or_bill
    can_retry = self.request.retries < self.max_retries
    try:
        outcome = _run(process_agent_for_bill(bill_id, tenant_id, correlation_id, self.request.id, can_retry))
    except Exception as exc:
        if can_retry and is_transient(exc):
            raise self.retry(exc=exc, countdown=min(60, 5 * 2 ** self.request.retries))
        raise
    return {"bill_id": bill_id, "status": outcome}


@celery_app.task(bind=True, name="freightflow.resume_bill", max_retries=MAX_RETRIES)
def resume_bill_task(
    self,
    bill_id: str,
    tenant_id: str,
    thread_id: str,
    reviewer_decision: str,
    reviewer_notes: str | None,
    correlation_id: str,
    reviewer: str | None = None,
) -> dict:
    outcome = _run(
        resume_agent_for_bill(
            bill_id,
            tenant_id,
            thread_id,
            reviewer_decision,
            reviewer_notes,
            correlation_id,
            self.request.id,
            reviewer,
        )
    )
    return {"bill_id": bill_id, "status": outcome}


def enqueue_bill(bill_id: str, tenant_id: str, correlation_id: str) -> str:
    result = process_bill_task.delay(bill_id, tenant_id, correlation_id)
    return result.id


def republish_bill(bill_id: str, tenant_id: str, correlation_id: str, task_id: str) -> str:
    """Publish an audit again under its original task id, so the worker's claim
    treats it as a redelivery of the run that already holds the bill."""
    result = process_bill_task.apply_async(args=(bill_id, tenant_id, correlation_id), task_id=task_id)
    return result.id


def enqueue_review_resume(
    bill_id: str,
    tenant_id: str,
    thread_id: str,
    reviewer_decision: str,
    reviewer_notes: str | None,
    correlation_id: str,
    reviewer: str | None = None,
) -> str:
    result = resume_bill_task.delay(
        bill_id,
        tenant_id,
        thread_id,
        reviewer_decision,
        reviewer_notes,
        correlation_id,
        reviewer,
    )
    return result.id


@worker_process_shutdown.connect
def close_worker_runtime(**_kwargs) -> None:
    global _worker_loop
    if _worker_loop is None or _worker_loop.is_closed():
        return
    try:
        _worker_loop.run_until_complete(close_agent_runtime())
    finally:
        _worker_loop.close()
        _worker_loop = None
