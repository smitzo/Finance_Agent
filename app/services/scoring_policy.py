"""Append-only tenant scoring policy versions and reproducible audit snapshots."""
from sqlalchemy import select, text
from fastapi import HTTPException

from app.agent.scoring import ScoringPolicy, default_policy
from app.models.db_models import ScoringPolicyVersion


def policy_view(row):
    return {"version": row.version, "config": row.config, "created_by": row.created_by,
            "reason": row.reason, "created_at": row.created_at.isoformat() if row.created_at else None}


async def active_policy(db, tenant_id: str) -> dict:
    row = (await db.execute(select(ScoringPolicyVersion).where(
        ScoringPolicyVersion.tenant_id == tenant_id).order_by(ScoringPolicyVersion.version.desc()).limit(1))).scalar_one_or_none()
    return policy_view(row) if row else {"version": 0, "config": default_policy().model_dump(),
                                       "created_by": None, "reason": "Application defaults", "created_at": None}


async def activate_policy(db, tenant_id: str, config: ScoringPolicy, expected_version: int, actor: str, reason: str):
    # Serialize the first insert as well as updates; a row lock cannot lock absent rows.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                     {"key": "scoring-policy:" + tenant_id})
    current = await active_policy(db, tenant_id)
    if expected_version != current["version"]:
        raise HTTPException(409, "Policy changed. Reload and preview your changes again.")
    row = ScoringPolicyVersion(tenant_id=tenant_id, version=current["version"] + 1,
                               config=config.model_dump(), created_by=actor, reason=reason)
    db.add(row)
    await db.commit()
    return policy_view(row)
