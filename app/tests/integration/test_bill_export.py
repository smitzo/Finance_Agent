"""CSV exports stream every matching bill, through the API, on PostgreSQL."""

from __future__ import annotations

import csv
import io
import os
import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, insert, update

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]
NOW = datetime(2026, 12, 1, 10, 0, 0)


@pytest_asyncio.fixture
async def api():
    import httpx

    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.models import db_models as m

    workspace = f"exp-{uuid.uuid4().hex[:8]}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/auth/signup", json={
            "workspace_id": workspace, "company_name": "Export Foods Pvt Ltd", "display_name": "Asha Rao",
            "email": f"asha@{workspace}.example.test", "password": "s3cure-pass",
        })
        assert response.status_code == 201, response.text
        client.headers["Authorization"] = f"Bearer {response.json()['token']}"
        client.workspace = workspace
        yield client

    async with AsyncSessionLocal() as db:
        tenant = client.workspace
        for model in (m.AuditLog, m.FreightBill, m.UserSession, m.AppUser):
            await db.execute(delete(model).where(model.tenant_id == tenant))
        await db.execute(update(m.Company).where(m.Company.tenant_id == tenant).values(ca_partner_firm_id=None))
        for model in (m.Company, m.PartnerFirm):
            await db.execute(delete(model).where(model.tenant_id == tenant))
        await db.commit()
    await engine.dispose()


def _row(tenant: str, n: int, **overrides) -> dict:
    return {
        "tenant_id": tenant, "id": f"FB-{n:05d}", "workflow_type": "freight_audit", "carrier_id": "CAR-1",
        "carrier_name": "Konkan Roadways", "bill_number": f"INV-{n:05d}", "bill_date": "2026-11-01",
        "lane": "DEL-BOM", "total_amount": 1274.4, "approved_amount": 1274.4, "status": "approved",
        "created_at": NOW + timedelta(seconds=n), "updated_at": NOW + timedelta(days=5),
        "processing_completed_at": NOW + timedelta(seconds=n, minutes=1), **overrides,
    }


async def _insert(rows: list[dict]) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill

    async with AsyncSessionLocal() as db:
        await db.execute(insert(FreightBill), rows)
        await db.commit()


def _parse(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


@pytest.mark.asyncio
async def test_export_has_every_matching_bill_beyond_the_old_5000_cap(api):
    tenant = api.workspace
    await _insert([_row(tenant, n) for n in range(5_050)] + [_row(tenant, 9_999, status="disputed", approved_amount=None)])

    response = await api.get("/freight-bills/export.csv", params={"layout": "payment", "status": "approved", "sort": "created_at"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="approved-for-payment-' in response.headers["content-disposition"]
    rows = _parse(response.text)
    assert len(rows) == 5_050
    assert [r["invoice_id"] for r in rows[:2]] == ["FB-00000", "FB-00001"]
    assert rows[0]["approved_amount"] == "1274.4"


@pytest.mark.asyncio
async def test_payment_export_dates_each_approval_by_how_it_was_approved(api):
    tenant = api.workspace
    reviewed, resolved = NOW + timedelta(hours=2), NOW + timedelta(hours=3)
    await _insert([
        _row(tenant, 1),
        _row(tenant, 2, reviewed_by="asha", reviewed_at=reviewed),
        _row(tenant, 3, resolution="credit_note", resolved_at=resolved, reviewed_by="asha", reviewed_at=reviewed),
    ])
    rows = {r["invoice_id"]: r for r in _parse((await api.get(
        "/freight-bills/export.csv", params={"layout": "payment", "status": "approved"},
    )).text)}
    assert (rows["FB-00001"]["approval"], rows["FB-00001"]["approved_at"]) == ("automatic", (NOW + timedelta(seconds=1, minutes=1)).isoformat())
    assert (rows["FB-00002"]["approval"], rows["FB-00002"]["approved_at"]) == ("reviewer", reviewed.isoformat())
    assert (rows["FB-00003"]["approval"], rows["FB-00003"]["approved_at"]) == ("dispute_credit_note", resolved.isoformat())


@pytest.mark.asyncio
async def test_invoice_export_applies_filters_and_neutralizes_formulas(api):
    tenant = api.workspace
    await _insert([
        _row(tenant, 1, carrier_name="=HYPERLINK(\"x\")", status="disputed", approved_amount=None,
             evidence={"findings": [{"code": "RATE_MISMATCH", "severity": "warn", "message": "m"},
                                    {"code": "WEIGHT_MISMATCH", "severity": "error", "message": "m"}]}),
        _row(tenant, 2, carrier_id="CAR-2"),
    ])
    response = await api.get("/freight-bills/export.csv", params={"carrier_id": "CAR-1"})
    rows = _parse(response.text)
    assert [r["id"] for r in rows] == ["FB-00001"]
    assert rows[0]["carrier_name"] == "'=HYPERLINK(\"x\")"
    assert rows[0]["top_issue"] == "WEIGHT_MISMATCH" and rows[0]["approved_amount"] == ""

    assert (await api.get("/freight-bills/export.csv", params={"sort": "nope"})).status_code == 422
    assert (await api.get("/freight-bills/export.csv", params={"layout": "other"})).status_code == 422


@pytest.mark.asyncio
async def test_export_needs_a_session_and_stays_in_its_workspace(api):
    other = f"exp-other-{uuid.uuid4().hex[:6]}"
    await _insert([_row(api.workspace, 1), _row(other, 2)])
    try:
        rows = _parse((await api.get("/freight-bills/export.csv")).text)
        assert [r["id"] for r in rows] == ["FB-00001"]
        anonymous = await api.get("/freight-bills/export.csv", headers={"Authorization": ""})
        assert anonymous.status_code == 401
    finally:
        from app.db.session import AsyncSessionLocal
        from app.models.db_models import FreightBill

        async with AsyncSessionLocal() as db:
            await db.execute(delete(FreightBill).where(FreightBill.tenant_id == other))
            await db.commit()
