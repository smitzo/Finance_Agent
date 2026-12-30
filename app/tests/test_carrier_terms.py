"""Terms real carrier contracts use: weight slabs, who carried the load, and billing a shipment once."""

import pytest
from pydantic import ValidationError

from app.agent import agent as agent_module
from app.agent import llm_service
from app.agent.rules import (
    check_min_weight,
    check_shipment_carrier,
    check_weight_vs_bol,
    pick_rate_row,
    shipment_weight,
)
from app.api.records_routes import ContractIn
from app.services.graph_service import _highest_rate_rows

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


def test_graph_outlier_check_compares_with_the_highest_slab_rate():
    other = {"lane": "DEL-JAI", "unit": "FTL", "rate_per_unit": 9000}
    assert _highest_rate_rows([*SLABS, other]) == {"DEL-BOM": LIGHT, "DEL-JAI": other}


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
        {"bill_date": "2026-10-10"}, [_candidate("A", [HEAVY], 200), _candidate("B", [HEAVY], 200)], None, 200)
    assert chosen["id"] == "B"
    assert '"shipment_weight_kg": 200' in seen[0] and "100-999.99 kg" in seen[0]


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
