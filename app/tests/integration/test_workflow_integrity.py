"""Workflow-integrity checks against a migrated PostgreSQL database.

Run with DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]


@pytest_asyncio.fixture
async def tenant():
    from app.db.session import AsyncSessionLocal, engine
    from app.models.db_models import AuditLog, BillOfLading, Carrier, CarrierContract, FreightBill, Shipment

    tenant_id = f"it-{uuid.uuid4().hex[:10]}"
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
        db.add(Shipment(id=f"{scope}-SHP", tenant_id=tenant_id, carrier_id=f"{scope}-CAR",
                        contract_id=f"{scope}-CC", lane="DEL-BOM", shipment_date="2025-06-01", total_weight_kg=1000))
        await db.flush()
        db.add_all([
            BillOfLading(id=f"{scope}-BOL-1", tenant_id=tenant_id, shipment_id=f"{scope}-SHP",
                         delivery_date="2025-06-04", actual_weight_kg=600),
            BillOfLading(id=f"{scope}-BOL-2", tenant_id=tenant_id, shipment_id=f"{scope}-SHP",
                         delivery_date="2025-06-07", actual_weight_kg=400),
        ])
        await db.commit()
    yield tenant_id, scope
    async with AsyncSessionLocal() as db:
        for model in (AuditLog, FreightBill, BillOfLading, Shipment, CarrierContract, Carrier):
            await db.execute(delete(model).where(model.tenant_id == tenant_id))
        await db.commit()
    await engine.dispose()


async def _bill(tenant_id: str, scope: str, suffix: str, weight: float, number: str, created: datetime,
                status: str = "pending") -> str:
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill, FreightBillStatus

    bill_id = f"{scope}-FB-{suffix}"
    async with AsyncSessionLocal() as db:
        db.add(FreightBill(
            id=bill_id, tenant_id=tenant_id, carrier_id=f"{scope}-CAR", carrier_name="Konkan Roadways Pvt Ltd",
            bill_number=number, bill_date="2025-06-10", shipment_reference=f"{scope}-SHP", lane="DEL-BOM",
            billed_weight_kg=weight, rate_per_kg=12.0, billing_unit="kg", base_charge=weight * 12,
            fuel_surcharge=0, gst_amount=0, total_amount=weight * 12,
            status=FreightBillStatus(status), created_at=created,
        ))
        await db.commit()
    return bill_id


@pytest.mark.asyncio
async def test_claim_is_atomic_and_idempotent(tenant):
    from app.agent.execution import claim_bill

    tenant_id, scope = tenant
    bill_id = await _bill(tenant_id, scope, "1", 600, "KRW/1", datetime(2025, 6, 10))
    first, second = await asyncio.gather(
        claim_bill(bill_id, tenant_id, "thread-a", "task-a"),
        claim_bill(bill_id, tenant_id, "thread-b", "task-b"),
    )
    assert sorted([first, second]) == [False, True]
    winner = "task-a" if first else "task-b"
    assert await claim_bill(bill_id, tenant_id, "thread-c", winner) is True  # redelivery of the same task
    assert await claim_bill(bill_id, tenant_id, "thread-d", "task-other") is False


@pytest.mark.asyncio
async def test_prior_weight_and_duplicates_follow_ingestion_order(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.audit_context import load_audit_context

    tenant_id, scope = tenant
    t0 = datetime(2025, 6, 10, 9)
    first = await _bill(tenant_id, scope, "1", 600, "KRW/25-26/00123", t0, "approved")
    rebill = await _bill(tenant_id, scope, "2", 1000, "KRW/25-26/00124", t0 + timedelta(minutes=1))
    second = await _bill(tenant_id, scope, "3", 400, "KRW/25-26/00125", t0 + timedelta(minutes=2))
    dup = await _bill(tenant_id, scope, "4", 600, "krw-25-26-00123", t0 + timedelta(minutes=3))
    await _bill(tenant_id, scope, "5", 999, "KRW/X", t0 + timedelta(minutes=4), "rejected")

    async with AsyncSessionLocal() as db:
        ctx_first = await load_audit_context(db, tenant_id, first, {"shipment_reference": f"{scope}-SHP", "bill_number": "KRW/25-26/00123", "lane": "DEL-BOM"}, f"{scope}-CAR")
        ctx_rebill = await load_audit_context(db, tenant_id, rebill, {"shipment_reference": f"{scope}-SHP", "bill_number": "KRW/25-26/00124", "lane": "DEL-BOM"}, f"{scope}-CAR")
        ctx_dup = await load_audit_context(db, tenant_id, dup, {"shipment_reference": f"{scope}-SHP", "bill_number": "krw-25-26-00123", "lane": "DEL-BOM"}, f"{scope}-CAR")
        ctx_second = await load_audit_context(db, tenant_id, second, {"shipment_reference": f"{scope}-SHP", "bill_number": "KRW/25-26/00125", "lane": "DEL-BOM"}, f"{scope}-CAR")

    assert ctx_first.lines[0].prior_billed_weight == 0 and ctx_first.duplicate_bill_ids == []
    assert ctx_rebill.lines[0].prior_bill_ids == [first] and ctx_rebill.lines[0].prior_billed_weight == 600
    assert ctx_dup.duplicate_bill_ids == [first]
    assert ctx_second.lines[0].prior_billed_weight == 1600  # rejected bills never count
    assert [c["id"] for c in ctx_first.lines[0].contracts] == [f"{scope}-CC"]
    assert len(ctx_first.lines[0].bols) == 2


@pytest.mark.asyncio
async def test_concurrent_reviews_accept_exactly_one(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.freight_service import InvalidBillState, apply_reviewer_decision

    tenant_id, scope = tenant
    bill_id = await _bill(tenant_id, scope, "1", 600, "KRW/1", datetime(2025, 6, 10), "awaiting_review")
    async with AsyncSessionLocal() as db:
        from app.models.db_models import FreightBill
        fb = (await db.execute(select(FreightBill).where(FreightBill.id == bill_id))).scalars().one()
        fb.thread_id = "thread-x"
        await db.commit()

    async def review(decision: str, who: str):
        async with AsyncSessionLocal() as db:
            try:
                await apply_reviewer_decision(db, bill_id, decision, None, tenant_id, reviewer=who)
                return who
            except InvalidBillState:
                return None

    results = await asyncio.gather(review("approve", "alice"), review("reject", "bob"))
    winners = [r for r in results if r]
    assert len(winners) == 1
    async with AsyncSessionLocal() as db:
        from app.models.db_models import FreightBill
        fb = (await db.execute(select(FreightBill).where(FreightBill.id == bill_id))).scalars().one()
        assert fb.reviewed_by == winners[0]


@pytest.mark.asyncio
async def test_persist_result_writes_resumed_events_once(tenant):
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import AuditLog
    from app.services.freight_service import persist_result

    tenant_id, scope = tenant
    bill_id = await _bill(tenant_id, scope, "1", 600, "KRW/1", datetime(2025, 6, 10), "processing")
    paused = {"decision": "flag", "confidence": 0.7, "audit": [{"event": "a"}, {"event": "b"}]}
    resumed = {**paused, "reviewer_decision": "approve",
               "audit": paused["audit"] + [{"event": "human_review_received"}, {"event": "finalized"}]}
    async with AsyncSessionLocal() as db:
        await persist_result(db, bill_id, paused, interrupted=True, tenant_id=tenant_id)
    async with AsyncSessionLocal() as db:
        await persist_result(db, bill_id, resumed, interrupted=False, tenant_id=tenant_id, audit_from=2)
    async with AsyncSessionLocal() as db:
        events = (await db.execute(select(AuditLog.event).where(AuditLog.freight_bill_id == bill_id))).scalars().all()
    assert sorted(events) == ["a", "b", "finalized", "human_review_received"]


@pytest.mark.asyncio
async def test_reaudit_requeues_only_idle_pending_bills(tenant):
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill
    from app.services.freight_service import InvalidBillState, reset_for_reaudit

    tenant_id, scope = tenant
    fresh = await _bill(tenant_id, scope, "1", 600, "KRW/1", datetime.utcnow())
    stale = await _bill(tenant_id, scope, "2", 400, "KRW/2", datetime.utcnow() - timedelta(minutes=10))
    done = await _bill(tenant_id, scope, "3", 400, "KRW/3", datetime.utcnow(), "approved")
    async with AsyncSessionLocal() as db:
        await db.execute(
            FreightBill.__table__.update().where(FreightBill.id == stale)
            .values(updated_at=datetime.utcnow() - timedelta(minutes=10))
        )
        await db.commit()

    async with AsyncSessionLocal() as db:
        with pytest.raises(InvalidBillState):
            await reset_for_reaudit(db, fresh, tenant_id)
    for bill_id in (stale, done):
        async with AsyncSessionLocal() as db:
            fb = await reset_for_reaudit(db, bill_id, tenant_id, actor="alice")
            await db.commit()
            assert fb.status.value == "pending" and fb.decision is None


@pytest.mark.asyncio
async def test_duplicate_matching_keeps_ingest_and_audit_eligibility_separate(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.audit_context import load_audit_context
    from app.services.freight_service import find_duplicate_bill

    tenant_id, scope = tenant
    now = datetime(2025, 6, 10)
    rejected = await _bill(tenant_id, scope, "1", 100, "INV/1", now, "rejected")
    current = await _bill(tenant_id, scope, "2", 100, "inv-1", now + timedelta(minutes=1))
    name = "  KONKAN Roadways Pvt Ltd "
    async with AsyncSessionLocal() as db:
        match = await find_duplicate_bill(db, tenant_id, "inv 1", None, name, exclude_bill_id=current)
        assert match.id == rejected
        assert await find_duplicate_bill(db, tenant_id, "inv 1", "other", name) is None
        context = await load_audit_context(db, tenant_id, current, {"bill_number": "inv-1", "carrier_name": name}, None)
        assert context.duplicate_bill_ids == []


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["id", "printed_name", "unknown_id"])
async def test_context_reads_carrier_once_and_only_matches_names_without_an_id(tenant, monkeypatch, source):
    from unittest.mock import AsyncMock

    from app.agent.agent import load_context
    from app.services import audit_context

    tenant_id, scope = tenant
    carrier_id = f"{scope}-CAR"
    bill = {"carrier_name": "Konkan Roadways Pvt Ltd"}
    if source != "printed_name":
        bill["carrier_id"] = carrier_id if source == "id" else "unknown"
    lookup = AsyncMock(wraps=audit_context.get_carrier)
    monkeypatch.setattr(audit_context, "get_carrier", lookup)
    result = await load_context({"bill": bill, "tenant_id": tenant_id, "bill_id": "context-test"})
    lookup.assert_awaited_once()
    if source == "unknown_id":
        assert result["carrier"] is None
    else:
        assert result["carrier"]["id"] == carrier_id
    assert any(e["event"] == "carrier_name_matched" for e in result["audit"]) == (source == "printed_name")
