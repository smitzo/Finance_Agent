"""Bills with one line per lorry receipt, on a migrated PostgreSQL database.

Run with DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not configured"),
]


def bill_values(**fields) -> dict:
    return {
        "id": f"FB-{uuid.uuid4().hex[:8]}", "carrier_id": "CAR-A", "carrier_name": "Konkan Roadways",
        "bill_number": uuid.uuid4().hex, "bill_date": "2026-10-10", "shipment_reference": "SHP-1", "lane": "DEL-BOM",
        "billed_weight_kg": 500, "rate_per_kg": 12, "billing_unit": "kg", "base_charge": 6000, "fuel_surcharge": 480,
        "gst_amount": 0, "total_amount": 6480, **fields,
    }


@pytest_asyncio.fixture
async def tenant():
    from app.db.session import AsyncSessionLocal, engine
    from app.models.db_models import AuditLog, FreightBill

    tenant_id = f"it-{uuid.uuid4().hex[:10]}"
    yield tenant_id
    async with AsyncSessionLocal() as db:
        for model in (AuditLog, FreightBill):
            await db.execute(delete(model).where(model.tenant_id == tenant_id))
        await db.commit()
    await engine.dispose()


@pytest.mark.asyncio
async def test_every_bill_has_a_line_that_goes_with_it(tenant):
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill, FreightBillLine
    from app.services.bill_lines import line_values, load_lines
    from app.services.freight_service import create_bill

    async with AsyncSessionLocal() as db:
        bill = await create_bill(db, bill_values(extra_charges=[{"type": "pickup", "amount": 150}]), tenant)
        await db.commit()
        [line] = await load_lines(db, tenant, bill.id)
        assert (line.line_number, bill.line_count) == (1, 1)
        for field in FreightBill.LINE_FIELDS_ON_BILL:
            assert line_values(line)[field] == getattr(bill, field)

        await db.delete(bill)
        await db.commit()
        left = select(func.count()).select_from(FreightBillLine).where(FreightBillLine.tenant_id == tenant)
        assert (await db.execute(left)).scalar_one() == 0


@pytest.mark.asyncio
async def test_existing_bills_get_one_line_each_and_only_once(tenant):
    """Runs the migration's own statement on bills stored without lines, as before the upgrade."""
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace

    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill, FreightBillLine
    from app.services.bill_lines import line_values, load_lines
    from app.services.freight_service import create_bill

    path = Path(__file__).parents[3] / "migrations/versions/0016_existing_bills_to_lines.py"
    spec = importlib.util.spec_from_file_location("existing_bills_to_lines", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def upgrade(session) -> None:
        migration.op = SimpleNamespace(get_bind=session.connection)
        migration.upgrade()

    async with AsyncSessionLocal() as db:
        old = [await create_bill(db, bill_values(**fields), tenant) for fields in (
            {"extra_charges": [{"type": "pickup", "amount": 150}]},
            {"shipment_reference": None, "rate_per_kg": None, "billing_unit": "FTL"},
        )]
        await db.execute(delete(FreightBillLine).where(FreightBillLine.tenant_id == tenant))
        await db.commit()
        db.expunge_all()
        for _ in range(2):
            await db.run_sync(upgrade)
        await db.commit()
        for bill in old:
            [line] = await load_lines(db, tenant, bill.id)
            for field in FreightBill.LINE_FIELDS_ON_BILL:
                assert line_values(line)[field] == getattr(bill, field)
