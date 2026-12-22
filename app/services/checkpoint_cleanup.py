"""
Removal of LangGraph checkpoints that no bill needs any more.

Every audit runs in a new thread whose checkpoints hold the whole bill
(including extra ERP fields) and the contract, shipment and delivery records
it was checked against. A thread is needed only while its bill is pending,
being audited or waiting for a reviewer, because a review resumes it. After
that the bill row and audit log hold the outcome, so the thread is deleted:

* by the worker, once the run or resume reaches a final decision;
* here, in the same transaction, when a bill is re-audited or deleted, or a
  workspace's data is removed;
* by ``prune_orphaned_threads``, which the API's recovery loop runs hourly to
  catch threads left by failed runs, retries and earlier versions.

``claim_bill`` commits a bill's thread ID before the graph writes its first
checkpoint, so a thread that has checkpoints and is live is always referenced
by its bill when the sweep looks.

The tables are LangGraph's (``AsyncPostgresSaver.setup``); the list below is
what its ``adelete_thread`` clears, and a test keeps the two in step.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import FreightBillStatus

CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
LIVE_STATUSES = (FreightBillStatus.pending, FreightBillStatus.processing, FreightBillStatus.awaiting_review)
PRUNE_BATCH = 500


async def _checkpoint_tables_exist(db: AsyncSession) -> bool:
    return bool((await db.execute(text("SELECT to_regclass('checkpoints') IS NOT NULL"))).scalar())


async def forget_threads(db: AsyncSession, thread_ids: Iterable[str | None]) -> int:
    """Delete these threads' checkpoints in the caller's transaction."""
    ids = sorted({t for t in thread_ids if t})
    if not ids or not await _checkpoint_tables_exist(db):
        return 0
    for table in CHECKPOINT_TABLES:
        await db.execute(text(f"DELETE FROM {table} WHERE thread_id = ANY(:ids)"), {"ids": ids})
    return len(ids)


async def prune_orphaned_threads(db: AsyncSession, batch: int = PRUNE_BATCH) -> int:
    """Delete every thread no live bill refers to, committing one batch at a time."""
    if not await _checkpoint_tables_exist(db):
        return 0
    orphans = text(
        """
        SELECT t.thread_id FROM (
            SELECT thread_id FROM checkpoints
            UNION SELECT thread_id FROM checkpoint_writes
            UNION SELECT thread_id FROM checkpoint_blobs
        ) t
        WHERE NOT EXISTS (
            SELECT 1 FROM freight_bills b
            WHERE b.thread_id = t.thread_id AND b.status::text = ANY(:live)
        )
        LIMIT :batch
        """
    )
    live = [status.value for status in LIVE_STATUSES]
    removed = 0
    while True:
        ids = (await db.execute(orphans, {"live": live, "batch": batch})).scalars().all()
        removed += await forget_threads(db, ids)
        await db.commit()
        if len(ids) < batch:
            return removed
