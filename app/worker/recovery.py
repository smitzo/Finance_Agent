"""Re-publish queue messages that the broker lost, from PostgreSQL state.

The Celery queue is a delivery channel, not the record of work: each bill's
row says what it still needs. A memory-only broker that restarts (Render's
free Key Value), or a publish that fails after the row was committed, leaves
bills ``pending`` or ``processing`` with no message to move them on.

Each sweep selects rows that have been idle for too long and publishes their
message again:

* ``pending`` and idle past the pending window: a new audit message.
* ``processing`` with a reviewer decision and thread: the reviewer resume.
* other ``processing`` rows: the audit again under the same Celery task id,
  which ``claim_bill`` accepts as a redelivery of its own task.

Rows are locked ``FOR UPDATE SKIP LOCKED``, so concurrent sweepers never pick
the same bill, and every republished row is touched so it waits another full
window. Worker claims are atomic and resumes check status and thread, so a
late original message that does arrive is skipped.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.models.db_models import AuditLog, FreightBill, FreightBillStatus
from app.services.checkpoint_cleanup import prune_orphaned_threads
from app.worker import tasks

logger = logging.getLogger(__name__)

AUDIT = "process_bill"
RESUME = "resume_bill"


@dataclass
class RecoveryReport:
    audits: int = 0
    resumes: int = 0
    publish_failed: bool = False

    @property
    def total(self) -> int:
        return self.audits + self.resumes


@dataclass(frozen=True)
class _Work:
    """The plain values one republish needs, copied off the ORM row."""

    bill_id: str
    tenant_id: str
    status: FreightBillStatus
    correlation_id: str
    celery_task_id: str | None
    thread_id: str | None
    reviewer_decision: str | None
    reviewer_notes: str | None
    reviewed_by: str | None

    @classmethod
    def of(cls, fb: FreightBill) -> "_Work":
        return cls(
            fb.id, fb.tenant_id, fb.status, fb.correlation_id or "", fb.celery_task_id,
            fb.thread_id, fb.reviewer_decision, fb.reviewer_notes, fb.reviewed_by,
        )

    @property
    def is_resume(self) -> bool:
        return self.status == FreightBillStatus.processing and bool(self.reviewer_decision and self.thread_id)


def _publish(work: _Work) -> tuple[str, str, bool]:
    """Publish the message this row is waiting for.

    Returns (task kind, Celery task id, whether the bill goes back to pending).
    Synchronous: the broker client blocks, so callers run it off the event loop.
    """
    if work.is_resume:
        task_id = tasks.enqueue_review_resume(
            work.bill_id, work.tenant_id, work.thread_id or "", work.reviewer_decision or "",
            work.reviewer_notes, work.correlation_id, work.reviewed_by,
        )
        return RESUME, task_id, False
    if work.status == FreightBillStatus.processing and work.celery_task_id:
        task_id = tasks.republish_bill(work.bill_id, work.tenant_id, work.correlation_id, work.celery_task_id)
        return AUDIT, task_id, False
    # Pending, or processing without a task id to reclaim: start over.
    return AUDIT, tasks.enqueue_bill(work.bill_id, work.tenant_id, work.correlation_id), work.status != FreightBillStatus.pending


async def recover_lost_messages(
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    now: datetime | None = None,
) -> RecoveryReport:
    """Run one sweep. A publish failure stops the sweep; the rest wait for the next one."""
    settings = get_settings()
    if session_factory is None:
        from app.db.session import AsyncSessionLocal

        session_factory = AsyncSessionLocal
    now = now or datetime.utcnow()
    pending_cutoff = now - timedelta(seconds=settings.queue_recovery_pending_seconds)
    stall_cutoff = now - timedelta(seconds=settings.queue_recovery_stall_seconds)
    last_touch = func.coalesce(FreightBill.updated_at, FreightBill.created_at)
    report = RecoveryReport()

    async with session_factory() as db:
        rows = (await db.execute(
            select(FreightBill)
            .where(or_(
                and_(FreightBill.status == FreightBillStatus.pending, last_touch < pending_cutoff),
                and_(FreightBill.status == FreightBillStatus.processing, last_touch < stall_cutoff),
            ))
            .order_by(last_touch)
            .limit(settings.queue_recovery_batch)
            .with_for_update(skip_locked=True)
        )).scalars().all()

        for fb in rows:
            work = _Work.of(fb)
            idle_since = fb.updated_at or fb.created_at
            try:
                kind, task_id, requeued = await asyncio.to_thread(_publish, work)
            except Exception as exc:
                # Keep what was already published; the broker is probably down.
                report.publish_failed = True
                logger.warning("Queue recovery: publish failed for %s (%s); retrying next sweep",
                               work.bill_id, type(exc).__name__)
                break
            if requeued:
                fb.status = FreightBillStatus.pending
            fb.celery_task_id = task_id
            fb.updated_at = now
            db.add(AuditLog(
                tenant_id=work.tenant_id,
                freight_bill_id=work.bill_id,
                event="queue_message_recovered",
                detail={
                    "task": kind,
                    "status": work.status.value,
                    "celery_task_id": task_id,
                    "idle_seconds": int((now - idle_since).total_seconds()) if idle_since else None,
                    "correlation_id": work.correlation_id,
                },
            ))
            if kind == RESUME:
                report.resumes += 1
            else:
                report.audits += 1
        await db.commit()

    if report.total:
        logger.info("Queue recovery: republished %d audit and %d resume message(s)",
                    report.audits, report.resumes)
    return report


async def prune_checkpoints() -> int:
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        return await prune_orphaned_threads(db)


async def run_recovery_loop(stop: asyncio.Event, interval_seconds: float, prune_every: float | None = None) -> None:
    """Sweep every interval until stopped; the first sweep waits one interval.

    Unused checkpoints are pruned with the first sweep and then every
    ``prune_every`` seconds (``checkpoint_prune_interval_seconds``).
    """
    if prune_every is None:
        prune_every = get_settings().checkpoint_prune_interval_seconds
    last_prune: float | None = None
    while True:
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
            return
        except asyncio.TimeoutError:
            pass
        try:
            await recover_lost_messages()
        except Exception as exc:  # the database may be briefly unreachable
            logger.warning("Queue recovery sweep failed: %s", exc)
        if last_prune is None or time.monotonic() - last_prune >= prune_every:
            last_prune = time.monotonic()
            try:
                removed = await prune_checkpoints()
                if removed:
                    logger.info("Checkpoint cleanup: removed %d unused threads", removed)
            except Exception as exc:
                logger.warning("Checkpoint cleanup failed: %s", exc)


class QueueRecovery:
    """Owns the background sweep for one API process."""

    def __init__(self) -> None:
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None

    @staticmethod
    def wanted() -> bool:
        settings = get_settings()
        # Eager mode runs tasks inline, inside this event loop: nothing is queued to lose.
        return settings.queue_recovery_enabled and not settings.celery_task_always_eager

    def start(self) -> None:
        interval = max(5, get_settings().queue_recovery_interval_seconds)
        self._task = asyncio.create_task(run_recovery_loop(self._stop, interval), name="queue-recovery")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stop.set()
        await self._task
        self._task = None
