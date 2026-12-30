"""API representations of freight bills, shared by bill and record routes."""

from __future__ import annotations

from app.models.db_models import FreightBill

ISSUE_SEVERITIES = ("error", "warn")
_SEVERITY_ORDER = {"error": 0, "warn": 1}


def _status(fb: FreightBill) -> str:
    return fb.status.value if fb.status else "unknown"


def bill_issues(fb: FreightBill) -> list[dict]:
    findings = (fb.evidence or {}).get("findings") or []
    issues = [
        {"code": f.get("code"), "severity": f.get("severity"), "message": f.get("message")}
        for f in findings
        if isinstance(f, dict) and f.get("severity") in ISSUE_SEVERITIES
    ]
    return sorted(issues, key=lambda i: _SEVERITY_ORDER.get(i["severity"], 9))


def bill_summary(fb: FreightBill) -> dict:
    return {
        "id": fb.id,
        "carrier_id": fb.carrier_id,
        "carrier_name": fb.carrier_name,
        "bill_number": fb.bill_number,
        "bill_date": fb.bill_date,
        "shipment_reference": fb.shipment_reference,
        "lane": fb.lane,
        "billed_weight_kg": fb.billed_weight_kg,
        "total_amount": fb.total_amount,
        "approved_amount": fb.approved_amount,
        "status": _status(fb),
        "decision": fb.decision,
        "confidence_score": fb.confidence_score,
        "risk_score": fb.risk_score,
        "issues": bill_issues(fb),
        "reviewed_by": fb.reviewed_by,
        "resolution": fb.resolution,
        "created_at": fb.created_at,
        "updated_at": fb.updated_at,
    }


def bill_detail(fb: FreightBill) -> dict:
    return {
        **bill_summary(fb),
        "tenant_id": fb.tenant_id,
        "workflow_type": fb.workflow_type,
        "idempotency_key": fb.idempotency_key,
        "rate_per_kg": fb.rate_per_kg,
        "billing_unit": fb.billing_unit,
        "base_charge": fb.base_charge,
        "fuel_surcharge": fb.fuel_surcharge,
        "extra_charges": fb.extra_charges or [],
        "gst_amount": fb.gst_amount,
        "decision_reason": fb.decision_reason,
        "evidence": fb.evidence,
        "reviewer_decision": fb.reviewer_decision,
        "reviewer_notes": fb.reviewer_notes,
        "reviewed_at": fb.reviewed_at,
        "resolution_notes": fb.resolution_notes,
        "resolved_by": fb.resolved_by,
        "resolved_at": fb.resolved_at,
        "processing_started_at": fb.processing_started_at,
        "processing_completed_at": fb.processing_completed_at,
        "correlation_id": fb.correlation_id,
    }
