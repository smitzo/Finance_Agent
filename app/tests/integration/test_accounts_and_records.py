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

    # Weight slabs, agreed extras, volume and services are stored, replaced and cleared.
    slabs = [{**RATE_ROW, "max_weight_kg": 99.99}, {**RATE_ROW, "rate_per_kg": 9, "min_weight_kg": 100}]
    terms = {"rate_card": slabs, "volumetric_divisor": 5000, "extra_charges": [{"type": "pickup", "amount": 150}]}
    updated = await api.patch(f"/contracts/{contract_id}", headers=admin, json=terms)
    assert updated.status_code == 200, updated.text
    assert len(updated.json()["rate_card"]) == 2 and updated.json()["volumetric_divisor"] == 5000
    assert updated.json()["extra_charges"] == [{"type": "pickup", "amount": 150, "always": False}]
    for bad in ({"rate_card": [RATE_ROW, RATE_ROW]}, {"extra_charges": [{"type": "bribe", "amount": 1}]},
                {"extra_charges": terms["extra_charges"] * 2}):
        assert (await api.patch(f"/contracts/{contract_id}", headers=admin, json=bad)).status_code == 422
    cleared = await api.patch(f"/contracts/{contract_id}", headers=admin,
                              json={"volumetric_divisor": None, "extra_charges": []})
    assert cleared.json()["volumetric_divisor"] is None and cleared.json()["extra_charges"] == []
    packed = await api.patch(f"/shipments/{shipment_id}", headers=admin,
                             json={"volume_m3": 0.5, "extra_services": ["pickup"]})
    assert packed.json()["volume_m3"] == 0.5 and packed.json()["extra_services"] == ["pickup"]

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
    assert [line["fuel_surcharge"] for line in edited.json()["lines"]] == [400]
    assert edited.json()["status"] == "pending" and edited.json()["fuel_surcharge"] == 400
    assert first in api.queued
    audit = (await api.get(f"/freight-bills/{first}/audit", headers=admin)).json()
    edit_event = next(e for e in audit if e["event"] == "bill_edited")
    assert edit_event["actor"] == _email(api, "asha")
    assert edit_event["detail"]["changes"]["fuel_surcharge"] == {"from": 480.0, "to": 400.0}

    open_dispute = (await api.get("/metrics", headers=admin)).json()
    assert open_dispute["disputed_value"] == 50002 and open_dispute["held_value"] == 50002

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
        assert [b["actual_weight_kg"] for b in ctx_first.lines[0].bols] == [500]
        assert [b["actual_weight_kg"] for b in ctx_second.lines[0].bols] == [900]
        assert ctx_first.lines[0].contracts and ctx_second.lines[0].contracts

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


DEMO_BASIC = {"Authorization": "Basic ZGVtbzpkZW1v", "X-Tenant-ID": "demo"}  # demo:demo


@pytest.mark.asyncio
async def test_shared_demo_cannot_change_workspace_wide_settings(api):
    from app.db.session import AsyncSessionLocal
    from app.models import db_models as m
    from sqlalchemy import func, select

    email = _email(api, "intruder")
    refused = [
        await api.post("/users", headers=DEMO_BASIC, json={
            "display_name": "Intruder", "email": email, "password": "s3cure-pass", "role": "admin"}),
        await api.patch("/users/anything", headers=DEMO_BASIC, json={"role": "viewer"}),
        await api.delete("/users/anything", headers=DEMO_BASIC),
        await api.put("/company", headers=DEMO_BASIC, json={"legal_name": "Defaced Ltd"}),
        await api.post("/partner-firms", headers=DEMO_BASIC, json={"name": "Spam LLP"}),
        await api.patch("/partner-firms/anything", headers=DEMO_BASIC, json={"name": "Spam LLP"}),
        await api.delete("/partner-firms/anything", headers=DEMO_BASIC),
        await api.put("/scoring-policy", headers=DEMO_BASIC, json={
            "config": (await api.get("/scoring-policy", headers=DEMO_BASIC)).json()["defaults"],
            "expected_version": 0, "reason": "vandalism"}),
        await api.delete("/admin/data?confirm=DELETE_ALL", headers=DEMO_BASIC),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)
    assert {r.json()["detail"] for r in refused} == {"Not available in the shared demo workspace"}
    async with AsyncSessionLocal() as db:
        assert await db.scalar(select(func.count()).select_from(m.AppUser).where(m.AppUser.email == email)) == 0

    # Browsing and exploring stay available to visitors.
    assert (await api.get("/users", headers=DEMO_BASIC)).status_code == 200
    assert (await api.get("/company", headers=DEMO_BASIC)).status_code == 200
    preview = await api.post("/scoring-policy/preview", headers=DEMO_BASIC,
                             json=(await api.get("/scoring-policy", headers=DEMO_BASIC)).json()["defaults"])
    assert preview.status_code == 200, preview.text


