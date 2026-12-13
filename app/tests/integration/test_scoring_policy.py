"""Policy API authorization, tenant isolation, concurrency and durable audit snapshots."""
import asyncio
import os
import uuid
from datetime import datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from fastapi import HTTPException

from app.agent.agent import decide
from app.agent.execution import claim_bill
from app.agent.scoring import ScoringPolicy
from app.auth import AuthenticatedUser, require_current_user
from app.db.session import AsyncSessionLocal, engine
from app.main import app
from app.models.db_models import AuditLog, FreightBill, FreightBillStatus, ScoringPolicyVersion
from app.services.freight_service import persist_result, reset_for_reaudit
from app.services.scoring_policy import activate_policy, active_policy

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not configured")]


@pytest_asyncio.fixture
async def scope():
    tenant = "risk-" + uuid.uuid4().hex[:12]
    yield tenant
    app.dependency_overrides.pop(require_current_user, None)
    async with AsyncSessionLocal() as db:
        for model in (AuditLog, FreightBill, ScoringPolicyVersion):
            await db.execute(delete(model).where(model.tenant_id.in_([tenant, tenant + "-other"])))
        await db.commit()
    await engine.dispose()


def identity(tenant, role="admin"):
    app.dependency_overrides[require_current_user] = lambda: AuthenticatedUser(username="tester", role=role, tenant_id=tenant)


@pytest.mark.asyncio
async def test_api_permissions_history_validation_and_isolation(scope):
    identity(scope)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        original = (await client.get("/scoring-policy")).json()
        assert original["active"]["version"] == 0
        config = original["defaults"]
        payload = {"config": config, "expected_version": 0, "reason": "Initial policy"}
        for role in ("viewer", "user", "manager"):
            identity(scope, role)
            assert (await client.put("/scoring-policy", json=payload)).status_code == 403
            assert (await client.post("/scoring-policy/preview", json=config)).status_code == 403
            assert (await client.get("/scoring-policy")).status_code == 200
        identity(scope)
        bad = {**payload, "config": {**config, "dispute_threshold": .95}}
        assert (await client.put("/scoring-policy", json=bad)).status_code == 422
        saved = await client.put("/scoring-policy", json=payload)
        assert saved.status_code == 200 and saved.json()["version"] == 1
        assert (await client.put("/scoring-policy", json=payload)).status_code == 409
        assert len((await client.get("/scoring-policy/history")).json()) == 1
        identity(scope + "-other")
        assert (await client.get("/scoring-policy")).json()["active"]["version"] == 0
        assert (await client.get("/scoring-policy/history")).json() == []


@pytest.mark.asyncio
async def test_concurrent_activations_cannot_overwrite_each_other(scope):
    async def activate():
        async with AsyncSessionLocal() as db:
            try:
                return await activate_policy(db, scope, ScoringPolicy(), 0, "tester", "Concurrent test")
            except HTTPException as exc:
                return exc.status_code
    results = await asyncio.gather(activate(), activate())
    assert sum(isinstance(r, dict) for r in results) == 1
    assert 409 in results


async def insert_bill(tenant, bill_id, total=1000, created=None):
    async with AsyncSessionLocal() as db:
        db.add(FreightBill(id=bill_id, tenant_id=tenant, carrier_name="Test carrier", bill_number=bill_id,
                           total_amount=total, status=FreightBillStatus.pending,
                           created_at=created or datetime.utcnow()))
        await db.commit()


@pytest.mark.asyncio
async def test_snapshot_survives_retry_and_resume_and_reaudit_clears_it(scope):
    await insert_bill(scope, "B")
    assert await claim_bill("B", scope, "thread", "task")
    async with AsyncSessionLocal() as db:
        fb = (await db.execute(select(FreightBill).where(FreightBill.tenant_id == scope))).scalar_one()
        snapshot = fb.evidence["scoring_policy"]
        assert snapshot["version"] == 0
        await activate_policy(db, scope, ScoringPolicy(warning_penalty=.2), 0, "tester", "Raise warnings")
    assert await claim_bill("B", scope, "retry-thread", "task")
    async with AsyncSessionLocal() as db:
        fb = (await db.execute(select(FreightBill).where(FreightBill.tenant_id == scope))).scalar_one()
        assert fb.evidence["scoring_policy"] == snapshot
        state = await decide({"bill_id": "B", "bill": {"total_amount": 1000}, "scoring_policy": snapshot,
                              "findings": [{"code": "MISSING", "severity": "warn", "message": "Missing evidence"}]})
        state["findings"] = [{"code": "MISSING", "severity": "warn", "message": "Missing evidence"}]
        await persist_result(db, "B", state, True, scope)
        await persist_result(db, "B", {**state, "reviewer_decision": "approve"}, False, scope, audit_from=1)
        await db.refresh(fb)
        assert fb.evidence["scoring_policy"] == snapshot and fb.confidence_score == .92
        assert fb.risk_score == 3
        await reset_for_reaudit(db, "B", scope, actor="tester")
        await db.commit()
        assert fb.risk_score is None and "scoring_policy" not in (fb.evidence or {})
    assert await claim_bill("B", scope, "new-thread", "new-task")
    async with AsyncSessionLocal() as db:
        fb = (await db.execute(select(FreightBill).where(FreightBill.tenant_id == scope))).scalar_one()
        assert fb.evidence["scoring_policy"]["version"] == 1


@pytest.mark.asyncio
async def test_preview_is_read_only_and_sorting_is_global(scope):
    identity(scope)
    for bid, amount, total in [("low", 10, 10_000_000), ("high", 1_000_000, 10_000_000), ("old", None, 100)]:
        await insert_bill(scope, bid, total, datetime.utcnow() - timedelta(days=1 if bid == "low" else 0))
        async with AsyncSessionLocal() as db:
            findings = [{"code": "BASE_CHARGE_MISMATCH", "severity": "error", "message": "Overcharge", "detail": {"overcharge": amount}}] if amount else []
            state = await decide({"bill_id": bid, "bill": {"total_amount": total}, "findings": findings})
            state["findings"] = findings
            await persist_result(db, bid, state, True, scope)
            if bid == "old":
                fb = (await db.execute(select(FreightBill).where(FreightBill.tenant_id == scope, FreightBill.id == bid))).scalar_one()
                fb.risk_score = None
                fb.evidence = {"findings": []}
                await db.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        ranked = await client.get("/freight-bills?sort=-risk_score&limit=1&status=awaiting_review")
        assert ranked.status_code == 200, ranked.text
        assert ranked.json()["items"][0]["id"] == "high"
        config = ScoringPolicy(error_penalty=.7).model_dump()
        preview = (await client.post("/scoring-policy/preview", json=config)).json()
        assert preview["evaluated"] == 2 and preview["skipped"] == 1
        assert preview["routing_changed"] == 2
        assert (await client.get("/scoring-policy")).json()["active"]["version"] == 0
        bill = (await client.get("/freight-bills/high")).json()
        assert bill["decision"] == "flag" and bill["risk_score"] == 80
        identity(scope + "-other")
        assert (await client.post("/scoring-policy/preview", json=config)).json()["sampled"] == 0
