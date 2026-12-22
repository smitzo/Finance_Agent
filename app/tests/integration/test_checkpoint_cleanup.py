"""Checkpoint threads are deleted once no bill needs them, on PostgreSQL.

Run with DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import os
import sys
import uuid

import pytest
import pytest_asyncio
from langgraph.graph import END, StateGraph
from sqlalchemy import delete, select, text

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]


@pytest_asyncio.fixture
async def saver():
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    from app.agent.checkpoint import checkpoint_database_url

    async with AsyncPostgresSaver.from_conn_string(checkpoint_database_url(TEST_DATABASE_URL)) as instance:
        await instance.setup()
        yield instance


@pytest_asyncio.fixture
async def tenant():
    from app.db.session import AsyncSessionLocal, engine
    from app.models.db_models import AuditLog, BillOfLading, Carrier, CarrierContract, FreightBill, Shipment

    tenant_id = f"ck-{uuid.uuid4().hex[:10]}"
    scope = tenant_id.upper()
    async with AsyncSessionLocal() as db:
        db.add(Carrier(id=f"{scope}-CAR", tenant_id=tenant_id, name="Konkan Roadways Pvt Ltd", carrier_code="KRW"))
        await db.flush()
        db.add(CarrierContract(
            id=f"{scope}-CC", tenant_id=tenant_id, carrier_id=f"{scope}-CAR",
            effective_date="2025-04-01", expiry_date="2026-03-31", status="active",
            rate_card=[{"lane": "DEL-BOM", "rate_per_kg": 12.0, "min_charge": 5000, "fuel_surcharge_percent": 8}],
        ))
        await db.flush()
        for n in (1, 2):
            db.add(Shipment(id=f"{scope}-SHP-{n}", tenant_id=tenant_id, carrier_id=f"{scope}-CAR",
                            contract_id=f"{scope}-CC", lane="DEL-BOM", shipment_date="2025-06-01", total_weight_kg=1000))
            await db.flush()
            db.add(BillOfLading(id=f"{scope}-BOL-{n}", tenant_id=tenant_id, shipment_id=f"{scope}-SHP-{n}",
                                delivery_date="2025-06-04", actual_weight_kg=1000))
        await db.commit()
    yield tenant_id, scope
    async with AsyncSessionLocal() as db:
        for model in (AuditLog, FreightBill, BillOfLading, Shipment, CarrierContract, Carrier):
            await db.execute(delete(model).where(model.tenant_id == tenant_id))
        await db.commit()
    await engine.dispose()


async def _write_thread(saver, thread_id: str) -> None:
    builder = StateGraph(dict)
    builder.add_node("step", lambda state: {"value": state["value"] + 1})
    builder.set_entry_point("step")
    builder.add_edge("step", END)
    await builder.compile(checkpointer=saver).ainvoke({"value": 1}, {"configurable": {"thread_id": thread_id}})


async def _rows(thread_id: str) -> int:
    from app.db.session import AsyncSessionLocal
    from app.services.checkpoint_cleanup import CHECKPOINT_TABLES

    async with AsyncSessionLocal() as db:
        return sum([
            (await db.execute(text(f"SELECT count(*) FROM {table} WHERE thread_id = :t"), {"t": thread_id})).scalar()
            for table in CHECKPOINT_TABLES
        ])


async def _bill(tenant_id: str, scope: str, suffix: str, *, rate: float = 12.0, shipment: int = 1,
                status: str = "pending", thread_id: str | None = None) -> str:
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill, FreightBillStatus

    base = 1000 * rate
    fuel = base * 0.08
    gst = round((base + fuel) * 0.18, 2)
    bill_id = f"{scope}-FB-{suffix}"
    async with AsyncSessionLocal() as db:
        db.add(FreightBill(
            id=bill_id, tenant_id=tenant_id, workflow_type="freight_audit", carrier_id=f"{scope}-CAR",
            carrier_name="Konkan Roadways Pvt Ltd", bill_number=f"INV-{suffix}", bill_date="2025-06-10",
            shipment_reference=f"{scope}-SHP-{shipment}", lane="DEL-BOM", billed_weight_kg=1000, rate_per_kg=rate,
            billing_unit="kg", base_charge=base, fuel_surcharge=fuel, gst_amount=gst, total_amount=base + fuel + gst,
            status=FreightBillStatus(status), thread_id=thread_id,
        ))
        await db.commit()
    return bill_id


@pytest.mark.asyncio
async def test_cleanup_covers_every_table_langgraph_keys_by_thread(saver):
    from app.db.session import AsyncSessionLocal, engine
    from app.services.checkpoint_cleanup import CHECKPOINT_TABLES

    async with AsyncSessionLocal() as db:
        tables = set((await db.execute(text(
            "SELECT table_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND column_name = 'thread_id' AND table_name LIKE 'checkpoint%'"
        ))).scalars())
    await engine.dispose()
    assert tables == set(CHECKPOINT_TABLES)


@pytest.mark.asyncio
async def test_forget_threads_removes_a_thread_completely(saver):
    from app.db.session import AsyncSessionLocal, engine
    from app.services.checkpoint_cleanup import forget_threads

    kept, gone = f"t-{uuid.uuid4().hex}", f"t-{uuid.uuid4().hex}"
    await _write_thread(saver, kept)
    await _write_thread(saver, gone)
    async with AsyncSessionLocal() as db:
        assert await forget_threads(db, [gone, None]) == 1
        await db.commit()
    assert await saver.aget_tuple({"configurable": {"thread_id": gone}}) is None
    assert await _rows(gone) == 0 and await _rows(kept) > 0
    async with AsyncSessionLocal() as db:
        await forget_threads(db, [kept])
        await db.commit()
    await engine.dispose()


@pytest.mark.asyncio
async def test_prune_keeps_only_threads_of_live_bills(saver, tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.checkpoint_cleanup import prune_orphaned_threads

    tenant_id, scope = tenant
    threads = {name: f"thread-{tenant_id}-{name}-{uuid.uuid4().hex}" for name in
               ("review", "processing", "approved", "orphan")}
    for thread_id in threads.values():
        await _write_thread(saver, thread_id)
    await _bill(tenant_id, scope, "R", status="awaiting_review", thread_id=threads["review"])
    await _bill(tenant_id, scope, "P", status="processing", thread_id=threads["processing"])
    await _bill(tenant_id, scope, "A", status="approved", thread_id=threads["approved"])

    async with AsyncSessionLocal() as db:
        removed = await prune_orphaned_threads(db, batch=1)  # several batches
    assert removed >= 2
    assert await _rows(threads["review"]) > 0 and await _rows(threads["processing"]) > 0
    assert await _rows(threads["approved"]) == 0 and await _rows(threads["orphan"]) == 0


@pytest.mark.asyncio
async def test_reaudit_bill_delete_and_data_removal_drop_threads(saver, tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.admin_data_service import clear_all_data
    from app.services.freight_service import reset_for_reaudit

    tenant_id, scope = tenant
    held, other = f"thread-{tenant_id}-held", f"thread-{tenant_id}-other"
    await _write_thread(saver, held)
    await _write_thread(saver, other)
    bill = await _bill(tenant_id, scope, "H", status="awaiting_review", thread_id=held)
    await _bill(tenant_id, scope, "O", status="awaiting_review", thread_id=other, shipment=2)

    async with AsyncSessionLocal() as db:
        await reset_for_reaudit(db, bill, tenant_id)
        await db.commit()
    assert await _rows(held) == 0 and await _rows(other) > 0

    async with AsyncSessionLocal() as db:
        await clear_all_data(db, tenant_id)
    assert await _rows(other) == 0


@pytest.mark.asyncio
@pytest.mark.skipif(sys.version_info < (3, 11), reason="LangGraph interrupts in async nodes need Python 3.11+")
async def test_worker_deletes_a_thread_once_its_bill_is_decided(saver, tenant):
    from app.agent.checkpoint import close_agent_runtime
    from app.agent.execution import process_agent_for_bill, resume_agent_for_bill
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill
    from app.services.freight_service import apply_reviewer_decision

    tenant_id, scope = tenant
    clean = await _bill(tenant_id, scope, "C")
    overcharged = await _bill(tenant_id, scope, "X", rate=12.4, shipment=2)

    async def thread_of(bill_id: str) -> str:
        async with AsyncSessionLocal() as db:
            return (await db.execute(select(FreightBill.thread_id).where(
                FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id,
            ))).scalar_one()

    try:
        assert await process_agent_for_bill(clean, tenant_id, "it") == "completed"
        assert await _rows(await thread_of(clean)) == 0

        assert await process_agent_for_bill(overcharged, tenant_id, "it") == "paused"
        paused_thread = await thread_of(overcharged)
        assert await _rows(paused_thread) > 0  # the review resumes this thread

        async with AsyncSessionLocal() as db:
            await apply_reviewer_decision(db, overcharged, "approve", "ok", tenant_id=tenant_id, reviewer="it")
        assert await resume_agent_for_bill(overcharged, tenant_id, paused_thread, "approve", "ok", "it") == "completed"
        assert await _rows(paused_thread) == 0
    finally:
        await close_agent_runtime()
