"""Duplicate invoices whose carrier is printed differently, on PostgreSQL.

Run with DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import importlib.util
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]
NOW = datetime.utcnow()


@pytest_asyncio.fixture
async def tenant():
    from app.db.session import AsyncSessionLocal, engine
    from app.models.db_models import AuditLog, Carrier, FreightBill

    tenant_id = f"dup-{uuid.uuid4().hex[:10]}"
    scope = tenant_id.upper()
    async with AsyncSessionLocal() as db:
        db.add(Carrier(id=f"{scope}-CAR", tenant_id=tenant_id, name="Konkan Roadways Pvt Ltd", carrier_code="KRW"))
        await db.commit()
    yield tenant_id, scope
    async with AsyncSessionLocal() as db:
        for model in (AuditLog, FreightBill, Carrier):
            await db.execute(delete(model).where(model.tenant_id == tenant_id))
        await db.commit()
    await engine.dispose()


async def _bill(tenant_id: str, bill_id: str, number: str, *, carrier_id: str | None = None,
                carrier_name: str = "M/s Konkan Roadways", status: str = "approved", days_ago: int = 0,
                matched_to: str | None = None) -> str:
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import AuditLog, FreightBill, FreightBillStatus

    async with AsyncSessionLocal() as db:
        db.add(FreightBill(
            id=bill_id, tenant_id=tenant_id, carrier_id=carrier_id, carrier_name=carrier_name,
            bill_number=number, bill_date="2025-06-10", lane="DEL-BOM", billed_weight_kg=100,
            rate_per_kg=12.0, billing_unit="kg", base_charge=1200, fuel_surcharge=0, gst_amount=0,
            total_amount=1200, status=FreightBillStatus(status), created_at=NOW - timedelta(days=days_ago),
        ))
        await db.flush()
        if matched_to:
            db.add(AuditLog(tenant_id=tenant_id, freight_bill_id=bill_id, event="carrier_name_matched",
                            detail={"event": "carrier_name_matched", "matched_to": matched_to, "method": "exact_name"}))
        await db.commit()
    return bill_id


async def _row(tenant_id: str, bill_id: str):
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill

    async with AsyncSessionLocal() as db:
        return (await db.execute(select(FreightBill).where(
            FreightBill.tenant_id == tenant_id, FreightBill.id == bill_id,
        ))).scalar_one()


def _final_state(tenant_id: str, carrier_id: str) -> dict:
    return {
        "tenant_id": tenant_id, "carrier_id": carrier_id, "findings": [], "decision": "auto_approve",
        "confidence": 0.99, "explanation": "ok",
        "audit": [{"event": "carrier_name_matched", "matched_to": carrier_id, "method": "exact_name"}],
    }


@pytest.mark.asyncio
async def test_intake_catches_the_same_invoice_printed_with_another_carrier_name(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.freight_service import find_duplicate_bill

    tenant_id, scope = tenant
    first = await _bill(tenant_id, f"{scope}-FB-1", "INV-77", days_ago=3)
    async with AsyncSessionLocal() as db:
        by_name = await find_duplicate_bill(db, tenant_id, "inv 77", None, "Konkan Roadways Pvt Ltd")
        by_id = await find_duplicate_bill(db, tenant_id, "INV-77", f"{scope}-CAR", None)
        other = await find_duplicate_bill(db, tenant_id, "INV-77", None, "Konkan Logistics")
    assert by_name == first
    assert by_id == first
    assert other is None


@pytest.mark.asyncio
async def test_audit_flags_a_duplicate_when_only_the_new_bill_has_a_carrier_id(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.audit_context import load_audit_context

    tenant_id, scope = tenant
    first = await _bill(tenant_id, f"{scope}-FB-1", "INV-77", days_ago=3)
    second = await _bill(tenant_id, f"{scope}-FB-2", "INV-77", carrier_name="Konkan Roadways Pvt Ltd", status="processing")
    bill = {"bill_number": "INV-77", "carrier_name": "Konkan Roadways Pvt Ltd", "lane": "DEL-BOM"}
    async with AsyncSessionLocal() as db:
        ctx = await load_audit_context(db, tenant_id, second, bill, f"{scope}-CAR")
    assert ctx.duplicate_bill_ids == [first]


@pytest.mark.asyncio
async def test_matched_carrier_is_stored_and_a_reaudit_matches_again(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.freight_service import persist_result, reset_for_reaudit

    tenant_id, scope = tenant
    matched = await _bill(tenant_id, f"{scope}-FB-1", "INV-1", status="processing")
    submitted = await _bill(tenant_id, f"{scope}-FB-2", "INV-2", carrier_id=f"{scope}-CAR", status="processing")
    async with AsyncSessionLocal() as db:
        await persist_result(db, matched, _final_state(tenant_id, f"{scope}-CAR"), interrupted=False, tenant_id=tenant_id)
        await persist_result(db, submitted, _final_state(tenant_id, f"{scope}-CAR"), interrupted=False, tenant_id=tenant_id)

    row = await _row(tenant_id, matched)
    assert row.carrier_id == f"{scope}-CAR"
    assert row.evidence["carrier_match"] == {
        "carrier_id": f"{scope}-CAR", "printed_name": "M/s Konkan Roadways", "method": "exact_name",
    }
    assert "carrier_match" not in (await _row(tenant_id, submitted)).evidence

    async with AsyncSessionLocal() as db:
        await reset_for_reaudit(db, matched, tenant_id)
        await reset_for_reaudit(db, submitted, tenant_id)
        await db.commit()
    reset = await _row(tenant_id, matched)
    assert reset.carrier_id is None and "carrier_match" not in (reset.evidence or {})
    assert (await _row(tenant_id, submitted)).carrier_id == f"{scope}-CAR"


@pytest.mark.asyncio
async def test_matched_carrier_is_not_stored_over_a_bill_holding_the_number(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.freight_service import persist_result

    tenant_id, scope = tenant
    await _bill(tenant_id, f"{scope}-FB-1", "INV-9", carrier_id=f"{scope}-CAR", days_ago=2)
    copy = await _bill(tenant_id, f"{scope}-FB-2", "INV-9", status="processing")
    state = {**_final_state(tenant_id, f"{scope}-CAR"), "decision": "dispute"}
    async with AsyncSessionLocal() as db:
        await persist_result(db, copy, state, interrupted=False, tenant_id=tenant_id)
    row = await _row(tenant_id, copy)
    assert row.carrier_id is None
    assert row.status.value == "disputed"


@pytest.mark.asyncio
async def test_backfill_stores_recorded_matches_once_per_number(tenant):
    from app.db.session import AsyncSessionLocal

    path = Path(__file__).resolve().parents[3] / "migrations" / "versions" / "0012_store_matched_carriers.py"
    spec = importlib.util.spec_from_file_location("migration_0012", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    tenant_id, scope = tenant
    car = f"{scope}-CAR"
    earliest = await _bill(tenant_id, f"{scope}-FB-1", "INV-5", days_ago=5, matched_to=car)
    later_copy = await _bill(tenant_id, f"{scope}-FB-2", "INV-5", days_ago=1, matched_to=car)
    in_flight = await _bill(tenant_id, f"{scope}-FB-3", "INV-6", status="pending", matched_to=car)
    gone = await _bill(tenant_id, f"{scope}-FB-4", "INV-7", matched_to=f"{scope}-DELETED")
    async with AsyncSessionLocal() as db:
        await db.execute(text(migration.BACKFILL))
        await db.commit()

    stored = await _row(tenant_id, earliest)
    assert stored.carrier_id == car
    assert stored.evidence["carrier_match"]["backfilled"] is True
    for bill_id in (later_copy, in_flight, gone):
        assert (await _row(tenant_id, bill_id)).carrier_id is None


@pytest.mark.asyncio
async def test_duplicate_lookup_can_use_the_normalized_number_index(tenant):
    from sqlalchemy.dialects import postgresql

    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill
    from app.services.duplicates import normalized_column

    tenant_id, _scope = tenant
    statement = select(FreightBill.id).where(
        FreightBill.tenant_id == tenant_id, normalized_column(FreightBill.bill_number) == "INV77",
    ).compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    async with AsyncSessionLocal() as db:
        # On a nearly empty table every index costs the same; a real workspace has thousands. Rolled back.
        await db.execute(text(
            "INSERT INTO freight_bills (tenant_id, id, workflow_type, carrier_name, bill_number, status) "
            "SELECT :tenant, 'PLAN-' || n, 'freight_audit', 'C', 'INV/' || n, 'approved' FROM generate_series(1, 3000) n"
        ), {"tenant": tenant_id})
        await db.execute(text("ANALYZE freight_bills"))
        plan = "\n".join((await db.execute(text(f"EXPLAIN {statement}"))).scalars())
        await db.rollback()
    assert "ix_freight_bills_tenant_bill_number_norm" in plan


@pytest.mark.asyncio
async def test_earlier_receipts_are_found_through_their_index(tenant):
    from app.db.session import AsyncSessionLocal
    from app.services.audit_context import _earlier_claims

    tenant_id, scope = tenant
    async with AsyncSessionLocal() as db:
        await db.execute(text(
            "INSERT INTO freight_bills (tenant_id, id, workflow_type, carrier_id, carrier_name, bill_number, status) "
            "SELECT :tenant, 'PLAN-' || n, 'freight_audit', :carrier, 'C', 'INV/' || n, 'approved' FROM generate_series(1, 3000) n"
        ), {"tenant": tenant_id, "carrier": f"{scope}-CAR"})
        await db.execute(text(
            "INSERT INTO freight_bill_lines (tenant_id, freight_bill_id, line_number, lr_number, shipment_reference, billed_weight_kg) "
            "SELECT :tenant, 'PLAN-' || n, 1, 'LR-' || n, 'SHP-' || n, 10 FROM generate_series(1, 3000) n"
        ), {"tenant": tenant_id})
        await db.execute(text("ANALYZE freight_bills, freight_bill_lines"))
        scans = text("SELECT pg_stat_get_xact_numscans('ix_freight_bill_lines_receipt'::regclass)")
        before = (await db.execute(scans)).scalar()
        claims = await _earlier_claims(db, tenant_id, "NEW", None, f"{scope}-CAR", {"SHP-7"}, {"LR8"})
        used = (await db.execute(scans)).scalar() - before
        other = await _earlier_claims(db, tenant_id, "NEW", None, "ANOTHER", {"SHP-7"}, {"LR8"})
        await db.rollback()
    assert [claim.bill_id for claim in claims] == ["PLAN-7", "PLAN-8"] and used
    assert [claim.bill_id for claim in other] == ["PLAN-7"]  # a receipt number belongs to its carrier
