"""What is payable on a bill. Every rupee must land in exactly one place."""

from __future__ import annotations

import random

import pytest

from app.agent import rules
from app.agent.scoring import ScoringPolicy, judge
from app.agent.settlement import PLACES, gst_terms, settle_bill, settle_line

CONTRACT = {
    "id": "CC-1", "status": "active", "effective_date": "2026-04-01", "expiry_date": "2027-03-31",
    "matched_rate_row": {"lane": "DEL-BOM", "rate_per_kg": 12.0, "fuel_surcharge_percent": 10, "gst_percent": 18},
    "extra_charges": [{"type": "pickup", "amount": 150, "always": False}, {"type": "docket", "amount": 50, "always": True}],
}


def line(number=1, weight=1000, base=12000, fuel=1200, **fields) -> dict:
    return {"line_number": number, "bill_date": "2026-10-10", "lane": "DEL-BOM", "billed_weight_kg": weight,
            "billing_unit": "kg", "base_charge": base, "fuel_surcharge": fuel, "extra_charges": None, **fields}


def weight_error(bill, delivered, prior=0.0, earlier=()):
    found = rules.check_weight_vs_bol(bill, [{"actual_weight_kg": delivered}], prior, list(earlier))
    return [{"code": found.code, "severity": found.severity, "message": found.message, "detail": found.detail}]


def bill_of(lines, gst=None, extra_total=0.0) -> dict:
    taxable = sum(item["base_charge"] + item["fuel_surcharge"] + sum(e["amount"] for e in item["extra_charges"] or [])
                  for item in lines)
    gst = round(taxable * 0.18, 2) if gst is None else gst
    return {"bill_date": "2026-10-10", "gst_amount": gst, "total_amount": round(taxable + gst + extra_total, 2),
            "base_charge": sum(i["base_charge"] for i in lines), "fuel_surcharge": sum(i["fuel_surcharge"] for i in lines),
            "extra_charges": [e for i in lines for e in i["extra_charges"] or []]}


def amounts(result) -> tuple:
    return tuple(result[place] for place in PLACES)


@pytest.mark.parametrize("item,outcome,expected", [
    (line(), "pay", (13200, 0, 0, 0)),
    (line(base=13000, fuel=1300), "pay_agreed", (13200, 1100, 0, 0)),                      # fuel follows the agreed base
    (line(base=11000, fuel=1100), "pay", (12100, 0, 0, 0)),                                # billed less than agreed
    (line(fuel=1500), "pay_agreed", (13200, 300, 0, 0)),
    (line(extra_charges=[{"type": "docket", "amount": 50}]), "pay", (13250, 0, 0, 0)),
    (line(extra_charges=[{"type": "toll", "amount": 400}]), "pay_agreed", (13200, 400, 0, 0)),
    (line(extra_charges=[{"type": "pickup", "amount": 150}]), "cannot_verify", (13200, 0, 0, 150)),
])
def test_one_line(item, outcome, expected):
    result = settle_line(item, CONTRACT, [])
    assert (result["outcome"], amounts(result)) == (outcome, expected)


def test_a_missing_record_is_named():
    pickup = settle_line(line(extra_charges=[{"type": "pickup", "amount": 150}]), CONTRACT, [])["charges"][-1]
    assert pickup["missing"] == "Shipment record of the pickup service"
    assert {c["missing"] for c in settle_line(line(), None, [])["charges"]} == {"Contract for the lane"}
    lapsed = settle_line(line(bill_date="2027-06-01"), CONTRACT, [])
    assert lapsed["outcome"] == "cannot_verify" and "Contract valid" in lapsed["charges"][0]["missing"]
    no_slab = settle_line(line(), {**CONTRACT, "matched_rate_row": None}, [])
    assert no_slab["charges"][0]["missing"] == "Agreed rate for this weight"


def test_only_the_delivered_weight_is_payable():
    result = settle_line(line(), CONTRACT, weight_error(line(), 800))
    assert (result["outcome"], amounts(result)) == ("pay_agreed", (10560, 2640, 0, 0))
    again = settle_line(line(), CONTRACT, weight_error(line(), 1000, prior=1000, earlier=["FB-1"]))
    assert (again["outcome"], amounts(again)) == ("hold", (0, 0, 13200, 0))
    assert "FB-1" in again["charges"][0]["reason"]


