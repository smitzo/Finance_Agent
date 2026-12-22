"""Queue recovery: which message each idle bill gets, and when the sweep runs."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.models.db_models import FreightBillStatus
from app.worker import recovery, tasks


def _work(status: FreightBillStatus, **overrides) -> recovery._Work:
    values = dict(
        bill_id="FB-1", tenant_id="acme", status=status, correlation_id="corr-1",
        celery_task_id=None, thread_id=None, reviewer_decision=None, reviewer_notes=None, reviewed_by=None,
    )
    return recovery._Work(**{**values, **overrides})


@pytest.fixture
def published(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(tasks, "enqueue_bill", lambda *a: calls.append(("enqueue", a)) or "new-task")
    monkeypatch.setattr(tasks, "republish_bill", lambda *a: calls.append(("republish", a)) or a[-1])
    monkeypatch.setattr(tasks, "enqueue_review_resume", lambda *a: calls.append(("resume", a)) or "resume-task")
    return calls


def test_pending_bill_gets_a_new_audit_message(published) -> None:
    assert recovery._publish(_work(FreightBillStatus.pending, celery_task_id="lost")) == ("process_bill", "new-task", False)
    assert published == [("enqueue", ("FB-1", "acme", "corr-1"))]


def test_stalled_audit_is_republished_under_its_own_task_id(published) -> None:
    result = recovery._publish(_work(FreightBillStatus.processing, celery_task_id="task-7"))
    assert result == ("process_bill", "task-7", False)
    assert published == [("republish", ("FB-1", "acme", "corr-1", "task-7"))]


def test_processing_without_task_id_goes_back_to_pending(published) -> None:
    assert recovery._publish(_work(FreightBillStatus.processing)) == ("process_bill", "new-task", True)


def test_queued_review_resume_is_republished_with_the_decision(published) -> None:
    work = _work(FreightBillStatus.processing, celery_task_id="t", thread_id="thread-1",
                 reviewer_decision="approve", reviewer_notes="ok", reviewed_by="maya")
    assert recovery._publish(work) == ("resume_bill", "resume-task", False)
    assert published == [("resume", ("FB-1", "acme", "thread-1", "approve", "ok", "corr-1", "maya"))]


def test_republish_bill_keeps_the_task_id(monkeypatch) -> None:
    captured = {}

    def fake_apply_async(args, task_id):
        captured.update(args=args, task_id=task_id)
        return SimpleNamespace(id=task_id)

    monkeypatch.setattr(tasks.process_bill_task, "apply_async", fake_apply_async)
    assert tasks.republish_bill("FB-1", "acme", "corr-1", "task-7") == "task-7"
    assert captured == {"args": ("FB-1", "acme", "corr-1"), "task_id": "task-7"}


@pytest.mark.parametrize(("enabled", "eager", "wanted"), [(True, False, True), (False, False, False), (True, True, False)])
def test_recovery_runs_only_with_a_real_broker(monkeypatch, enabled, eager, wanted) -> None:
    settings = SimpleNamespace(queue_recovery_enabled=enabled, celery_task_always_eager=eager)
    monkeypatch.setattr(recovery, "get_settings", lambda: settings)
    assert recovery.QueueRecovery.wanted() is wanted


@pytest.mark.asyncio
async def test_loop_sweeps_each_interval_and_stops(monkeypatch) -> None:
    sweeps = []

    async def fake_sweep():
        sweeps.append(1)
        if len(sweeps) == 1:
            raise RuntimeError("database briefly unreachable")

    async def fake_prune():
        return 0

    monkeypatch.setattr(recovery, "recover_lost_messages", fake_sweep)
    monkeypatch.setattr(recovery, "prune_checkpoints", fake_prune)
    stop = asyncio.Event()
    loop = asyncio.create_task(recovery.run_recovery_loop(stop, 0.01))
    while len(sweeps) < 3:
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(loop, timeout=1)
    assert len(sweeps) >= 3  # a failed sweep does not end the loop


@pytest.mark.asyncio
async def test_loop_prunes_checkpoints_first_then_per_interval(monkeypatch) -> None:
    sweeps, prunes = [], []

    async def fake_sweep():
        sweeps.append(1)

    async def fake_prune():
        prunes.append(1)
        if len(prunes) == 1:
            raise RuntimeError("cleanup failed")  # must not end the loop
        return 3

    monkeypatch.setattr(recovery, "recover_lost_messages", fake_sweep)
    monkeypatch.setattr(recovery, "prune_checkpoints", fake_prune)
    stop = asyncio.Event()
    loop = asyncio.create_task(recovery.run_recovery_loop(stop, 0.01, prune_every=0.2))
    while len(sweeps) < 5:
        await asyncio.sleep(0.01)
    assert len(prunes) == 1  # with the first sweep only, until the prune interval passes
    while len(prunes) < 2:
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(loop, timeout=1)
    assert len(sweeps) > 5
