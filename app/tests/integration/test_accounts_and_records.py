"""Accounts, permissions, record CRUD and bill lifecycle through the HTTP API.

Needs DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, update

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]

RATE_ROW = {"lane": "DEL-BOM", "rate_per_kg": 12.0, "min_charge": 5000, "fuel_surcharge_percent": 8, "gst_percent": 12}


@pytest_asyncio.fixture
async def api(monkeypatch):
    import httpx

    from app.api import routes
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.models import db_models as m

    queued: list[str] = []
    monkeypatch.setattr(routes, "enqueue_bill", lambda bill_id, tenant_id, corr: queued.append(bill_id) or "task")
    monkeypatch.setattr(routes, "enqueue_review_resume", lambda *args: "task")

    workspace = f"it-{uuid.uuid4().hex[:8]}"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        client.workspace = workspace
        client.queued = queued
        yield client

    async with AsyncSessionLocal() as db:
        for model in (m.AuditLog, m.FreightBill, m.BillOfLading, m.Shipment, m.CarrierContract, m.Carrier,
                      m.UserSession, m.AppUser):
            await db.execute(delete(model).where(model.tenant_id == workspace))
        await db.execute(update(m.Company).where(m.Company.tenant_id == workspace).values(ca_partner_firm_id=None))
        for model in (m.Company, m.PartnerFirm):
            await db.execute(delete(model).where(model.tenant_id == workspace))
        await db.commit()
    await engine.dispose()


def _email(api, name: str) -> str:
    return f"{name}@{api.workspace}.example.test"


async def _signup(api) -> dict:
    response = await api.post("/auth/signup", json={
        "workspace_id": api.workspace, "company_name": "Integration Foods Pvt Ltd",
        "display_name": "Asha Rao", "email": _email(api, "Asha"), "password": "s3cure-pass",
    })
    assert response.status_code == 201, response.text
    return response.json()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_signup_session_and_tenant_binding(api):
    body = await _signup(api)
    headers = _auth(body["token"])
    assert body["user"]["role"] == "admin"

    session = (await api.get("/session", headers=headers)).json()
    assert session["tenant_id"] == api.workspace and session["display_name"] == "Asha Rao"
    assert (await api.get("/company", headers=headers)).json()["legal_name"] == "Integration Foods Pvt Ltd"

    other = await api.get("/freight-bills", headers={**headers, "X-Tenant-ID": "acme"})
    assert other.status_code == 403

    again = await api.post("/auth/signup", json={
        "workspace_id": api.workspace, "company_name": "Someone Else", "display_name": "Eve",
        "email": _email(api, "eve"), "password": "another-pass",
    })
    assert again.status_code == 409
    reserved = await api.post("/auth/signup", json={
        "workspace_id": "demo", "company_name": "Someone Else", "display_name": "Eve",
        "email": _email(api, "eve"), "password": "another-pass",
    })
    assert reserved.status_code == 409
    same_email = await api.post("/auth/signup", json={
        "company_name": "Someone Else", "display_name": "Asha", "email": _email(api, "ASHA"), "password": "another-pass",
    })
    assert same_email.status_code == 409 and "already exists" in same_email.json()["detail"]

    # Email and password alone sign in; the workspace comes from the account.
    bad = await api.post("/auth/login", json={"email": _email(api, "asha"), "password": "wrong-pass"})
    assert bad.status_code == 401
    unknown = await api.post("/auth/login", json={"email": _email(api, "nobody"), "password": "wrong-pass"})
    assert unknown.status_code == 401 and unknown.json()["detail"] == bad.json()["detail"]
    good = await api.post("/auth/login", json={"email": _email(api, "ASHA"), "password": "s3cure-pass"})
    assert good.status_code == 200 and good.json()["user"]["tenant_id"] == api.workspace
    assert session["company_name"] == "Integration Foods Pvt Ltd"

    assert (await api.post("/auth/logout", headers=headers)).status_code == 204
    assert (await api.get("/session", headers=headers)).status_code == 401


@pytest.mark.asyncio
async def test_team_roles_and_last_admin_guard(api):
    admin = _auth((await _signup(api))["token"])
    created = await api.post("/users", headers=admin, json={
        "display_name": "Vikram", "email": _email(api, "vik"), "role": "viewer", "password": "viewer-pass",
    })
    assert created.status_code == 201, created.text
    viewer_id = created.json()["id"]
    assert (await api.post("/users", headers=admin, json={
        "display_name": "Dup", "email": _email(api, "VIK"), "role": "viewer", "password": "viewer-pass",
    })).status_code == 409

    login = await api.post("/auth/login", json={"email": _email(api, "vik"), "password": "viewer-pass"})
    viewer = _auth(login.json()["token"])
    assert (await api.get("/carriers", headers=viewer)).status_code == 200
    assert (await api.post("/carriers", headers=viewer, json={"name": "Nope Roadways", "carrier_code": "NOP"})).status_code == 403
    assert (await api.get("/users", headers=viewer)).status_code == 200
    assert (await api.post("/users", headers=viewer, json={
        "display_name": "X", "email": _email(api, "x"), "role": "admin", "password": "password1",
    })).status_code == 403

    # A user enters invoices and shipments but cannot decide reviews or change contracts.
    promoted = await api.patch(f"/users/{viewer_id}", headers=admin, json={"role": "user"})
    assert promoted.json()["role"] == "user"
    assert (await api.get("/session", headers=viewer)).json()["role"] == "user"  # applies to live sessions
    assert (await api.post("/carriers", headers=viewer, json={"name": "Nope Roadways", "carrier_code": "NOP"})).status_code == 403
    assert (await api.post("/review/FB-NONE", headers=viewer, json={"reviewer_decision": "approve"})).status_code == 403
    assert (await api.post("/freight-bills", headers=viewer, json=[{
        "id": f"{api.workspace}-FB-U", "carrier_name": "Konkan Roadways", "bill_number": "KRW/U1",
        "bill_date": "2025-06-03", "lane": "DEL-BOM", "billed_weight_kg": 10, "rate_per_kg": 12,
        "base_charge": 120, "fuel_surcharge": 0, "gst_amount": 0, "total_amount": 120,
    }])).json()["accepted"] == 1

    managed = await api.patch(f"/users/{viewer_id}", headers=admin, json={"role": "manager"})
    assert managed.json()["role"] == "manager"
    assert (await api.post("/carriers", headers=viewer, json={"name": "Yes Roadways", "carrier_code": "YES"})).status_code == 201
    assert (await api.get("/users", headers=viewer)).status_code == 200
    assert (await api.patch(f"/users/{viewer_id}", headers=viewer, json={"role": "admin"})).status_code == 403

    me = (await api.get("/users", headers=admin)).json()
    my_id = next(u["id"] for u in me if u["email"] == _email(api, "Asha"))
    assert (await api.patch(f"/users/{my_id}", headers=admin, json={"role": "viewer"})).status_code == 409
    assert (await api.delete(f"/users/{my_id}", headers=admin)).status_code == 409

    assert (await api.patch(f"/users/{viewer_id}", headers=admin, json={"status": "inactive"})).status_code == 200
    assert (await api.get("/session", headers=viewer)).status_code == 401
    assert (await api.delete(f"/users/{viewer_id}", headers=admin)).status_code == 204


@pytest.mark.asyncio
async def test_master_data_crud_and_dependency_guards(api):
    admin = _auth((await _signup(api))["token"])

    carrier = await api.post("/carriers", headers=admin, json={"name": "Konkan Roadways", "carrier_code": "krw"})
    assert carrier.status_code == 201, carrier.text
    carrier_id = carrier.json()["id"]
    assert carrier.json()["carrier_code"] == "KRW"
    assert (await api.post("/carriers", headers=admin, json={"name": "Copy", "carrier_code": "KRW"})).status_code == 409

    bad_row = await api.post("/contracts", headers=admin, json={
        "carrier_id": carrier_id, "effective_date": "2025-04-01", "expiry_date": "2026-03-31",
        "rate_card": [{"lane": "DEL-BOM", "unit": "FTL", "fuel_surcharge_percent": 5}],
    })
    assert bad_row.status_code == 422
    contract = await api.post("/contracts", headers=admin, json={
        "carrier_id": carrier_id, "effective_date": "01/04/2025", "expiry_date": "2026-03-31", "rate_card": [RATE_ROW],
    })
    assert contract.status_code == 201, contract.text
    contract_id = contract.json()["id"]
    assert contract.json()["effective_date"] == "2025-04-01"
    found = (await api.get("/contracts", headers=admin, params={"q": "del-bom"})).json()
    assert found["total"] == 1

    shipment = await api.post("/shipments", headers=admin, json={
        "carrier_id": carrier_id, "contract_id": contract_id, "lane": "del-bom", "shipment_date": "2025-06-01",
        "total_weight_kg": 1000, "bols": [{"delivery_date": "2025-06-04", "actual_weight_kg": 600}],
    })
    assert shipment.status_code == 201, shipment.text
    shipment_id = shipment.json()["id"]
    assert shipment.json()["bol_count"] == 1 and shipment.json()["delivered_weight_kg"] == 600

    bol = await api.post(f"/shipments/{shipment_id}/bols", headers=admin,
                         json={"delivery_date": "2025-06-07", "actual_weight_kg": 350})
    bol_id = bol.json()["id"]
    assert (await api.patch(f"/bols/{bol_id}", headers=admin, json={"actual_weight_kg": 400})).json()["actual_weight_kg"] == 400
    detail = (await api.get(f"/shipments/{shipment_id}", headers=admin)).json()
    assert detail["delivered_weight_kg"] == 1000 and len(detail["bols"]) == 2

    carriers = (await api.get("/carriers", headers=admin)).json()
    assert carriers["items"][0]["contract_count"] == 1 and carriers["items"][0]["shipment_count"] == 1

    conflict = await api.delete(f"/carriers/{carrier_id}", headers=admin)
    assert conflict.status_code == 409 and "contracts" in conflict.json()["detail"]
    assert (await api.delete(f"/contracts/{contract_id}", headers=admin)).status_code == 409

    assert (await api.delete(f"/bols/{bol_id}", headers=admin)).status_code == 204
    assert (await api.delete(f"/shipments/{shipment_id}", headers=admin)).status_code == 204
    assert (await api.delete(f"/contracts/{contract_id}", headers=admin)).status_code == 204
    assert (await api.delete(f"/carriers/{carrier_id}", headers=admin)).status_code == 204

    partner = await api.post("/partner-firms", headers=admin, json={
        "name": "Mehta & Co", "contact_name": "R Mehta", "contact_email": "r@example.test",
    })
    partner_id = partner.json()["id"]
    company = await api.put("/company", headers=admin, json={
        "legal_name": "Integration Foods Pvt Ltd", "display_name": "Integration Foods",
        "billing_email": "ap@example.test", "ca_partner_firm_id": partner_id,
    })
    assert company.json()["ca_partner_firm"]["name"] == "Mehta & Co"
    assert (await api.delete(f"/partner-firms/{partner_id}", headers=admin)).status_code == 409
    renamed = await api.patch(f"/partner-firms/{partner_id}", headers=admin, json={"contact_phone": "+91 98200 00000"})
    assert renamed.json()["contact_phone"] == "+91 98200 00000"


@pytest.mark.asyncio
async def test_bill_list_correction_dispute_resolution_and_metrics(api):
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill, FreightBillStatus

    admin = _auth((await _signup(api))["token"])
    bills = [
        {"id": f"{api.workspace}-FB-{i}", "carrier_name": "Konkan Roadways", "bill_number": f"KRW/{i}",
         "bill_date": f"0{i}/06/2025", "lane": "DEL-BOM", "billed_weight_kg": 500, "rate_per_kg": 12,
         "base_charge": 6000, "fuel_surcharge": 480, "gst_amount": 777.6, "total_amount": 50000 + i}
        for i in range(1, 4)
    ]
    ingest = await api.post("/freight-bills", headers=admin, json=bills)
    assert ingest.json()["accepted"] == 3
    first, second, third = (b["id"] for b in bills)

    page = (await api.get("/freight-bills", headers=admin, params={"limit": 2, "sort": "total_amount"})).json()
    assert page["total"] == 3 and [b["id"] for b in page["items"]] == [first, second]
    dated = (await api.get("/freight-bills", headers=admin, params={"date_from": "2025-06-02"})).json()
    assert dated["total"] == 2
    assert (await api.get("/freight-bills", headers=admin, params={"status": "nonsense"})).status_code == 422
    assert (await api.get("/freight-bills", headers=admin, params={"sort": "evil"})).status_code == 422

    assert (await api.patch(f"/freight-bills/{first}", headers=admin, json={"fuel_surcharge": 400})).status_code == 409

    async with AsyncSessionLocal() as db:
        for bill_id, status in ((first, "disputed"), (second, "disputed"), (third, "approved")):
            fb = await db.get(FreightBill, (api.workspace, bill_id))
            fb.status = FreightBillStatus(status)
            fb.decision = "dispute" if status == "disputed" else "auto_approve"
            fb.approved_amount = fb.total_amount if status == "approved" else None
            fb.evidence = {"findings": [{"code": "FSC_MISMATCH", "severity": "error", "message": "FSC high"}]}
        await db.commit()

    edited = await api.patch(f"/freight-bills/{first}", headers=admin, json={"fuel_surcharge": 400, "note": "per FSC table"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "pending" and edited.json()["fuel_surcharge"] == 400
    assert first in api.queued
    audit = (await api.get(f"/freight-bills/{first}/audit", headers=admin)).json()
    edit_event = next(e for e in audit if e["event"] == "bill_edited")
    assert edit_event["actor"] == _email(api, "asha")
    assert edit_event["detail"]["changes"]["fuel_surcharge"] == {"from": 480.0, "to": 400.0}

    too_high = await api.post(f"/freight-bills/{second}/resolve-dispute", headers=admin,
                              json={"outcome": "credit_note", "approved_amount": 60000})
    assert too_high.status_code == 422
    resolved = await api.post(f"/freight-bills/{second}/resolve-dispute", headers=admin,
                              json={"outcome": "credit_note", "approved_amount": 46500, "notes": "CN-881"})
    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert body["status"] == "approved" and body["approved_amount"] == 46500 and body["resolved_by"] == _email(api, "asha")
    assert (await api.post(f"/freight-bills/{second}/resolve-dispute", headers=admin,
                           json={"outcome": "upheld"})).status_code == 409

    summary = (await api.get("/freight-bills", headers=admin, params={"status": "approved"})).json()["items"]
    assert {b["resolution"] for b in summary} == {"credit_note", None}

    metrics = (await api.get("/metrics", headers=admin)).json()
    assert metrics["total_bills"] == 3
    assert metrics["recovered_value"] == 50002 - 46500
    assert metrics["approved_value"] == 46500 + 50003
    assert metrics["top_exceptions"][0]["code"] == "FSC_MISMATCH"
    assert metrics["carriers"][0]["bills"] == 3
    assert metrics["daily"] and metrics["daily"][-1]["bills"] == 3

    assert (await api.delete(f"/freight-bills/{third}", headers=admin)).status_code == 204
    assert (await api.get(f"/freight-bills/{third}", headers=admin)).status_code == 404


@pytest.mark.asyncio
async def test_workspaces_reuse_record_ids_independently(api):
    from app.db.session import AsyncSessionLocal
    from app.models import db_models as m
    from app.services.audit_context import load_audit_context

    first = _auth((await _signup(api))["token"])
    other_workspace = f"{api.workspace}-b"
    second_body = (await api.post("/auth/signup", json={
        "workspace_id": other_workspace, "company_name": "Second Foods Pvt Ltd",
        "display_name": "Ravi Iyer", "email": _email(api, "ravi"), "password": "s3cure-pass",
    })).json()
    second = _auth(second_body["token"])

    try:
        for headers, weight in ((first, 500), (second, 900)):
            assert (await api.post("/carriers", headers=headers, json={
                "id": "CAR-SHARED", "name": "Konkan Roadways", "carrier_code": "KRW",
            })).status_code == 201
            assert (await api.post("/contracts", headers=headers, json={
                "id": "CC-SHARED", "carrier_id": "CAR-SHARED", "effective_date": "2025-01-01",
                "expiry_date": "2025-12-31", "rate_card": [RATE_ROW],
            })).status_code == 201
            assert (await api.post("/shipments", headers=headers, json={
                "id": "SHP-SHARED", "carrier_id": "CAR-SHARED", "contract_id": "CC-SHARED", "lane": "DEL-BOM",
                "shipment_date": "2025-06-01", "total_weight_kg": weight,
                "bols": [{"id": "BOL-SHARED", "delivery_date": "2025-06-02", "actual_weight_kg": weight}],
            })).status_code == 201
            ingest = await api.post("/freight-bills", headers=headers, json=[{
                "id": "FB-SHARED", "carrier_id": "CAR-SHARED", "carrier_name": "Konkan Roadways",
                "bill_number": "KRW/1", "bill_date": "2025-06-03", "shipment_reference": "SHP-SHARED",
                "lane": "DEL-BOM", "billed_weight_kg": weight, "rate_per_kg": 12, "base_charge": weight * 12,
                "fuel_surcharge": 0, "gst_amount": 0, "total_amount": weight * 12,
            }])
            assert ingest.json()["accepted"] == 1, ingest.text

        # Within one workspace an ID is still unique.
        assert (await api.post("/carriers", headers=first, json={
            "id": "CAR-SHARED", "name": "Copy", "carrier_code": "CPY",
        })).status_code == 409
        again = await api.post("/freight-bills", headers=first, json={
            "id": "FB-SHARED", "carrier_name": "Konkan Roadways", "bill_number": "KRW/2", "bill_date": "2025-06-04",
            "lane": "DEL-BOM", "billed_weight_kg": 10, "rate_per_kg": 12, "base_charge": 120,
            "fuel_surcharge": 0, "gst_amount": 0, "total_amount": 120,
        })
        assert again.status_code == 409 and "already in use" in again.json()["detail"]

        # Each workspace sees and audits only its own record.
        shipments = {
            name: (await api.get("/shipments/SHP-SHARED", headers=headers)).json()
            for name, headers in (("first", first), ("second", second))
        }
        assert shipments["first"]["delivered_weight_kg"] == 500
        assert shipments["second"]["delivered_weight_kg"] == 900
        async with AsyncSessionLocal() as db:
            bill = {"lane": "DEL-BOM", "shipment_reference": "SHP-SHARED"}
            ctx_first = await load_audit_context(db, api.workspace, "FB-SHARED", bill, "CAR-SHARED")
            ctx_second = await load_audit_context(db, other_workspace, "FB-SHARED", bill, "CAR-SHARED")
        assert [b["actual_weight_kg"] for b in ctx_first.bols] == [500]
        assert [b["actual_weight_kg"] for b in ctx_second.bols] == [900]
        assert ctx_first.contracts and ctx_second.contracts

        # Deleting in one workspace leaves the other's records alone.
        assert (await api.delete("/freight-bills/FB-SHARED", headers=first)).status_code == 204
        assert (await api.get("/freight-bills/FB-SHARED", headers=second)).status_code == 200
        audit = (await api.get("/freight-bills/FB-SHARED/audit", headers=second)).json()
        assert [e["event"] for e in audit][:1] == ["bill_ingested"]
    finally:
        async with AsyncSessionLocal() as db:
            for model in (m.AuditLog, m.FreightBill, m.BillOfLading, m.Shipment, m.CarrierContract, m.Carrier,
                          m.UserSession, m.AppUser, m.Company):
                await db.execute(delete(model).where(model.tenant_id == other_workspace))
            await db.commit()
