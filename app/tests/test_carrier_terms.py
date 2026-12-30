"""Terms real carrier contracts use: weight slabs, who carried the load, billing a shipment once,
agreed extra charges and volumetric weight."""

import pytest
from pydantic import ValidationError

from app.agent import agent as agent_module
from app.agent import llm_service
from app.agent.rules import (
    check_against_records,
    check_extra_charges,
    check_gst,
    check_min_weight,
    check_shipment_carrier,
    check_total_amount,
    check_weight_vs_bol,
    pick_rate_row,
    rating_weight,
    shipment_weight,
    volumetric_weight,
)
from app.agent.scoring import ScoringPolicy, assess_risk
from app.api.records_routes import ContractIn

LIGHT = {"lane": "DEL-BOM", "rate_per_kg": 20.0, "min_weight_kg": 0, "max_weight_kg": 99.99}
HEAVY = {"lane": "DEL-BOM", "rate_per_kg": 12.0, "min_weight_kg": 100, "max_weight_kg": 999.99}
BULK = {"lane": "DEL-BOM", "rate_per_kg": 9.0, "min_weight_kg": 2000}
SLABS = [BULK, LIGHT, HEAVY]


# Weight slabs

@pytest.mark.parametrize("weight,expected", [
    (0.4, LIGHT), (99.99, LIGHT), (99.995, LIGHT), (100, HEAVY), (946.5, HEAVY),
    (1500, None),  # between two slabs: nothing was agreed
    (2000, BULK), (50000, BULK),
])
def test_the_slab_covering_the_weight_is_used(weight, expected):
    assert pick_rate_row(SLABS, weight) is expected


def test_slabs_may_be_given_by_starting_weight_only():
    light, heavy = {"rate_per_kg": 20.0}, {"rate_per_kg": 12.0, "min_weight_kg": 100}
    assert pick_rate_row([heavy, light], 99) is light
    assert pick_rate_row([heavy, light], 100) is heavy


def test_a_single_row_below_its_minimum_is_still_reported_as_such():
    row = {"rate_per_kg": 12.0, "min_weight_kg": 1000}
    assert pick_rate_row([row], 600) is row
    assert check_min_weight({"billed_weight_kg": 600}, row, 600).code == "MIN_WEIGHT_NOT_MET"
    assert pick_rate_row([LIGHT], 600) is None


def test_part_deliveries_use_the_whole_shipment_weight():
    bols = [{"actual_weight_kg": 95.48}, {"actual_weight_kg": 80}]
    bill = {"billed_weight_kg": 95.48}
    assert shipment_weight(bill, {"status": "delivered", "total_weight_kg": 200}, bols) == 175.48
    # Only the first part has arrived: it is still part of a 200 kg load.
    assert shipment_weight(bill, {"status": "partially_delivered", "total_weight_kg": 200}, bols[:1]) == 200
    assert shipment_weight(bill, None, []) == 95.48
    assert check_min_weight(bill, HEAVY, 175.48).severity == "ok"


@pytest.mark.parametrize("fields,by_size,expected", [
    ({"billed_weight_kg": 105, "rate_per_kg": 12}, False, []),
    ({"billed_weight_kg": 105.1, "rate_per_kg": 12.1}, False, ["WEIGHT_OVER_BOL", "RATE_OUTLIER"]),
    ({"billed_weight_kg": 140, "rate_per_kg": 12}, True, []),  # may be payable by volume
    ({"billed_weight_kg": 105, "rate_per_kg": 13, "carrier_id": None}, False, []),
    ({"billed_weight_kg": 140, "rate_per_kg": 13, "shipment_reference": None}, False, []),
])
def test_gross_differences_to_our_records(fields, by_size, expected):
    contracts = [{"rate_card": [{"rate_per_kg": 8}, {"rate_per_kg": 10}]}, {"rate_card": [{"unit": "FTL", "rate_per_unit": 9000}]}]
    bill = {"shipment_reference": "S", "carrier_id": "C", **fields}
    assert [f.code for f in check_against_records(bill, [{"actual_weight_kg": 100}], contracts, by_size)] == expected


def _contract(rows, **fields):
    return ContractIn(carrier_id="C", effective_date="2026-04-01", expiry_date="2027-03-31", rate_card=rows, **fields)


def test_a_lane_may_repeat_only_as_separate_slabs():
    assert len(_contract(SLABS).rate_card) == 3
    for rows, problem in (
        ([LIGHT, {**HEAVY, "min_weight_kg": 50}], "overlap"),
        ([LIGHT, {**LIGHT, "rate_per_kg": 5}], "different starting weights"),
        ([{**LIGHT, "min_weight_kg": 200}], "at least min_weight_kg"),
        ([{"lane": "DEL-BOM", "unit": "FTL", "rate_per_unit": 1, "unit_capacity_kg": 1}, HEAVY], "truckload"),
    ):
        with pytest.raises(ValidationError, match=problem):
            _contract(rows)


