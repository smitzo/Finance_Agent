"""Versioned, deterministic routing and review-priority policies (not probabilities)."""
from __future__ import annotations

import math
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Points = Annotated[int, Field(ge=0, le=100, strict=True)]


class Band(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minimum: float = Field(ge=0, allow_inf_nan=False)
    points: Points


class ScoringPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error_penalty: Unit = 0.25
    warning_penalty: Unit = 0.08
    ambiguity_penalty: Unit = 0.15
    auto_approve_threshold: Unit = 0.85
    dispute_threshold: Unit = 0.40
    amount_bands: list[Band] = Field(default_factory=lambda: [
        Band(minimum=m, points=p) for m, p in [(0, 0), (100, 5), (1000, 15), (10000, 30), (100000, 45), (1000000, 60)]
    ], min_length=1, max_length=20)
    percentage_bands: list[Band] = Field(default_factory=lambda: [
        Band(minimum=m, points=p) for m, p in [(0, 0), (1, 3), (5, 5), (10, 10), (25, 20)]
    ], min_length=1, max_length=20)
    error_points: Points = 10
    warning_points: Points = 3
    ambiguity_points: Points = 10

    @model_validator(mode="after")
    def valid_policy(self):
        if self.dispute_threshold >= self.auto_approve_threshold:
            raise ValueError("Dispute threshold must be below the auto-approval threshold")
        if self.warning_points > self.error_points or self.warning_penalty > self.error_penalty:
            raise ValueError("Warnings cannot weigh more than errors")
        for bands in (self.amount_bands, self.percentage_bands):
            if bands[0].minimum != 0 or bands[0].points != 0:
                raise ValueError("Bands must start at minimum 0 with 0 points")
            for previous, current in zip(bands, bands[1:]):
                if current.minimum <= previous.minimum or current.points < previous.points:
                    raise ValueError("Band minimums must increase and points must not decrease")
        if self.percentage_bands[-1].minimum > 100:
            raise ValueError("Percentage bands cannot exceed 100")
        return self


def default_policy(settings=None) -> ScoringPolicy:
    if settings is None:
        from app.config import get_settings
        settings = get_settings()
    return ScoringPolicy(auto_approve_threshold=settings.auto_approve_threshold,
                         dispute_threshold=settings.dispute_threshold)


def unique_findings(findings: list[dict]) -> list[dict]:
    """One finding per code, or per line and code on bills with many lines; the latest wins."""
    return list({(f.get("line"), f["code"]): f for f in findings}.values())


def confidence_score(findings: list[dict], policy: ScoringPolicy, ambiguous: bool = False) -> float:
    score = max(0.0, 1 - sum(policy.error_penalty if f["severity"] == "error" else
                            policy.warning_penalty if f["severity"] == "warn" else 0
                            for f in unique_findings(findings)))
    return round(max(0.0, score - (policy.ambiguity_penalty if ambiguous else 0)), 3)


def route_decision(findings: list[dict], confidence: float, policy: ScoringPolicy) -> str:
    errors = {f["code"] for f in unique_findings(findings) if f["severity"] == "error"}
    if "DUPLICATE_BILL" in errors:
        return "reject"
    if confidence >= policy.auto_approve_threshold and not errors:
        return "auto_approve"
    if "WEIGHT_MISMATCH" in errors:
        return "dispute"
    if "UNKNOWN_CARRIER" in errors:
        # The other errors follow from having no record to compare with, which is our gap, not the carrier's.
        return "flag"
    return "dispute" if confidence <= policy.dispute_threshold else "flag"


def judge(findings: list[dict], policy: ScoringPolicy, ambiguous: bool = False,
          lines: dict[int, bool] | None = None) -> tuple[float, str]:
    """(confidence, decision) for a bill; ``lines`` maps line numbers to contract ambiguity.

    A bill with many lines is as safe as its weakest line, so its length alone
    changes nothing. Lines that disagree go to a person, who can pay the good ones.
    """
    if not lines:
        confidence = confidence_score(findings, policy, ambiguous)
        return confidence, route_decision(findings, confidence, policy)
    whole_bill = [f for f in findings if f.get("line") is None]
    own: dict[int, list[dict]] = {number: [] for number in lines}
    for finding in findings:
        if finding.get("line") in own:
            own[finding["line"]].append(finding)
    results = [judge(whole_bill + own[number], policy, unclear) for number, unclear in lines.items()]
    decisions = {decision for _, decision in results}
    decision = "reject" if "reject" in decisions else decisions.pop() if len(decisions) == 1 else "flag"
    return min(confidence for confidence, _ in results), decision


def _positive(value) -> float:
    try:
        number = float(value or 0)
        return max(0.0, number) if math.isfinite(number) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _band_points(value: float, bands: list[Band]) -> int:
    return next(b.points for b in reversed(bands) if value >= b.minimum)


def assess_risk(bill: dict, findings: list[dict], ambiguous: bool, policy: ScoringPolicy) -> dict:
    findings = unique_findings(findings)
    errors: dict[str, list[dict]] = {}
    for finding in findings:
        if finding["severity"] == "error":
            errors.setdefault(finding["code"], []).append(finding.get("detail") or {})
    warnings = any(f["severity"] == "warn" for f in findings)
    total = _positive(bill.get("total_amount"))
    # Independent charged components only: RATE_MISMATCH overlaps base charge.
    components = {code: round(sum(_positive(detail.get("overcharge")) for detail in errors[code]), 2)
                  for code in ("BASE_CHARGE_MISMATCH", "FSC_MISMATCH", "EXTRA_CHARGE_MISMATCH", "GST_MISMATCH") if code in errors}
    if "TOTAL_INCONSISTENT" in errors:
        components["TOTAL_INCONSISTENT"] = round(_positive(errors["TOTAL_INCONSISTENT"][0].get("difference")), 2)
    known = round(min(total, sum(components.values())), 2)
    if "DUPLICATE_BILL" in errors:
        known = round(total, 2)
        components = {"DUPLICATE_BILL": known}
    # Null means concerns exist but no monetary overcharge has been quantified.
    amount = known if known > 0 or not (errors or warnings or ambiguous) else None
    percentage = known / total * 100 if total else 0.0
    contributions = [
        {"factor": "Identified overcharge (INR)", "value": amount,
         "points": _band_points(known, policy.amount_bands)},
        {"factor": "Overcharge as % of invoice", "value": round(percentage, 4) if amount is not None else None,
         "points": _band_points(percentage, policy.percentage_bands)},
        {"factor": "Highest finding severity", "value": "error" if errors else "warn" if warnings else "ok",
         "points": policy.error_points if errors else policy.warning_points if warnings else 0},
        {"factor": "Unresolved contract ambiguity", "value": ambiguous,
         "points": policy.ambiguity_points if ambiguous else 0},
    ]
    return {"score": min(100, sum(c["points"] for c in contributions)), "currency": "INR",
            "identified_overcharge": amount, "overcharge_percentage": round(percentage, 4) if amount is not None else None,
            "components": components, "contributions": contributions,
            "method": "review-priority-v1"}
