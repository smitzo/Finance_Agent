"""A monthly bill with many lorry receipts, from the API through the agent to payment.

Run with DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import csv
import io
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not configured"),
]


class Workspace:
    def __init__(self, client, token: str, tenant: str) -> None:
        self.client, self.tenant, self.headers = client, tenant, {"Authorization": f"Bearer {token}"}

    async def call(self, method: str, path: str, status: int = 200, **kwargs):
        response = await self.client.request(method, path, headers=self.headers, **kwargs)
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    async def shipment(self, sid: str, weight: float = 1000, **fields) -> None:
        await self.call("POST", "/shipments", 201, json={
            "id": sid, "carrier_id": "KRW", "contract_id": None, "lane": "DEL-BOM", "shipment_date": "2026-10-05",
            "status": "delivered", "total_weight_kg": weight,
            "bols": [{"delivery_date": "2026-10-07", "actual_weight_kg": weight}], **fields})

    async def bill(self, lines: list[dict], number: str | None = None, status: int = 202, **fields) -> str | dict:
        taxable = sum(i["base_charge"] + i["fuel_surcharge"] + sum(e["amount"] for e in i.get("extra_charges") or []) for i in lines)
        gst = round(taxable * 0.18, 2)
        sent = await self.call("POST", "/freight-bills", status, json={
            "carrier_id": "KRW", "carrier_name": "Konkan Roadways", "bill_number": number or uuid.uuid4().hex[:12],
            "bill_date": "2026-10-31", "lines": lines, "gst_amount": gst, "total_amount": round(taxable + gst, 2), **fields})
        return sent["id"] if status == 202 else sent

    async def audit(self, bill_id: str) -> dict:
        from app.agent.execution import process_agent_for_bill
        await process_agent_for_bill(bill_id, self.tenant, "test")
        return await self.call("GET", f"/freight-bills/{bill_id}")

    async def review(self, bill_id: str, decision: str) -> dict:
        from app.agent.execution import resume_agent_for_bill
        from app.db.session import AsyncSessionLocal
        from app.models.db_models import FreightBill
        await self.call("POST", f"/review/{bill_id}", 202, json={"reviewer_decision": decision})
        async with AsyncSessionLocal() as db:
            thread = (await db.execute(select(FreightBill.thread_id).where(
                FreightBill.tenant_id == self.tenant, FreightBill.id == bill_id))).scalar_one()
        await resume_agent_for_bill(bill_id, self.tenant, thread, decision, None, "test", reviewer="asha")
        return await self.call("GET", f"/freight-bills/{bill_id}")


@pytest_asyncio.fixture
async def ws(monkeypatch):
    import httpx

    from app.agent.checkpoint import close_agent_runtime
    from app.api import routes
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.models import db_models as m

    monkeypatch.setattr(routes, "enqueue_bill", lambda *args: "task")
    monkeypatch.setattr(routes, "enqueue_review_resume", lambda *args: "task")
    tenant = f"lr-{uuid.uuid4().hex[:8]}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        signup = await client.post("/auth/signup", json={
            "workspace_id": tenant, "company_name": "Long Bill Foods", "display_name": "Asha",
            "email": f"asha@{tenant}.example.test", "password": "s3cure-pass"})
        workspace = Workspace(client, signup.json()["token"], tenant)
        await workspace.call("POST", "/carriers", 201, json={"id": "KRW", "name": "Konkan Roadways", "carrier_code": "KRW"})
        await workspace.call("POST", "/contracts", 201, json={
            "id": "CC", "carrier_id": "KRW", "effective_date": "2026-04-01", "expiry_date": "2027-03-31",
            "rate_card": [{"lane": "DEL-BOM", "rate_per_kg": 12, "fuel_surcharge_percent": 10, "gst_percent": 18}]})
        yield workspace
    await close_agent_runtime()
    async with AsyncSessionLocal() as db:
        for model in (m.AuditLog, m.FreightBill, m.BillOfLading, m.Shipment, m.CarrierContract, m.Carrier,
                      m.UserSession, m.AppUser, m.Company):
            await db.execute(delete(model).where(model.tenant_id == tenant))
        await db.commit()
    await engine.dispose()


def line(sid: str | None, weight: float = 1000, rate: float = 12, **fields) -> dict:
    base = round(weight * rate, 2)
    return {"shipment_reference": sid, "lane": "DEL-BOM", "billed_weight_kg": weight, "rate_per_kg": rate,
            "base_charge": base, "fuel_surcharge": round(base * 0.1, 2), **fields}


@pytest.mark.asyncio
async def test_a_correct_long_bill_is_paid_without_a_person(ws):
    for n in range(1, 31):
        await ws.shipment(f"S{n}")
    bill = await ws.audit(await ws.bill([line(f"S{n}", lr_number=f"LR/{n}", vehicle_number="MH12AB1234") for n in range(1, 31)]))
    assert (bill["status"], bill["decision"], bill["line_count"]) == ("approved", "auto_approve", 30)
    assert bill["approved_amount"] == bill["total_amount"] == bill["payable_amount"] == 30 * 13200 * 1.18
    assert {item["outcome"] for item in bill["lines"]} == {"pay"}
    assert (await ws.call("GET", "/freight-bills", params={"q": "LR/17"}))["total"] == 1
    assert (await ws.call("GET", "/freight-bills", params={"shipment_reference": "S9"}))["total"] == 1
    assert (await ws.call("GET", "/shipments/S9"))["billed_weight_kg"] == 1000


@pytest.mark.asyncio
async def test_wrong_lines_are_separated_and_the_rest_is_paid(ws):
    for n in range(1, 5):
        await ws.shipment(f"S{n}")
    await ws.audit(await ws.bill([line("S4")], number="EARLIER"))
    held = await ws.audit(await ws.bill([
        line("S1"), line("S2", rate=13), line("S3"), line("S3"), line("S4"),
        line("S1", weight=500, extra_charges=[{"type": "toll", "amount": 100}]) | {"shipment_reference": None, "lane": "DEL-CCU"},
    ]))
    assert held["status"] == "awaiting_review"
    assert [item["outcome"] for item in held["lines"]] == ["pay", "pay_agreed", "pay", "hold", "hold", "cannot_verify"]
    assert [item["payable_amount"] for item in held["lines"]] == [13200, 13200, 13200, 0, 0, 0]
    assert "line 3 of this bill" in held["lines"][3]["charges"][0]["reason"]
    assert held["lines"][1]["disputed_amount"] == 1100
    assert held["payable_amount"] == round(3 * 13200 * 1.18, 2)
    assert held["decision_reason"].startswith("2 of 6 lines are payable as billed")
    settled = held["evidence"]["settlement"]
    problems = [f for f in held["evidence"]["findings"] if f["severity"] != "ok"]
    listed = (await ws.call("GET", "/freight-bills", params={"q": held["bill_number"]}))["items"][0]
    assert listed["issue_count"] == len(problems) and listed["payable_amount"] == settled["payable"]
    assert sorted((i["code"], i.get("line") or 0) for i in listed["issues"]) == sorted((f["code"], f.get("line") or 0) for f in problems)
    counted = {e["code"]: e["count"] for e in (await ws.call("GET", "/metrics"))["top_exceptions"]}
    assert counted["BASE_CHARGE_MISMATCH"] == sum(f["code"] == "BASE_CHARGE_MISMATCH" for f in problems)
    assert round(sum(settled[k] for k in ("payable", "disputed", "held", "unverified")), 2) == held["total_amount"]

    rows = list(csv.DictReader(io.StringIO((await ws.client.get(
        "/freight-bills/export.csv", headers=ws.headers, params={"layout": "lines", "q": held["bill_number"]})).text)))
    assert [r["result"] for r in rows] == [item["outcome"] for item in held["lines"]]
    assert rows[1]["disputed_before_gst"] == "1100" and rows[5]["missing_record"] == "Contract for the lane"
    on_s3 = (await ws.call("GET", "/shipments/S3"))["bills"][0]["on_shipment"]
    assert on_s3 == {"lines": 2, "billed_weight_kg": 2000, "amount_before_gst": 26400}

    paid = await ws.review(held["id"], "approve_payable")
    assert (paid["status"], paid["approved_amount"]) == ("approved", held["payable_amount"])
    metrics = await ws.call("GET", "/metrics")
    assert metrics["recovered_value"] == 0  # unpaid is not recovered until the transporter agrees
    assert (await ws.call("DELETE", "/shipments/S1", 409))["detail"]


@pytest.mark.asyncio
async def test_a_line_left_unpaid_can_be_billed_again(ws):
    await ws.shipment("S1")
    await ws.shipment("S2", carrier_id="KRW")
    await ws.call("POST", "/carriers", 201, json={"id": "OTH", "name": "Other Lines", "carrier_code": "OTH"})
    await ws.call("PATCH", "/shipments/S2", json={"carrier_id": "OTH"})
    held = await ws.audit(await ws.bill([line("S1"), line("S2")]))
    assert [item["outcome"] for item in held["lines"]] == ["pay", "hold"]
    await ws.review(held["id"], "approve_payable")
    await ws.call("PATCH", "/shipments/S2", json={"carrier_id": "KRW"})
    again = await ws.audit(await ws.bill([line("S2")]))
    assert again["decision"] == "auto_approve"
    twice = await ws.audit(await ws.bill([line("S1")]))
    assert twice["decision"] == "dispute" and twice["lines"][0]["outcome"] == "hold"


@pytest.mark.asyncio
async def test_a_receipt_without_a_shipment_record_is_paid_once(ws):
    first = await ws.audit(await ws.bill([line(None, lr_number="KRW-778/A")]))
    again = await ws.audit(await ws.bill([line(None, lr_number="krw 778 a")]))
    assert first["lines"][0]["outcome"] == "pay" and first["status"] == "awaiting_review"  # no delivery to check
    assert again["status"] == "awaiting_review" and again["lines"][0]["outcome"] == "hold"
    assert first["id"] in again["lines"][0]["charges"][0]["reason"]


@pytest.mark.asyncio
async def test_a_line_without_a_shipment_is_no_easier_to_approve_in_a_long_bill(ws):
    await ws.shipment("S1")
    bill = await ws.audit(await ws.bill([line("S1"), line(None)]))
    assert bill["status"] == "awaiting_review"
    assert {i["line"] for i in bill["issues"]} == {2}


@pytest.mark.asyncio
async def test_the_scoring_preview_agrees_with_the_audit(ws):
    for n in (1, 2):
        await ws.shipment(f"S{n}")
    await ws.audit(await ws.bill([line("S1"), line("S2", rate=13)]))
    config = (await ws.call("GET", "/scoring-policy"))["defaults"]
    preview = await ws.call("POST", "/scoring-policy/preview", json=config)
    assert preview["evaluated"] == 1 and preview["routing_changed"] == 0
    assert preview["items"][0]["before"] == "flag"


@pytest.mark.asyncio
async def test_correcting_lines_audits_the_bill_afresh(ws):
    for n in (1, 2, 3):
        await ws.shipment(f"S{n}")
    held = await ws.audit(await ws.bill([line("S1"), line("S2", rate=13)]))
    path = f"/freight-bills/{held['id']}"
    await ws.call("POST", f"/review/{held['id']}", 422, json={"reviewer_decision": "half"})
    await ws.call("PATCH", path, 422, json={"base_charge": 5})
    good = [line("S1"), line("S2"), line("S3")]
    fixed = await ws.call("PATCH", path, json={"lines": good, "gst_amount": 7128, "total_amount": 46728})
    assert (fixed["status"], fixed["line_count"], fixed["base_charge"]) == ("pending", 3, 36000)
    assert all(item["outcome"] is None for item in fixed["lines"]) and fixed["payable_amount"] is None
    assert (await ws.audit(held["id"]))["decision"] == "auto_approve"
    changed = [e for e in await ws.call("GET", f"{path}/audit") if e["event"] == "bill_edited"][0]["detail"]["changes"]
    assert changed["lines"] == {"from": "2 lines", "to": "3 lines", "changed": [2, 3]}


@pytest.mark.asyncio
async def test_requests_mixing_both_shapes_are_refused(ws):
    await ws.bill([line("S1")], status=422, lane="DEL-BOM")
    await ws.bill([line("S1") | {"lr_no": "typo"}], status=422)
    one = {**line("S1"), "carrier_id": "KRW", "carrier_name": "Konkan Roadways", "bill_number": "ONE",
           "bill_date": "2026-10-31", "gst_amount": 0, "total_amount": 13200, "lr_number": "LR-9"}
    sent = await ws.call("POST", "/freight-bills", 202, json=one)
    stored = await ws.call("GET", f"/freight-bills/{sent['id']}")
    assert stored["lines"][0]["lr_number"] == "LR-9" and stored["lane"] == "DEL-BOM" and not stored["evidence"]
    await ws.call("POST", "/freight-bills", 422, json={k: v for k, v in one.items() if k != "lane"})


@pytest.mark.asyncio
async def test_a_bill_with_nothing_to_split_cannot_be_part_paid(ws):
    await ws.shipment("S1")
    held = await ws.audit(await ws.bill([line(None) | {"lane": "DEL-CCU"}]))
    refused = await ws.call("POST", f"/review/{held['id']}", 409, json={"reviewer_decision": "approve_payable"})
    assert "no part to pay" in refused["detail"]


@pytest.mark.asyncio
async def test_a_bill_from_a_carrier_with_no_record_waits_for_a_person(ws):
    new = {"carrier_id": None, "carrier_name": "Zenith Hill Movers"}
    single = await ws.audit(await ws.bill([line("S1")], **new))
    several = await ws.audit(await ws.bill([line("S2"), line(None, 400)], **new))
    for bill in (single, several):
        assert (bill["status"], bill["decision"], bill["payable_amount"]) == ("awaiting_review", "flag", 0)
        assert "UNKNOWN_CARRIER" in {issue["code"] for issue in bill["issues"]}
        assert {item["outcome"] for item in bill["lines"]} == {"cannot_verify"}

    # Billing more than was delivered is wrong whoever the carrier is.
    await ws.shipment("S3")
    assert (await ws.audit(await ws.bill([line("S3", 1500)], **new)))["status"] == "disputed"

    assert (await ws.review(several["id"], "reject"))["status"] == "rejected"
    # Once the carrier, its rates and the trip are on record, the waiting bill passes on its own.
    await ws.call("POST", "/carriers", 201, json={"id": "ZHM", "name": "Zenith Hill Movers", "carrier_code": "ZHM"})
    await ws.call("POST", "/contracts", 201, json={
        "id": "ZC", "carrier_id": "ZHM", "effective_date": "2026-04-01", "expiry_date": "2027-03-31",
        "rate_card": [{"lane": "DEL-BOM", "rate_per_kg": 12, "fuel_surcharge_percent": 10, "gst_percent": 18}]})
    await ws.shipment("S1", carrier_id="ZHM")
    await ws.call("POST", f"/freight-bills/{single['id']}/reaudit", 202)
    assert (await ws.audit(single["id"]))["status"] == "approved"
