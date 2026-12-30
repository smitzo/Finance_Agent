"""API representations of freight bills, shared by bill and record routes."""

from __future__ import annotations

from app.models.db_models import FreightBill, FreightBillLine
from app.services.bill_lines import line_values

ISSUE_SEVERITIES = ("error", "warn")
_SEVERITY_ORDER = {"error": 0, "warn": 1}


def _status(fb: FreightBill) -> str:
    return fb.status.value if fb.status else "unknown"


def bill_issues(fb: FreightBill) -> list[dict]:
    findings = (fb.evidence or {}).get("findings") or []
    issues = [
        {"code": f.get("code"), "severity": f.get("severity"), "message": f.get("message"),
         **({"line": f["line"]} if f.get("line") else {})}
        for f in findings
        if isinstance(f, dict) and f.get("severity") in ISSUE_SEVERITIES
    ]
    return sorted(issues, key=lambda i: _SEVERITY_ORDER.get(i["severity"], 9))


# A long bill can have hundreds; lists show the worst, the bill itself shows all.
SUMMARY_ISSUES = 20


def bill_summary(fb: FreightBill) -> dict:
    issues = bill_issues(fb)
    return {
        "id": fb.id,
        "carrier_id": fb.carrier_id,
        "carrier_name": fb.carrier_name,
        "bill_number": fb.bill_number,
        "bill_date": fb.bill_date,
        "shipment_reference": fb.shipment_reference,
        "lane": fb.lane,
        "billed_weight_kg": fb.billed_weight_kg,
        "line_count": fb.line_count,
        "total_amount": fb.total_amount,
        "approved_amount": fb.approved_amount,
        "status": _status(fb),
        "decision": fb.decision,
        "confidence_score": fb.confidence_score,
        "risk_score": fb.risk_score,
        "payable_amount": ((fb.evidence or {}).get("settlement") or {}).get("payable"),
        "issues": issues[:SUMMARY_ISSUES],
        "issue_count": len(issues),
        "reviewed_by": fb.reviewed_by,
        "resolution": fb.resolution,
        "created_at": fb.created_at,
        "updated_at": fb.updated_at,
    }


def line_view(line: FreightBillLine) -> dict:
    return {
        "line_number": line.line_number,
        **line_values(line),
        "extra_charges": line.extra_charges or [],
        "contract_id": line.contract_id,
        "outcome": line.outcome,
        "payable_amount": line.payable_amount,
        "disputed_amount": line.disputed_amount,
        "held_amount": line.held_amount,
        "unverified_amount": line.unverified_amount,
        "charges": line.charges or [],
    }


def bill_detail(fb: FreightBill, lines: list[FreightBillLine]) -> dict:
    return {
        **bill_summary(fb),
        "lines": [line_view(line) for line in lines],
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
