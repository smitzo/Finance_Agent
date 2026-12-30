"""Regression tests for the audit defects found by the realistic-data run."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agent import agent as agent_module
from app.agent import llm_service
from app.agent.rules import (
    check_base_charge,
    check_bill_date,
    check_contract_active,
    check_gst,
    check_rate,
    check_total_amount,
    check_weight_vs_bol,
    normalize_bill_number,
    parse_bill_date,
)
from app.api.routes import FreightBillIn

RATE_ROW = {"lane": "DEL-BOM", "rate_per_kg": 12.5, "min_charge": 5000.0, "fuel_surcharge_percent": 8}
FTL_ROW = {
    "lane": "BOM-AHM", "unit": "FTL", "rate_per_unit": 42000.0, "unit_capacity_kg": 9000,
    "alternate_rate_per_kg": 6.0, "min_charge": 42000.0, "fuel_surcharge_percent": 6,
}
CONTRACT = {"id": "C1", "status": "active", "effective_date": "2025-04-01", "expiry_date": "2025-09-30"}


# Dates

@pytest.mark.parametrize("raw, iso", [
    ("2025-10-15", "2025-10-15"),
    ("15/10/2025", "2025-10-15"),
    ("15-10-2025", "2025-10-15"),
])
def test_ingestion_normalizes_supported_date_formats(raw, iso):
    bill = FreightBillIn(carrier_name="X", bill_number="1", bill_date=raw, lane="DEL-BOM",
                         billed_weight_kg=1, base_charge=1, fuel_surcharge=0, gst_amount=0, total_amount=1)
    assert bill.bill_date == iso


@pytest.mark.parametrize("raw", ["October 15", "2025/15/10", "31/02/2025"])
def test_ingestion_rejects_unparseable_dates(raw):
    with pytest.raises(ValueError):
        FreightBillIn(carrier_name="X", bill_number="1", bill_date=raw, lane="DEL-BOM",
                      billed_weight_kg=1, base_charge=1, fuel_surcharge=0, gst_amount=0, total_amount=1)


def test_unparseable_stored_date_cannot_pass_contract_checks():
    assert check_contract_active(CONTRACT, "garbage").code == "INVALID_BILL_DATE"
    assert check_bill_date("garbage").severity == "error"


def test_indian_date_format_is_checked_against_expiry():
    assert check_contract_active(CONTRACT, "15/10/2025").code == "CONTRACT_DATE_LAPSED"
    assert parse_bill_date("01/04/2025").isoformat() == "2025-04-01"


# Totals and charges

def test_total_must_add_up_to_the_rupee():
    ok = {"base_charge": 100000, "fuel_surcharge": 8000, "gst_amount": 12960, "total_amount": 120961}
    padded = {**ok, "total_amount": 120960 + 1800}
    assert check_total_amount(ok).severity == "ok"
    assert check_total_amount(padded).code == "TOTAL_INCONSISTENT"


def test_base_charge_overcharge_is_error_and_undercharge_is_warning():
    over = check_base_charge({"billed_weight_kg": 1000, "base_charge": 12700}, RATE_ROW)
    under = check_base_charge({"billed_weight_kg": 1000, "base_charge": 12300}, RATE_ROW)
    exact = check_base_charge({"billed_weight_kg": 1000, "base_charge": 12500}, RATE_ROW)
    assert (over.severity, under.severity, exact.severity) == ("error", "warn", "ok")


def test_minimum_charge_applies():
    assert check_base_charge({"billed_weight_kg": 100, "base_charge": 5000}, RATE_ROW).severity == "ok"


def test_rate_undercharge_is_not_an_error():
    assert check_rate({"rate_per_kg": 11.0}, RATE_ROW, "2025-05-01").severity == "warn"


# GST

def test_gst_follows_contract_rate_when_present():
    row = {**RATE_ROW, "gst_percent": 5}
    bill = {"base_charge": 10000, "fuel_surcharge": 800, "gst_amount": 1944}  # 18%
    finding = check_gst(bill, row)
    assert (finding.code, finding.severity) == ("GST_MISMATCH", "error")
    assert check_gst({**bill, "gst_amount": 540}, row).severity == "ok"


def test_gst_rounded_to_the_rupee_plus_one_is_tolerated():
    row = {**RATE_ROW, "gst_percent": 18}
    bill = {"base_charge": 10003, "fuel_surcharge": 800, "gst_amount": 1946}  # 1944.54 rounds to 1945; +1 rupee
    assert check_gst(bill, row).severity == "ok"
    assert check_gst({**bill, "gst_amount": 1949}, row).severity == "error"


@pytest.mark.parametrize("contracted", [None, 12])
def test_twelve_percent_gst_is_valid_only_before_it_ended(contracted):
    row = {**RATE_ROW, "gst_percent": contracted}
    bill = {"base_charge": 10000, "fuel_surcharge": 800, "gst_amount": 1296}
    assert check_gst({**bill, "bill_date": "2025-09-21"}, row).code == "GST_MATCH"
    for bill_date in ("2025-09-22", "2026-12-29", None):
        finding = check_gst({**bill, "bill_date": bill_date}, row)
        assert (finding.code, finding.severity) == ("GST_MISMATCH", "error")
        assert "12% GST ended on 22 Sep 2025" in finding.message


def test_outdated_contract_gst_does_not_make_a_valid_bill_an_overcharge():
    row = {**RATE_ROW, "gst_percent": 12}
    bill = {"base_charge": 10000, "fuel_surcharge": 800, "gst_amount": 1944}  # 18%
    finding = check_gst({**bill, "bill_date": "2025-09-22"}, row)
    assert (finding.code, finding.severity) == ("GST_CONTRACT_RATE_ENDED", "warn")
    assert "overcharge" not in finding.detail
    before = check_gst({**bill, "bill_date": "2025-09-21"}, row)
    assert (before.code, before.detail["overcharge"]) == ("GST_MISMATCH", 648)


def test_gst_must_be_a_valid_slab_without_contract_rate():
    bill = {"base_charge": 100000, "fuel_surcharge": 8000, "gst_amount": 54000}
    assert check_gst(bill, None).code == "GST_MISMATCH"
    assert check_gst({**bill, "gst_amount": 19440}, None).severity == "ok"  # 18%
    assert check_gst({**bill, "gst_amount": 0}, None).code == "GST_REVERSE_CHARGE"


# Weight

def test_full_rebill_after_partial_is_overbilling():
    f = check_weight_vs_bol({"billed_weight_kg": 1200}, [{"actual_weight_kg": 700}, {"actual_weight_kg": 500}], 700)
    assert (f.code, f.severity) == ("WEIGHT_MISMATCH", "error")


def test_per_drop_billing_matches_a_single_bol():
    f = check_weight_vs_bol({"billed_weight_kg": 700}, [{"actual_weight_kg": 700}, {"actual_weight_kg": 500}], 0)
    assert f.severity == "ok"


def test_chargeable_weight_rounding_is_tolerated():
    assert check_weight_vs_bol({"billed_weight_kg": 1850}, [{"actual_weight_kg": 1843}], 0).severity == "ok"


# FTL

def test_ftl_bill_without_per_kg_rate_does_not_crash():
    bill = {"billed_weight_kg": 8200, "rate_per_kg": None, "billing_unit": "FTL", "base_charge": 42000}
    assert check_rate(bill, FTL_ROW, "2025-05-01").code == "RATE_NOT_APPLICABLE"
    assert check_base_charge(bill, FTL_ROW).severity == "ok"
    assert check_base_charge({**bill, "base_charge": 46000}, FTL_ROW).severity == "error"


# Duplicates

def test_bill_numbers_are_compared_without_punctuation():
    assert normalize_bill_number("KRW/25-26/00123") == normalize_bill_number("krw-25 26-00123")
    assert normalize_bill_number("KRW/25-26/00123") != normalize_bill_number("KRW/25-26/0123")


# Contract selection

def _contract(cid, rate, eff="2025-04-01", exp="2026-03-31", status="active"):
    return {"id": cid, "status": status, "effective_date": eff, "expiry_date": exp,
            "matched_rate_row": {**RATE_ROW, "rate_per_kg": rate}}


def _state(candidates, shipment=None, bill=None):
    bill = bill or {"bill_date": "2025-06-10", "billed_weight_kg": 1000, "rate_per_kg": 15.62,
                    "base_charge": 15620, "fuel_surcharge": 937, "gst_amount": 1987, "total_amount": 18544}
    return {"bill": bill, "bill_id": "FB-T", "all_candidate_contracts": candidates,
            "shipment": shipment, "findings": []}


@pytest.mark.asyncio
async def test_shipment_contract_decides_without_model_or_penalty(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("model must not be called")
    monkeypatch.setattr(llm_service, "resolve_ambiguous_contract", boom)
    result = await agent_module.resolve_ambiguity(_state(
        [_contract("STD", 12.5), _contract("EXP", 15.62)], shipment={"id": "S1", "contract_id": "EXP"}))
    assert result["chosen_contract"]["id"] == "EXP"
    assert result["contract_ambiguous"] is False


@pytest.mark.asyncio
async def test_superseded_contract_is_not_ambiguity():
    result = await agent_module.resolve_ambiguity(_state(
        [_contract("OLD", 11.0, "2024-04-01", "2025-03-31", "expired"), _contract("NEW", 12.5)]))
    assert result["chosen_contract"]["id"] == "NEW"
    assert result["contract_ambiguous"] is False


@pytest.mark.asyncio
async def test_genuine_ambiguity_falls_back_to_lowest_rate_without_model(monkeypatch):
    monkeypatch.setattr(llm_service.settings, "openai_api_key", "", raising=False)
    result = await agent_module.resolve_ambiguity(_state([_contract("STD", 12.5), _contract("EXP", 15.62)]))
    assert result["chosen_contract"]["id"] == "STD"
    assert result["contract_ambiguous"] is True


@pytest.mark.asyncio
async def test_decide_applies_penalty_only_for_genuine_ambiguity():
    findings = [{"code": "A", "severity": "warn", "message": "w", "detail": {}}]
    clear = await agent_module.decide({"bill_id": "B", "findings": findings, "contract_ambiguous": False,
                                       "ambiguity_note": "Only NEW is eligible", "all_candidate_contracts": [1, 2]})
    ambiguous = await agent_module.decide({"bill_id": "B", "findings": findings, "contract_ambiguous": True,
                                           "ambiguity_note": "x", "all_candidate_contracts": [1, 2]})
    assert clear["confidence"] == 0.92
    assert ambiguous["confidence"] == 0.77


# OpenAI adapter

def _fake_client(content, seen):
    async def create(**kwargs):
        seen.append(kwargs)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest.mark.asyncio
async def test_requests_use_parameters_accepted_by_reasoning_models(monkeypatch):
    seen: list[dict] = []
    monkeypatch.setattr(llm_service, "_llm_circuit_open_until_monotonic", 0.0)
    monkeypatch.setattr(llm_service, "_get_llm_client", lambda: ("openai", _fake_client("ACME-CAR-KRW", seen)))
    carriers = [{"id": "ACME-CAR-KRW", "name": "Konkan Roadways Pvt Ltd"}]
    assert await llm_service.normalize_carrier_name("M/s Konkan Road Ways", carriers) == "ACME-CAR-KRW"
    assert "max_tokens" not in seen[0] and "temperature" not in seen[0]
    assert seen[0]["max_completion_tokens"] >= 50


@pytest.mark.asyncio
async def test_unknown_carrier_id_from_model_is_discarded(monkeypatch):
    monkeypatch.setattr(llm_service, "_llm_circuit_open_until_monotonic", 0.0)
    monkeypatch.setattr(llm_service, "_get_llm_client", lambda: ("openai", _fake_client("CAR999", [])))
    assert await llm_service.normalize_carrier_name("Someone", [{"id": "TR-WEST", "name": "A"}]) is None


@pytest.mark.asyncio
async def test_unknown_contract_id_from_model_falls_back(monkeypatch):
    monkeypatch.setattr(llm_service, "_llm_circuit_open_until_monotonic", 0.0)
    monkeypatch.setattr(llm_service, "_get_llm_client",
                        lambda: ("openai", _fake_client('{"chosen_contract_id": "NOPE", "reasoning": "x"}', [])))
    chosen, note = await llm_service.resolve_ambiguous_contract(
        {"bill_date": "2025-06-10"}, [_contract("STD", 12.5), {**_contract("EXP", 15.62), "notes": "Express"}])
    assert chosen["id"] == "STD" and "could not identify" in note


@pytest.mark.asyncio
async def test_contract_prompt_does_not_reveal_billed_rate(monkeypatch):
    seen: list[dict] = []
    monkeypatch.setattr(llm_service, "_llm_circuit_open_until_monotonic", 0.0)
    monkeypatch.setattr(llm_service, "_get_llm_client",
                        lambda: ("openai", _fake_client('{"chosen_contract_id": "EXP", "reasoning": "48h SLA"}', seen)))
    await llm_service.resolve_ambiguous_contract(
        {"bill_date": "2025-06-10", "rate_per_kg": 15.62},
        [_contract("STD", 12.5), {**_contract("EXP", 15.62), "notes": "Express"}])
    prompt = seen[0]["messages"][0]["content"]
    assert "15.62" not in prompt and "rate_per_kg" not in prompt
    assert seen[0]["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_auto_approvals_use_template_explanations(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("no model call for auto approvals")
    monkeypatch.setattr(llm_service, "_call_llm", boom)
    text = await llm_service.generate_explanation("FB-1", [], "auto_approve", 1.0)
    assert "reconcile" in text


def test_exact_carrier_names_resolve_without_the_model(monkeypatch) -> None:
    import asyncio

    from app.agent import llm_service

    async def no_model(*_args, **_kwargs):
        raise AssertionError("model must not be called for an exact name")

    monkeypatch.setattr(llm_service, "_call_llm", no_model)
    known = [{"id": "CAR-NRL", "name": "Nilgiri Roadlines Pvt Ltd"}, {"id": "CAR-KRW", "name": "Konkan Roadways"}]
    for printed in ("Nilgiri Roadlines Pvt Ltd", "M/s. NILGIRI ROADLINES PRIVATE LIMITED", "nilgiri  roadlines"):
        assert asyncio.run(llm_service.normalize_carrier_name(printed, known)) == "CAR-NRL"


def test_ambiguous_exact_names_fall_through_to_the_model(monkeypatch) -> None:
    from app.agent import llm_service

    known = [{"id": "A", "name": "Sharma Transport"}, {"id": "B", "name": "Sharma Transport Pvt Ltd"}]
    assert llm_service.match_carrier_exactly("Sharma Transport", known) is None
    assert llm_service.match_carrier_exactly("Unknown Movers", known) is None


def test_reviewed_bills_are_explained_without_the_model(monkeypatch) -> None:
    import asyncio

    from app.agent import agent as agent_module

    async def no_model(*_args, **_kwargs):
        raise AssertionError("model must not be called after a human decision")

    monkeypatch.setattr(agent_module.llm_service, "generate_explanation", no_model)
    state = {
        "bill_id": "FB-1", "decision": "flag", "confidence": 0.5, "reviewer_decision": "dispute",
        "reviewer_notes": "Rate is above contract.",
        "findings": [{"code": "RATE_MISMATCH", "severity": "error", "message": "Billed 12.6 vs 12.0"}],
    }
    result = asyncio.run(agent_module.finalize(state))
    assert result["decision"] == "dispute"
    assert result["explanation"].startswith("Reviewer disputed the bill: Rate is above contract.")
    assert "Billed 12.6 vs 12.0" in result["explanation"]