@pytest.mark.asyncio
async def test_non_ascii_credentials_are_rejected_not_crashed(api):
    import base64

    for email in ("jö@example.com", "démo", "日本"):
        response = await api.post("/auth/login", json={"email": email, "password": "pässword"})
        assert response.status_code == 401, (email, response.status_code)
    basic = base64.b64encode("ädmin:pässword".encode()).decode()
    response = await api.get("/session", headers={"Authorization": f"Basic {basic}", "X-Tenant-ID": "demo"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_failed_sign_ins_lock_the_account_but_not_the_demo(api, monkeypatch):
    from app.api import accounts_routes

    monkeypatch.setattr(accounts_routes.login_failure_limiter, "limit", 3)
    await _signup(api)
    email = _email(api, "Asha")
    for _ in range(3):
        assert (await api.post("/auth/login", json={"email": email, "password": "wrong-pass"})).status_code == 401
    locked = await api.post("/auth/login", json={"email": email.upper(), "password": "s3cure-pass"})
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    # The lock is for the failing client: the owner elsewhere still signs in.
    owner = await api.post("/auth/login", headers={"X-Forwarded-For": "203.0.113.7"},
                           json={"email": email, "password": "s3cure-pass"})
    assert owner.status_code == 200

    # The public demo identifier never locks: others' typos must not block visitors.
    for _ in range(5):
        assert (await api.post("/auth/login", json={"email": "demo", "password": "nope"})).status_code == 401


@pytest.mark.asyncio
async def test_sign_in_and_sign_up_are_limited_per_client(api, monkeypatch):
    from app.api import accounts_routes

    monkeypatch.setattr(accounts_routes.login_client_limiter, "limit", 2)
    monkeypatch.setattr(accounts_routes.signup_client_limiter, "limit", 1)
    await _signup(api)
    second = await api.post("/auth/signup", json={
        "company_name": "Second Co", "display_name": "Ravi", "email": _email(api, "ravi"), "password": "s3cure-pass"})
    assert second.status_code == 429

    email = _email(api, "Asha")
    assert (await api.post("/auth/login", json={"email": email, "password": "s3cure-pass"})).status_code == 200
    assert (await api.post("/auth/login", json={"email": email, "password": "s3cure-pass"})).status_code == 200
    assert (await api.post("/auth/login", json={"email": email, "password": "s3cure-pass"})).status_code == 429


@pytest.mark.asyncio
async def test_bulk_ingest_is_capped(api):
    admin = _auth((await _signup(api))["token"])
    bills = [
        {"id": f"{api.workspace}-FB-{i}", "carrier_name": "Konkan Roadways", "bill_number": f"KRW/{i}",
         "bill_date": "01/06/2025", "lane": "DEL-BOM", "billed_weight_kg": 500, "rate_per_kg": 12,
         "base_charge": 6000, "fuel_surcharge": 480, "gst_amount": 777.6, "total_amount": 7257.6}
        for i in range(501)
    ]
    response = await api.post("/freight-bills", headers=admin, json=bills)
    assert response.status_code == 422
    assert "at most 500" in response.json()["detail"]
    assert (await api.get("/freight-bills", headers=admin)).json()["total"] == 0
    assert api.queued == []


@pytest.mark.asyncio
async def test_forged_forwarded_addresses_share_the_network_budget(api, monkeypatch):
    from app.api import accounts_routes

    monkeypatch.setattr(accounts_routes.login_network_limiter, "limit", 3)
    statuses = []
    for i in range(5):
        # A direct caller controls the first hop; the platform appends the last.
        forged = {"X-Forwarded-For": f"10.0.0.{i}, 198.51.100.9"}
        statuses.append((await api.post("/auth/login", headers=forged,
                                        json={"email": "nobody@example.com", "password": "x"})).status_code)
    assert statuses == [401, 401, 401, 429, 429]


def _bills(api, count: int, **overrides) -> list[dict]:
    return [
        {"id": f"{api.workspace}-FB-{i}", "carrier_name": "Konkan Roadways", "bill_number": f"KRW/{i}",
         "bill_date": f"2025-0{1 + i % 6}-1{i % 9}", "lane": "DEL-BOM", "billed_weight_kg": 500, "rate_per_kg": 12,
         "base_charge": 6000, "fuel_surcharge": 480, "gst_amount": 777.6, "total_amount": 7257.6 + i, **overrides}
        for i in range(count)
    ]


async def _member(api, admin: dict, name: str, role: str) -> dict:
    created = await api.post("/users", headers=admin, json={
        "display_name": name, "email": _email(api, name), "password": "s3cure-pass", "role": role})
    assert created.status_code == 201, created.text
    login = await api.post("/auth/login", json={"email": _email(api, name), "password": "s3cure-pass"})
    return _auth(login.json()["token"])


@pytest.mark.asyncio
async def test_bulk_bill_actions_report_each_bill(api):
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import FreightBill, FreightBillStatus

    admin = _auth((await _signup(api))["token"])
    bills = _bills(api, 3)
    assert (await api.post("/freight-bills", headers=admin, json=bills)).json()["accepted"] == 3
    ids = [b["id"] for b in bills]
    async with AsyncSessionLocal() as db:
        await db.execute(update(FreightBill).where(FreightBill.tenant_id == api.workspace, FreightBill.id.in_(ids[:2]))
                         .values(status=FreightBillStatus.awaiting_review, thread_id="t"))
        await db.commit()

    user = await _member(api, admin, "ravi", "user")
    assert (await api.post("/freight-bills/bulk", headers=user, json={"ids": ids, "action": "approve"})).status_code == 403
    manager = await _member(api, admin, "meera", "manager")
    assert (await api.post("/freight-bills/bulk", headers=manager, json={"ids": ids, "action": "delete"})).status_code == 403

    result = (await api.post("/freight-bills/bulk", headers=manager,
                             json={"ids": ids + [ids[0]], "action": "approve", "notes": "Checked"})).json()
    assert result["succeeded"] == 2 and result["failed"] == 1
    assert [item["id"] for item in result["items"]] == ids  # duplicates collapse
    assert not result["items"][2]["ok"] and result["items"][2]["error"]

    deleted = (await api.post("/freight-bills/bulk", headers=admin,
                              json={"ids": [ids[2], "missing"], "action": "delete"})).json()
    assert deleted["succeeded"] == 1 and deleted["items"][1]["ok"] is False
    assert (await api.get("/freight-bills", headers=admin)).json()["total"] == 2
    assert (await api.post("/freight-bills/bulk", headers=admin,
                           json={"ids": ["x"] * 201, "action": "reaudit"})).status_code == 422


@pytest.mark.asyncio
async def test_bulk_record_actions_and_date_filters(api):
    admin = _auth((await _signup(api))["token"])
    carriers = []
    for code, onboarded in (("AAA", "2025-01-10"), ("BBB", "2025-06-10"), ("CCC", "2025-09-10")):
        response = await api.post("/carriers", headers=admin, json={
            "name": f"Carrier {code}", "carrier_code": code, "onboarded_on": onboarded})
        assert response.status_code == 201, response.text
        carriers.append(response.json()["id"])
    in_range = (await api.get("/carriers", headers=admin, params={"date_from": "2025-05-01", "date_to": "2025-12-31"})).json()
    assert {c["id"] for c in in_range["items"]} == set(carriers[1:])
    assert (await api.get("/carriers", headers=admin, params={"date_from": "soon"})).status_code == 422

    contract = await api.post("/contracts", headers=admin, json={
        "carrier_id": carriers[0], "effective_date": "2025-01-01", "expiry_date": "2025-03-31", "rate_card": [RATE_ROW]})
    assert contract.status_code == 201, contract.text
    in_force = lambda **p: api.get("/contracts", headers=admin, params=p)  # noqa: E731
    assert (await in_force(date_from="2025-03-01", date_to="2025-04-30")).json()["total"] == 1
    assert (await in_force(date_from="2025-04-01")).json()["total"] == 0

    viewer = await _member(api, admin, "vik", "viewer")
    assert (await api.post("/carriers/bulk", headers=viewer, json={"ids": carriers, "action": "delete"})).status_code == 403
    bad = await api.post("/carriers/bulk", headers=admin, json={"ids": carriers, "action": "set_status", "status": "gone"})
    assert bad.status_code == 422
    paused = (await api.post("/carriers/bulk", headers=admin,
                             json={"ids": carriers, "action": "set_status", "status": "inactive"})).json()
    assert paused["succeeded"] == 3
    assert (await api.get("/carriers", headers=admin, params={"status": "inactive"})).json()["total"] == 3
    # The carrier with a contract stays, with the single-delete reason.
    removed = (await api.post("/carriers/bulk", headers=admin, json={"ids": carriers, "action": "delete"})).json()
    assert removed["succeeded"] == 2 and "still used" in removed["items"][0]["error"]


@pytest.mark.asyncio
async def test_metrics_filter_by_period_and_carrier(api):
    admin = _auth((await _signup(api))["token"])
    bills = _bills(api, 6)
    bills[0]["carrier_id"] = None
    assert (await api.post("/freight-bills", headers=admin, json=bills)).json()["accepted"] == 6
    everything = (await api.get("/metrics", headers=admin)).json()
    assert everything["total_bills"] == 6 and sum(m["bills"] for m in everything["monthly"]) == 6
    assert everything["lanes"][0]["lane"] == "DEL-BOM"
    window = (await api.get("/metrics", headers=admin, params={"date_from": "2025-02-01", "date_to": "2025-03-31"})).json()
    assert window["total_bills"] == 2 and [m["month"] for m in window["monthly"]] == ["2025-02", "2025-03"]
    assert (await api.get("/metrics", headers=admin, params={"date_to": "tomorrow"})).status_code == 422


@pytest.mark.asyncio
async def test_ingest_quota_and_extra_field_bounds(api, monkeypatch):
    from app.api import routes

    admin = _auth((await _signup(api))["token"])
    too_many_fields = _bills(api, 1, **{f"erp_{i}": i for i in range(21)})
    assert (await api.post("/freight-bills", headers=admin, json=too_many_fields)).status_code == 422
    huge = _bills(api, 1, erp_note="x" * 5000)
    assert (await api.post("/freight-bills", headers=admin, json=huge)).status_code == 422

    monkeypatch.setattr(routes.settings, "workspace_bills_per_day", 3)
    assert (await api.post("/freight-bills", headers=admin, json=_bills(api, 2))).json()["accepted"] == 2
    over = await api.post("/freight-bills", headers=admin, json=_bills(api, 4)[2:])
    assert over.status_code == 429 and "per 24 hours" in over.json()["detail"]


@pytest.mark.asyncio
async def test_client_correlation_ids_are_bounded(api):
    assert (await api.get("/health", headers={"X-Correlation-ID": "trace-123"})).headers["X-Correlation-ID"] == "trace-123"
    forged = (await api.get("/health", headers={"X-Correlation-ID": "x" * 100})).headers["X-Correlation-ID"]
    assert forged != "x" * 100 and len(forged) <= 64


@pytest.mark.asyncio
async def test_demo_reset_replaces_everything_and_seeds_a_team(api, monkeypatch):
    from sqlalchemy import select

    from app.api import routes
    from app.db.session import AsyncSessionLocal
    from app.models.db_models import Carrier, Company
    from app.worker import tasks

    monkeypatch.setattr(tasks, "enqueue_bill", lambda *args: "task")
    for path in ("/admin/demo", "/admin/rebuild-graph"):
        method = api.delete if path == "/admin/demo" else api.post
        assert (await method(path, headers=DEMO_BASIC)).status_code == 403

    # A visitor's own record (not demo-prefixed) and a missing company do not survive a reset.
    assert (await api.post("/carriers", headers=DEMO_BASIC, json={"name": "Visit Spam", "carrier_code": "SPAM"})).status_code == 201
    reset = await api.post("/admin/demo/load", headers=DEMO_BASIC)
    assert reset.status_code == 202, reset.text
    async with AsyncSessionLocal() as db:
        names = set((await db.execute(select(Carrier.name).where(Carrier.tenant_id == "demo"))).scalars())
        assert "Visit Spam" not in names and names
        assert (await db.execute(select(Company.id).where(Company.tenant_id == "demo"))).scalars().first()
    team = (await api.get("/users", headers=DEMO_BASIC)).json()
    assert {"manager", "user", "viewer"} <= {member["role"] for member in team}
    assert (await api.post("/auth/login", json={"email": team[0]["email"], "password": ""})).status_code in (401, 422)

    # One reset per interval for everyone.
    again = await api.post("/admin/demo/load", headers=DEMO_BASIC)
    assert again.status_code == 429 and int(again.headers["Retry-After"]) > 0
    assert routes.demo_reset_limiter.retry_after("demo") > 0


@pytest.mark.asyncio
async def test_bulk_delete_refreshes_once_even_if_projection_is_unavailable(api, monkeypatch):
    from unittest.mock import AsyncMock

    from app.services.graph_service import get_graph_service

    admin = _auth((await _signup(api))["token"])
    bills = _bills(api, 2)
    assert (await api.post("/freight-bills", headers=admin, json=bills)).json()["accepted"] == 2
    build = AsyncMock(side_effect=RuntimeError("projection unavailable"))
    monkeypatch.setattr(get_graph_service(), "build", build)
    payload = {"ids": [bill["id"] for bill in bills], "action": "delete"}
    assert (await api.post("/freight-bills/bulk", headers=admin, json=payload)).json()["succeeded"] == 2
    build.assert_awaited_once()
    assert build.await_args.args[1] == api.workspace
    assert (await api.get("/freight-bills", headers=admin)).json()["total"] == 0
    assert (await api.post("/freight-bills/bulk", headers=admin, json=payload)).json()["failed"] == 2
    build.assert_awaited_once()
