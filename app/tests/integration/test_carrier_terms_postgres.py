"""Real carrier terms, audited from PostgreSQL records through the agent's own steps.

Run with DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not configured"),
]

SLABS = [
    {"lane": "DEL-BOM", "rate_per_kg": 20.0, "max_weight_kg": 99.99, "fuel_surcharge_percent": 0},
    {"lane": "DEL-BOM", "rate_per_kg": 12.0, "min_weight_kg": 100, "fuel_surcharge_percent": 0},
]


class Workspace:
    """One tenant with a carrier on weight slabs; bills are ingested a minute apart."""

    def __init__(self) -> None:
        self.tenant = f"it-{uuid.uuid4().hex[:10]}"
        self.clock = datetime(2026, 10, 10, 9)

    async def add(self, *rows) -> None:
        from app.db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            for row in rows:
                db.add(row)
                await db.flush()
            await db.commit()

    async def shipment(self, sid: str, weights: list[float], carrier: str = "CAR-A", **fields) -> None:
        from app.models.db_models import BillOfLading, Shipment
        await self.add(
            Shipment(**{"id": sid, "tenant_id": self.tenant, "carrier_id": carrier, "lane": "DEL-BOM",
                        "shipment_date": "2026-10-05", "status": "delivered", "total_weight_kg": sum(weights), **fields}),
            *(BillOfLading(id=f"{sid}-{i}", tenant_id=self.tenant, shipment_id=sid, delivery_date="2026-10-07",
                           actual_weight_kg=w) for i, w in enumerate(weights)),
        )

    async def audit(self, sid: str, weight: float, rate: float, **fields) -> dict:
        """Ingest a bill and return its decision with the findings that are not ok."""
        from app.agent import agent
        from app.agent.execution import bill_payload
        from app.models.db_models import FreightBill, FreightBillStatus

        self.clock += timedelta(minutes=1)
        base = round(weight * rate, 2)
        bill = FreightBill(**{
            "id": f"FB-{uuid.uuid4().hex[:8]}", "tenant_id": self.tenant, "carrier_id": "CAR-A",
            "carrier_name": "Konkan Roadways", "bill_number": uuid.uuid4().hex, "bill_date": "2026-10-10",
            "shipment_reference": sid, "lane": "DEL-BOM", "billed_weight_kg": weight, "rate_per_kg": rate,
            "billing_unit": "kg", "base_charge": base, "fuel_surcharge": 0, "gst_amount": 0, "total_amount": base,
            "status": FreightBillStatus.pending, "created_at": self.clock, **fields,
        })
        payload = bill_payload(bill)
        state = {"bill": payload, "bill_id": bill.id, "tenant_id": self.tenant}
        await self.add(bill)
        findings: list[dict] = []
        for step in (agent.load_context, agent.validate, agent.resolve_ambiguity, agent.decide):
            update = await step({**state, "findings": findings})
            findings += update.pop("findings", [])
            state.update(update)
        issues = {f["code"]: f for f in findings if f["severity"] != "ok"}
        return {"decision": state["decision"], "issues": issues, "risk": state["risk_assessment"]}


@pytest_asyncio.fixture
async def workspace():
    from app.db.session import AsyncSessionLocal, engine
    from app.models.db_models import AuditLog, BillOfLading, Carrier, CarrierContract, FreightBill, Shipment

    ws = Workspace()
    await ws.add(
        Carrier(id="CAR-A", tenant_id=ws.tenant, name="Konkan Roadways", carrier_code="KRW"),
        Carrier(id="CAR-B", tenant_id=ws.tenant, name="Nilgiri Roadlines", carrier_code="NRL"),
        CarrierContract(id="CC-A", tenant_id=ws.tenant, carrier_id="CAR-A", effective_date="2026-04-01",
                        expiry_date="2027-03-31", status="active", rate_card=SLABS),
    )
    yield ws
    async with AsyncSessionLocal() as db:
        for model in (AuditLog, FreightBill, BillOfLading, Shipment, CarrierContract, Carrier):
            await db.execute(delete(model).where(model.tenant_id == ws.tenant))
        await db.commit()
    await engine.dispose()


@pytest.mark.asyncio
async def test_rates_follow_the_shipment_weight(workspace):
    await workspace.shipment("SHP-HEAVY", [946.5])
    await workspace.shipment("SHP-PARTS", [95.48, 80])

    light_rate = await workspace.audit("SHP-HEAVY", 946.5, 20.0)
    assert light_rate["decision"] == "flag"
    assert light_rate["issues"]["BASE_CHARGE_MISMATCH"]["detail"]["overcharge"] == 7572.0

    for weight in (95.48, 80):  # each part is under 100 kg, the shipment is not
        part = await workspace.audit("SHP-PARTS", weight, 12.0)
        assert (part["decision"], part["issues"]) == ("auto_approve", {})


@pytest.mark.asyncio
async def test_a_bill_from_another_carrier_goes_to_a_person(workspace):
    await workspace.shipment("SHP-B", [500], carrier="CAR-B")
    result = await workspace.audit("SHP-B", 500, 12.0)  # right for CAR-A's contract, but CAR-B carried it
    assert (result["decision"], set(result["issues"])) == ("flag", {"SHIPMENT_CARRIER_MISMATCH"})
    assert "booked with Nilgiri Roadlines" in result["issues"]["SHIPMENT_CARRIER_MISMATCH"]["message"]


@pytest.mark.asyncio
async def test_a_small_shipment_is_not_paid_twice(workspace):
    await workspace.shipment("SHP-SMALL", [4])
    first = await workspace.audit("SHP-SMALL", 4, 20.0)
    again = await workspace.audit("SHP-SMALL", 4, 20.0)  # new invoice number
    assert (first["decision"], first["issues"]) == ("auto_approve", {})
    assert again["decision"] == "dispute"
    assert "already billed" in again["issues"]["WEIGHT_MISMATCH"]["message"]
