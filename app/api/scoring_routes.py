"""Tenant-scoped policy controls. Preview never changes historical decisions."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.agent.scoring import ScoringPolicy, assess_risk, confidence_score, default_policy, route_decision
from app.auth import AuthenticatedUser, current_tenant, require_admin, require_workspace_owner
from app.db.session import get_db
from app.models.db_models import FreightBill, ScoringPolicyVersion
from app.services.scoring_policy import active_policy, activate_policy, policy_view

router = APIRouter(prefix="/scoring-policy", tags=["Scoring policy"])


class PolicyChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    config: ScoringPolicy
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=2000)


@router.get("")
async def get_policy(db=Depends(get_db), tenant_id: str = Depends(current_tenant)):
    return {"active": await active_policy(db, tenant_id), "defaults": default_policy().model_dump()}


@router.get("/history")
async def policy_history(limit: int = Query(50, ge=1, le=200), db=Depends(get_db),
                         tenant_id: str = Depends(current_tenant)):
    rows = (await db.execute(select(ScoringPolicyVersion).where(ScoringPolicyVersion.tenant_id == tenant_id)
                            .order_by(ScoringPolicyVersion.version.desc()).limit(limit))).scalars().all()
    return [policy_view(row) for row in rows]


@router.put("")
async def save_policy(payload: PolicyChange, db=Depends(get_db), user: AuthenticatedUser = Depends(require_workspace_owner)):
    return await activate_policy(db, user.tenant_id, payload.config, payload.expected_version,
                                 user.username, payload.reason)


@router.post("/preview")
async def preview_policy(config: ScoringPolicy, db=Depends(get_db), user: AuthenticatedUser = Depends(require_admin)):
    rows = (await db.execute(select(FreightBill).where(
        FreightBill.tenant_id == user.tenant_id, FreightBill.confidence_score.is_not(None))
        .order_by(FreightBill.created_at.desc(), FreightBill.id.asc()).limit(200))).scalars().all()
    results = []
    skipped = 0
    for bill in rows:
        evidence = bill.evidence or {}
        # Older audits did not store the boolean; do not guess from explanatory text.
        if "contract_ambiguous" not in evidence or not isinstance(evidence.get("findings"), list):
            skipped += 1
            continue
        findings = evidence["findings"]
        ambiguous = evidence["contract_ambiguous"]
        original = ScoringPolicy.model_validate((evidence.get("scoring_policy") or {}).get("config", {}))
        before = route_decision(findings, confidence_score(findings, original, ambiguous), original)
        after_confidence = confidence_score(findings, config, ambiguous)
        after = route_decision(findings, after_confidence, config)
        risk = assess_risk({"total_amount": float(bill.total_amount)}, findings, ambiguous, config)
        results.append({"bill_id": bill.id, "bill_number": bill.bill_number, "before": before, "after": after,
                        "confidence": after_confidence, "before_risk": bill.risk_score, "after_risk": risk["score"]})
    return {"sampled": len(rows), "evaluated": len(results), "skipped": skipped,
            "routing_changed": sum(r["before"] != r["after"] for r in results),
            "risk_changed": sum(r["before_risk"] != r["after_risk"] for r in results), "items": results,
            "note": "Recent audit findings only; validation is not replayed. This compares routing, not accuracy. Older audits without ambiguity evidence are skipped."}