def _state(candidates, weight, rate, **extra):
    base = round(weight * rate, 2)
    return {
        "bill_id": "FB-T", "findings": [], "all_candidate_contracts": candidates,
        "shipment": {"id": "S", "status": "delivered", "total_weight_kg": weight},
        "bols": [{"actual_weight_kg": weight}],
        "bill": {"bill_date": "2026-10-10", "lane": "DEL-BOM", "billed_weight_kg": weight, "rate_per_kg": rate,
                 "base_charge": base, "fuel_surcharge": 0, "gst_amount": 0, "total_amount": base},
        **extra,
    }


def _candidate(cid, rows, weight):
    return {"id": cid, "status": "active", "effective_date": "2026-04-01", "expiry_date": "2027-03-31",
            "rate_card": rows, "matched_rate_row": pick_rate_row(rows, weight)}


@pytest.mark.asyncio
async def test_light_rate_on_a_heavy_load_is_caught_without_the_model(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("weight is decided by rule")
    monkeypatch.setattr(llm_service, "resolve_ambiguous_contract", boom)
    # The slabs may be one contract, or one contract each.
    for candidates in ([_candidate("CC", SLABS, 946.5)],
                       [_candidate("CC-L", [LIGHT], 946.5), _candidate("CC-H", [HEAVY], 946.5)]):
        result = await agent_module.resolve_ambiguity(_state(candidates, 946.5, 20.0))
        errors = {f["code"] for f in result["findings"] if f["severity"] == "error"}
        assert errors == {"RATE_MISMATCH", "BASE_CHARGE_MISMATCH"}
        good = await agent_module.resolve_ambiguity(_state(candidates, 946.5, 12.0))
        assert not [f for f in good["findings"] if f["severity"] != "ok"]


@pytest.mark.asyncio
async def test_a_weight_without_an_agreed_rate_is_held():
    for candidates in ([_candidate("CC", SLABS, 1500)],
                       [_candidate("CC-L", [LIGHT], 1500), _candidate("CC-H", [HEAVY], 1500)]):
        result = await agent_module.resolve_ambiguity(_state(candidates, 1500, 9.0))
        finding = next(f for f in result["findings"] if f["code"] == "NO_RATE_FOR_WEIGHT")
        assert finding["severity"] == "error" and "100-999.99 kg" in finding["message"]
        assert not any(f["code"].startswith("RATE_") for f in result["findings"])


@pytest.mark.asyncio
async def test_the_model_is_told_the_weight_when_contracts_still_overlap(monkeypatch):
    seen = []

    async def answer(prompt, **_k):
        seen.append(prompt)
        return '{"chosen_contract_id": "B", "reasoning": "express"}'
    monkeypatch.setattr(llm_service, "_call_llm", answer)
    chosen, _ = await llm_service.resolve_ambiguous_contract(
        {"bill_date": "2026-10-10"}, [_candidate("A", [HEAVY], 200), {**_candidate("B", [HEAVY], 200), "notes": "Express"}], None, 200)
    assert chosen["id"] == "B"
    assert '"shipment_weight_kg": 200' in seen[0] and "100-999.99 kg" in seen[0]


@pytest.mark.asyncio
async def test_contracts_that_differ_only_in_price_are_not_left_to_the_model(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("nothing for the model to decide")
    monkeypatch.setattr(llm_service, "_call_llm", boom)
    dear = {**HEAVY, "rate_per_kg": 15.0}
    chosen, note = await llm_service.resolve_ambiguous_contract(
        {"bill_date": "2026-10-10"}, [_candidate("DEAR", [dear], 200), _candidate("FAIR", [HEAVY], 200)], None, 200)
    assert chosen["id"] == "FAIR" and "Only the price separates" in note


# Who carried the load

def test_a_bill_from_another_carrier_is_an_error():
    shipment = {"id": "SHP-1", "carrier_id": "CAR-B", "carrier_name": "Nilgiri Roadlines"}
    assert check_shipment_carrier({"id": "CAR-B", "name": "Nilgiri Roadlines"}, shipment).severity == "ok"
    finding = check_shipment_carrier({"id": "CAR-A", "name": "Konkan Roadways"}, shipment)
    assert (finding.code, finding.severity) == ("SHIPMENT_CARRIER_MISMATCH", "error")
    assert "booked with Nilgiri Roadlines, but Konkan Roadways billed it" in finding.message


# Billing a shipment once

def _weight(billed, delivered, prior=0.0, **extra):
    return check_weight_vs_bol({"billed_weight_kg": billed}, [{"actual_weight_kg": w} for w in delivered], prior, **extra)


@pytest.mark.parametrize("weight", [0.4, 4, 9.9, 60, 5000])
def test_billing_a_shipment_again_is_caught_at_any_weight(weight):
    finding = _weight(weight, [weight], prior=weight, prior_bill_ids=["FB-1"])
    assert (finding.code, finding.severity) == ("WEIGHT_MISMATCH", "error")
    assert "already billed" in finding.message and "FB-1" in finding.message


def test_part_deliveries_billed_in_turn_are_not_repeats():
    assert _weight(1, [99, 1], prior=99).severity == "ok"
    assert _weight(51, [50, 50], prior=51).severity == "ok"  # both parts rounded up a little
    assert _weight(80, [95.48, 80], prior=95.48).severity == "ok"


@pytest.mark.parametrize("delivered,billed,severity", [
    (40, 41, "ok"), (40, 41.01, "error"),        # 1 kg of rounding on a small load
    (85, 86.7, "ok"), (85, 91.5, "error"),       # 2%
    (1843, 1853, "ok"), (1843, 1853.1, "error"),  # at most 10 kg
    (20000, 20100, "ok"), (20000, 20101, "error"),  # 0.5% of a very large load
])
def test_weight_tolerance_follows_the_size_of_the_load(delivered, billed, severity):
    assert _weight(billed, [delivered]).severity == severity


def test_a_repeat_is_caught_from_the_booked_weight_without_a_bol():
    assert _weight(500, [], prior=500, booked_weight=500).severity == "error"
    assert _weight(250, [], prior=250, booked_weight=500).code == "NO_BOL"
    assert _weight(500, [], booked_weight=500).code == "NO_BOL"


# Agreed extra charges

TERMS = {"extra_charges": [{"type": "pickup", "amount": 150, "always": False}, {"type": "docket", "amount": 50, "always": True}]}


def _extras(*charges, used=("pickup",), prior=None):
    bill = {"extra_charges": [{"type": kind, "amount": amount} for kind, amount in charges]}
    return check_extra_charges(bill, TERMS, {"extra_services": list(used)}, prior)


def test_agreed_extras_reconcile_and_their_gst_counts():
    assert _extras(("pickup", 150), ("docket", 50)).severity == "ok"
    assert _extras(("docket", 50), used=()).severity == "ok"  # applies to every shipment
    assert check_extra_charges({"extra_charges": None}, TERMS) is None
    bill = {"bill_date": "2026-10-10", "base_charge": 1000, "fuel_surcharge": 0, "gst_amount": 207, "total_amount": 1357,
            "extra_charges": [{"type": "pickup", "amount": 150}]}
    assert check_gst(bill, {"gst_percent": 18}).severity == "ok"
    assert check_total_amount(bill).severity == "ok"
    assert check_total_amount({**bill, "extra_charges": []}).severity == "error"


@pytest.mark.parametrize("charges,used,prior,overcharge,reason", [
    ([("pickup", 150)], (), None, 150, "does not record this service"),
    ([("pickup", 200)], ("pickup",), None, 50, "above the agreed"),
    ([("pickup", 100), ("pickup", 100)], ("pickup",), None, 50, "above the agreed"),
    ([("pickup", 150)], ("pickup",), {"pickup": 150}, 150, "already billed"),
    ([("detention", 900)], ("detention",), None, 900, "not agreed"),
    ([("other", 75), ("pickup", 150)], ("pickup",), None, 75, "not agreed"),
])
def test_extras_beyond_the_agreement_are_overcharges(charges, used, prior, overcharge, reason):
    finding = _extras(*charges, used=used, prior=prior)
    assert (finding.code, finding.severity) == ("EXTRA_CHARGE_MISMATCH", "error")
    assert finding.detail["overcharge"] == overcharge and reason in finding.message
    risk = assess_risk({"total_amount": 5000}, [{"code": finding.code, "severity": "error", "detail": finding.detail}],
                       False, ScoringPolicy())
    assert risk["identified_overcharge"] == overcharge


# Volumetric weight

VOLUMETRIC = {"volumetric_divisor": 5000}


def test_volumetric_weight_needs_the_contract_and_our_own_volume():
    shipment = {"volume_m3": 0.5, "status": "delivered", "total_weight_kg": 60}
    assert volumetric_weight(shipment, VOLUMETRIC) == 100
    assert volumetric_weight(shipment, {}) is None
    assert volumetric_weight({}, VOLUMETRIC) is None
    bols = [{"actual_weight_kg": 60}]
    assert rating_weight({}, shipment, bols, VOLUMETRIC) == 100
    assert rating_weight({}, shipment, bols, None) == 60
    assert rating_weight({}, {**shipment, "volume_m3": 0.1}, bols, VOLUMETRIC) == 60


def test_weight_may_be_billed_by_size_up_to_the_volumetric_weight():
    assert _weight(100, [60]).severity == "error"
    assert _weight(100, [60], volumetric=100).severity == "ok"
    assert _weight(60, [60], volumetric=100).severity == "ok"
    over = _weight(130, [60], volumetric=100)
    assert over.severity == "error" and "volumetric" in over.message
    again = _weight(100, [60], prior=100, volumetric=100)
    assert again.severity == "error" and "already billed" in again.message
