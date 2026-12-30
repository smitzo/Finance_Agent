"""Policy invariants and independent, explainable review prioritization."""
import pytest
from pydantic import ValidationError

from app.agent.scoring import ScoringPolicy, assess_risk, confidence_score, route_decision
from app.agent.agent import decide


def finding(code="BASE_CHARGE_MISMATCH", amount=10, severity="error"):
    return {"code": code, "severity": severity, "message": "Test discrepancy", "detail": {"overcharge": amount}}


@pytest.mark.parametrize("changes", [
    {"error_penalty": -1}, {"warning_penalty": 2}, {"ambiguity_penalty": float("nan")},
    {"auto_approve_threshold": 0.4}, {"dispute_threshold": 0.9},
    {"warning_penalty": 0.5}, {"error_points": 101}, {"error_points": 0.1},
    {"amount_bands": []}, {"amount_bands": [{"minimum": 0, "points": 1}]},
    {"amount_bands": [{"minimum": 0, "points": 0}, {"minimum": 0, "points": 5}]},
    {"amount_bands": [{"minimum": 0, "points": 0}, {"minimum": 100, "points": 10}, {"minimum": 200, "points": 5}]},
    {"percentage_bands": [{"minimum": 0, "points": 0}, {"minimum": 101, "points": 10}]},
    {"unknown_setting": 10},
])
def test_invalid_policies_are_rejected(changes):
    with pytest.raises(ValidationError):
        ScoringPolicy(**changes)


@pytest.mark.parametrize("warnings,errors,ambiguous,expected,decision", [
    (0, 0, False, 1, "auto_approve"), (1, 0, False, .92, "auto_approve"),
    (2, 0, False, .84, "flag"), (0, 1, False, .75, "flag"),
    (0, 3, False, .25, "dispute"), (0, 0, True, .85, "auto_approve"),
    (1, 0, True, .77, "flag"),
])
def test_existing_default_routing(warnings, errors, ambiguous, expected, decision):
    findings = [finding(f"W{i}", severity="warn") for i in range(warnings)] + [finding(f"E{i}") for i in range(errors)]
    policy = ScoringPolicy()
    confidence = confidence_score(findings, policy, ambiguous)
    assert confidence == expected
    assert route_decision(findings, confidence, policy) == decision


def test_small_and_large_overcharges_stay_held_but_priority_differs():
    policy = ScoringPolicy()
    small = [finding(amount=10)]
    large = [finding(amount=1_000_000)]
    assert assess_risk({"total_amount": 10_000_000}, small, False, policy)["score"] == 10
    assert assess_risk({"total_amount": 10_000_000}, large, False, policy)["score"] == 80
    for findings in (small, large):
        assert route_decision(findings, confidence_score(findings, policy), policy) == "flag"


def test_clean_high_value_bill_is_zero_and_unknown_exposure_is_not_zero():
    policy = ScoringPolicy()
    assert assess_risk({"total_amount": 1e7}, [], False, policy)["score"] == 0
    result = assess_risk({"total_amount": 1e7}, [finding("NO_BOL", severity="warn")], False, policy)
    assert result["identified_overcharge"] is None and result["score"] == 3


def test_deduplication_and_independent_components():
    findings = [finding(amount=500), finding("RATE_MISMATCH", 500), finding(amount=100),
                finding("FSC_MISMATCH", 10), finding("GST_MISMATCH", 5),
                {"code": "TOTAL_INCONSISTENT", "severity": "error", "detail": {"difference": 20}}]
    result = assess_risk({"total_amount": 1000}, findings, False, ScoringPolicy())
    assert result["identified_overcharge"] == 135
    assert result["overcharge_percentage"] == 13.5
    assert "RATE_MISMATCH" not in result["components"]


def test_undercharges_do_not_create_positive_exposure():
    result = assess_risk({"total_amount": 100}, [finding(amount=50, severity="warn")], False, ScoringPolicy())
    assert result["identified_overcharge"] is None


def test_duplicate_exposure_is_total_and_score_is_bounded():
    policy = ScoringPolicy(amount_bands=[{"minimum": 0, "points": 0}, {"minimum": 1, "points": 100}])
    result = assess_risk({"total_amount": 100}, [finding("DUPLICATE_BILL"), finding(amount=50)], True, policy)
    assert result["identified_overcharge"] == 100 and result["score"] == 100


@pytest.mark.parametrize("code,expected", [("DUPLICATE_BILL", "reject"), ("UNKNOWN_CARRIER", "flag"),
                                          ("WEIGHT_MISMATCH", "dispute"), ("BASE_CHARGE_MISMATCH", "flag")])
def test_zero_penalties_cannot_bypass_hard_controls(code, expected):
    policy = ScoringPolicy(error_penalty=0, warning_penalty=0, ambiguity_penalty=0)
    findings = [finding(code)]
    assert route_decision(findings, confidence_score(findings, policy), policy) == expected


@pytest.mark.parametrize("also,expected", [
    ([], "flag"), (["NO_CONTRACT", "INVALID_GST", "TOTAL_INCONSISTENT"], "flag"),
    (["WEIGHT_MISMATCH"], "dispute"), (["DUPLICATE_BILL"], "reject"),
])
def test_an_unknown_carrier_goes_to_a_person_unless_another_finding_decides(also, expected):
    findings = [finding(code) for code in ["UNKNOWN_CARRIER", *also]]
    assert route_decision(findings, confidence_score(findings, ScoringPolicy()), ScoringPolicy()) == expected


@pytest.mark.asyncio
async def test_decision_uses_snapshot_and_records_explanation():
    policy = ScoringPolicy(warning_penalty=.2)
    snapshot = {"version": 7, "config": policy.model_dump()}
    result = await decide({"bill_id": "B", "bill": {"total_amount": 100}, "scoring_policy": snapshot,
                           "findings": [finding("NO_BOL", severity="warn")], "contract_ambiguous": False})
    assert result["confidence"] == .8 and result["decision"] == "flag"
    assert result["scoring_policy"] == snapshot
    assert result["risk_assessment"]["contributions"]
    assert result["audit"][0]["scoring_policy"]["version"] == 7
