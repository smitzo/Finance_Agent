"""Queue recovery against real PostgreSQL row locks and timestamps.

Rows are dated in 2001 and the sweep runs "in 2001", so bills that other tests
left in the database are never old enough to be selected.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.db_models import AuditLog, FreightBill, FreightBillStatus
from app.worker import recovery, tasks

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]

NOW = datetime(2001, 1, 1, 12, 0, 0)


@pytest_asyncio.fixture
async def env(monkeypatch):
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tenant_id = f"recovery-{uuid.uuid4().hex[:10]}"
    published: list[tuple] = []

    def enqueue(*args):
        published.append(("process_bill", args))
        return f"new-{args[0]}"

    def republish(*args):
        published.append(("republish", args))
        return args[-1]

    def resume(*args):
        published.append(("resume_bill", args))
        return f"resume-{args[0]}"

    monkeypatch.setattr(tasks, "enqueue_bill", enqueue)
    monkeypatch.setattr(tasks, "republish_bill", republish)
    monkeypatch.setattr(tasks, "enqueue_review_resume", resume)
    yield factory, tenant_id, published
    async with factory() as db:
        await db.execute(delete(AuditLog).where(AuditLog.tenant_id == tenant_id))
        await db.execute(delete(FreightBill).where(FreightBill.tenant_id == tenant_id))
        await db.commit()
    await engine.dispose()


async def _add(factory, tenant_id, bill_id, status, idle_seconds, **fields) -> None:
    touched = NOW - timedelta(seconds=idle_seconds)
    async with factory() as db:
        db.add(FreightBill(
            id=bill_id, tenant_id=tenant_id, carrier_name="Carrier", bill_number=f"INV-{bill_id}",
            status=status, correlation_id=f"corr-{bill_id}", created_at=touched, updated_at=touched, **fields,
        ))
        await db.commit()


async def _bill(factory, tenant_id, bill_id) -> FreightBill:
    async with factory() as db:
        return (await db.execute(
            select(FreightBill).where(FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id)
        )).scalar_one()


async def _events(factory, tenant_id) -> list[AuditLog]:
    async with factory() as db:
        return list((await db.execute(
            select(AuditLog).where(AuditLog.tenant_id == tenant_id, AuditLog.event == "queue_message_recovered")
        )).scalars())


@pytest.mark.asyncio
async def test_sweep_republishes_only_idle_work(env) -> None:
    factory, tenant, published = env
    await _add(factory, tenant, "P-OLD", FreightBillStatus.pending, 600, celery_task_id="lost")
    await _add(factory, tenant, "P-NEW", FreightBillStatus.pending, 30)
    await _add(factory, tenant, "RUN-OLD", FreightBillStatus.processing, 1200, celery_task_id="task-run")
    await _add(factory, tenant, "RUN-NEW", FreightBillStatus.processing, 600, celery_task_id="task-busy")
    await _add(factory, tenant, "REVIEW", FreightBillStatus.processing, 1200, celery_task_id="t",
               thread_id="thread-r", reviewer_decision="approve", reviewer_notes="fine", reviewed_by="maya")
    await _add(factory, tenant, "DONE", FreightBillStatus.approved, 99_999)

    report = await recovery.recover_lost_messages(factory, now=NOW)

    assert (report.audits, report.resumes, report.publish_failed) == (2, 1, False)
    assert sorted(published) == sorted([
        ("process_bill", ("P-OLD", tenant, "corr-P-OLD")),
        ("republish", ("RUN-OLD", tenant, "corr-RUN-OLD", "task-run")),
        ("resume_bill", ("REVIEW", tenant, "thread-r", "approve", "fine", "corr-REVIEW", "maya")),
    ])
    pending = await _bill(factory, tenant, "P-OLD")
    assert (pending.status, pending.celery_task_id, pending.updated_at) == (FreightBillStatus.pending, "new-P-OLD", NOW)
    assert (await _bill(factory, tenant, "RUN-OLD")).celery_task_id == "task-run"
    assert {e.freight_bill_id for e in await _events(factory, tenant)} == {"P-OLD", "RUN-OLD", "REVIEW"}

    # Touched rows wait a full window before the next republish.
    published.clear()
    assert (await recovery.recover_lost_messages(factory, now=NOW + timedelta(seconds=60))).total == 0
    assert published == []


@pytest.mark.asyncio
async def test_broker_failure_keeps_unpublished_bills_for_the_next_sweep(env, monkeypatch) -> None:
    factory, tenant, published = env
    await _add(factory, tenant, "A", FreightBillStatus.pending, 900)
    await _add(factory, tenant, "B", FreightBillStatus.pending, 800)

    def flaky(*args):
        if args[0] == "B":
            raise ConnectionError("broker offline")
        published.append(("process_bill", args))
        return f"new-{args[0]}"

    monkeypatch.setattr(tasks, "enqueue_bill", flaky)
    report = await recovery.recover_lost_messages(factory, now=NOW)

    assert (report.audits, report.publish_failed) == (1, True)
    assert (await _bill(factory, tenant, "A")).updated_at == NOW
    b = await _bill(factory, tenant, "B")
    assert (b.status, b.celery_task_id) == (FreightBillStatus.pending, None)
    assert [e.freight_bill_id for e in await _events(factory, tenant)] == ["A"]


@pytest.mark.asyncio
async def test_concurrent_sweeps_never_publish_the_same_bill_twice(env) -> None:
    factory, tenant, published = env
    for i in range(6):
        await _add(factory, tenant, f"C{i}", FreightBillStatus.pending, 900 + i)

    reports = await asyncio.gather(*(recovery.recover_lost_messages(factory, now=NOW) for _ in range(3)))

    assert sum(r.total for r in reports) == 6
    assert sorted(args[0] for _, args in published) == [f"C{i}" for i in range(6)]