def test_one_wrong_line_does_not_block_the_rest_and_gst_follows():
    lines = [line(1), line(2, base=13000, fuel=1300)]
    settled = settle_bill(bill_of(lines), [settle_line(item, CONTRACT, []) for item in lines], {"gst_percent": 18})
    assert amounts(settled) == (31152, 1298, 0, 0)  # 26,400 and 1,100, each with 18% GST
    assert settled["lines_payable"] == 1


@pytest.mark.parametrize("gst,terms,place", [(1584, None, "unverified"), (2640, {"gst_percent": 18}, "disputed")])
def test_wrong_gst(gst, terms, place):  # 12% ended; 20% is more than the agreed 18%
    settled = settle_bill(bill_of([line()], gst=gst), [settle_line(line(), CONTRACT, [])], terms)
    assert settled[place] == (gst if terms is None else 264)


@pytest.mark.parametrize("off,expected", [(500, (15576, 500, 0, 0)), (0.4, (15576.4, 0, 0, 0)), (-0.4, (15575.6, 0, 0, 0)),
                                          (-500, (15076, 0, 0, 0))])
def test_a_total_that_does_not_add_up(off, expected):
    settled = settle_bill(bill_of([line()], extra_total=off), [settle_line(line(), CONTRACT, [])], {"gst_percent": 18})
    assert amounts(settled) == expected


def test_every_rupee_has_one_place_on_any_bill():
    rng = random.Random(7)
    for _ in range(3000):
        lines, results = [], []
        for number in range(1, rng.randint(2, 12)):
            item = line(number, weight=rng.choice([1, 40.5, 1000]), base=round(rng.uniform(0, 20000), 2),
                        fuel=round(rng.uniform(0, 2000), 2),
                        extra_charges=[{"type": rng.choice(["pickup", "toll", "docket"]), "amount": round(rng.uniform(1, 900), 2)}])
            lines.append(item)
            findings = weight_error(item, rng.choice([1, 500, 1000]), rng.choice([0, 400, 1000])) if rng.random() < .5 else []
            results.append(settle_line(item, rng.choice([CONTRACT, CONTRACT, None]), findings))
            charged = item["base_charge"] + item["fuel_surcharge"] + item["extra_charges"][0]["amount"]
            assert sum(amounts(results[-1])) == pytest.approx(charged, abs=0.001)
        bill = bill_of(lines, extra_total=rng.choice([0, 0, 0.6, -0.6, 90, -90]))
        settled = settle_bill(bill, results, rng.choice([None, {"gst_percent": 18}, {"gst_percent": 5}]))
        assert min(amounts(settled)) >= 0
        assert sum(amounts(settled)) == pytest.approx(bill["total_amount"], abs=0.001)


def test_gst_terms_weigh_different_rates():
    other = {**CONTRACT, "matched_rate_row": {**CONTRACT["matched_rate_row"], "gst_percent": 5}}
    assert gst_terms([CONTRACT, CONTRACT], [line(), line(2)]) == {"gst_percent": 18}
    assert gst_terms([CONTRACT, other], [line(), line(2)]) == {"gst_percent": pytest.approx(11.5)}
    assert gst_terms([CONTRACT, None], [line(), line(2)]) is None


def test_a_long_bill_is_as_safe_as_its_weakest_line():
    policy, note = ScoringPolicy(), {"severity": "warn", "message": "", "detail": {}}
    everywhere = [{**note, "code": "NO_BOL", "line": n} for n in range(1, 41)]
    lines = {n: False for n in range(1, 41)}
    assert judge(everywhere, policy, lines=lines) == (0.92, "auto_approve")  # forty lines, one warning each
    error = {"severity": "error", "message": "", "detail": {}}
    assert judge([{**error, "code": "WEIGHT_MISMATCH", "line": 3}], policy, lines=lines)[1] == "flag"
    assert judge([{**error, "code": "WEIGHT_MISMATCH", "line": n} for n in lines], policy, lines=lines)[1] == "dispute"
    assert judge([{**error, "code": "DUPLICATE_BILL"}], policy, lines=lines)[1] == "reject"
