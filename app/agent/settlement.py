"""
What to pay on a bill, line by line and charge by charge.

The rules say what is wrong; this module says what each rupee is worth. Every
billed amount lands in exactly one place:

* payable: agreed and supported by our records.
* disputed: more than was agreed.
* held: not payable on this bill (already billed, or another carrier's trip).
* unverified: a record we need is missing; the charge says which one.

The four always add up to the bill's total. A line is settled before GST; GST
follows the taxable amounts it was charged on.
"""

from __future__ import annotations

from app.agent import rules
from app.config import get_settings

settings = get_settings()

PLACES = ("payable", "disputed", "held", "unverified")


def _charge(kind: str, billed: float, place: str, reason: str | None = None, missing: str | None = None) -> dict:
    return {"type": kind, "billed": billed, **{p: billed if p == place else 0.0 for p in PLACES},
            "reason": reason, "missing": missing}


def _agreed_charge(kind: str, billed: float, agreed: float, tolerance: float, reason: str,
                   excess_to: str = "disputed", missing: str | None = None) -> dict:
    """Payable up to the agreed amount; rounding differences are paid."""
    excess = round(billed - agreed, 2)
    if excess <= tolerance:
        return _charge(kind, billed, "payable")
    return {**_charge(kind, billed, "payable", reason, missing), "payable": round(billed - excess, 2), excess_to: excess}


def _billed(line: dict) -> list[tuple[str, float]]:
    charges = [("base", rules.as_number(line.get("base_charge")) or 0.0), ("fuel", rules.as_number(line.get("fuel_surcharge")) or 0.0)]
    extras: dict[str, float] = {}
    for extra in line.get("extra_charges") or []:
        extras[extra["type"]] = round(extras.get(extra["type"], 0.0) + float(extra["amount"]), 2)
    return [(kind, round(amount, 2)) for kind, amount in [*charges, *extras.items()] if amount or kind == "base"]


def _whole_line(line: dict, errors: dict[str, dict], contract: dict | None) -> tuple[str, str, str | None] | None:
    """(place, reason, missing record) when one fact settles every charge on the line."""
    weight = errors.get("WEIGHT_MISMATCH") or {}
    if "DUPLICATE_BILL" in errors:
        return "held", errors["DUPLICATE_BILL"]["message"], None
    if (weight.get("detail") or {}).get("already_billed"):
        return "held", weight["message"], None
    for code in ("LR_ALREADY_BILLED", "SHIPMENT_CARRIER_MISMATCH"):
        if code in errors:
            return "held", errors[code]["message"], None
    if "UNKNOWN_CARRIER" in errors:
        return "unverified", errors["UNKNOWN_CARRIER"]["message"], "Transporter record"
    if "INVALID_BILL_DATE" in errors:
        return "unverified", errors["INVALID_BILL_DATE"]["message"], "Valid bill date"
    if contract is None:
        return "unverified", "No contract covers this carrier and lane", "Contract for the lane"
    active = rules.check_contract_active(contract, line.get("bill_date"))
    if active.severity == "error":
        return "unverified", active.message, "Contract valid on the bill date"
    row = contract.get("matched_rate_row", {})
    if row is None or "MIN_WEIGHT_NOT_MET" in errors or rules.expected_base_charge(line, row)[0] is None:
        reason = next((errors[c]["message"] for c in ("NO_RATE_FOR_WEIGHT", "MIN_WEIGHT_NOT_MET") if c in errors),
                      "The contract has no rate for this load")
        return "unverified", reason, "Agreed rate for this weight"
    if weight and not weight["detail"].get("remaining"):
        return "unverified", weight["message"], "Delivered weight"
    return None


def settle_line(line: dict, contract: dict | None, findings: list[dict],
                shipment: dict | None = None, prior_extra_charges: dict[str, float] | None = None) -> dict:
    """``line`` is the bill with this line's fields; ``findings`` are the line's and the whole bill's."""
    errors = {f["code"]: f for f in findings if f.get("severity") == "error"}
    billed = _billed(line)
    whole = _whole_line(line, errors, contract)
    if whole:
        place, reason, missing = whole
        charges = [_charge(kind, amount, place, reason, missing) for kind, amount in billed]
    else:
        charges = _agreed_charges(line, billed, contract, errors.get("WEIGHT_MISMATCH"), shipment, prior_extra_charges)
    totals = {place: round(sum(c[place] for c in charges), 2) for place in PLACES}
    outcome = ("hold" if totals["held"] else "cannot_verify" if totals["unverified"]
               else "pay_agreed" if totals["disputed"] else "pay")
    return {"line_number": line.get("line_number") or 1, "contract_id": contract["id"] if contract else None,
            "outcome": outcome, **totals, "charges": charges}


def _agreed_charges(line: dict, billed: list[tuple[str, float]], contract: dict, weight: dict | None,
                    shipment: dict | None, prior_extra_charges: dict[str, float] | None) -> list[dict]:
    row = contract["matched_rate_row"]
    if weight:  # only the weight still unbilled is payable
        line = {**line, "billed_weight_kg": weight["detail"]["remaining"]}
    agreed_base = round(rules.expected_base_charge(line, row)[0], 2)
    extras = {kind: (payable, reason, missing) for kind, _, payable, reason, missing in
              rules.agreed_extras(line, contract, shipment, prior_extra_charges)}
    charges, payable_base = [], 0.0
    for kind, amount in billed:
        if kind == "base":
            reason = f"Agreed ₹{agreed_base:,.2f}" + (f" for {line['billed_weight_kg']:g} kg" if weight else "")
            charge = _agreed_charge(kind, amount, agreed_base, rules.charge_tolerance(agreed_base), reason)
            payable_base = charge["payable"]
        elif kind == "fuel":
            percent, _ = rules.fuel_percent(row, line.get("bill_date"))
            agreed = round(payable_base * percent / 100, 2)
            charge = _agreed_charge(kind, amount, agreed, settings.charge_abs_tolerance,
                                    f"Agreed {percent:g}% of the payable base charge is ₹{agreed:,.2f}")
        else:
            payable, reason, missing = extras[kind]
            charge = _agreed_charge(kind, amount, payable, settings.charge_abs_tolerance, reason[:1].upper() + reason[1:],
                                    "unverified" if missing else "disputed", missing)
        charges.append(charge)
    return charges


def gst_terms(contracts: list[dict | None], lines: list[dict]) -> dict | None:
    """The GST percent to check the bill against: its contracts' rate, weighted when they differ.

    None when a line has no priced contract, so only rates in force can be checked.
    """
    rows = [(contract or {}).get("matched_rate_row") for contract in contracts]
    if any(row is None for row in rows):
        return None
    percents = [rules.as_number(row.get("gst_percent")) for row in rows]
    if len(set(percents)) == 1:
        return {"gst_percent": percents[0]}
    taxable = [sum(amount for _, amount in _billed(line)) for line in lines]
    if None in percents or not sum(taxable) or set(percents) & set(rules.ENDED_GST_RATES_PERCENT):
        return None
    return {"gst_percent": sum(p * t for p, t in zip(percents, taxable)) / sum(taxable)}


def _share(amount: float, by: dict[str, float]) -> dict[str, float]:
    """Split an amount in proportion, the rounding going to the largest part."""
    whole = sum(by.values())
    parts = {place: round(amount * value / whole, 2) for place, value in by.items()}
    largest = max(by, key=by.get)
    parts[largest] = round(parts[largest] + amount - sum(parts.values()), 2)
    return parts


def _settle_gst(bill: dict, taxable: dict[str, float], terms: dict | None) -> dict:
    gst = round(rules.as_number(bill.get("gst_amount")) or 0.0, 2)
    finding = rules.check_gst(bill, terms)
    if finding.severity == "error" and "expected_gst" not in finding.detail:
        return _charge("gst", gst, "unverified", finding.message, "Valid GST rate")
    if gst and not sum(taxable.values()):
        return _charge("gst", gst, "unverified", finding.message, "Taxable charges")
    excess = finding.detail.get("overcharge", 0.0) if finding.severity == "error" else 0.0
    parts = _share(round(gst - excess, 2), taxable) if gst else {}
    charge = {**_charge("gst", gst, "", finding.message if excess else None), **parts}
    charge["disputed"] = round(charge["disputed"] + excess, 2)
    return charge


def settle_bill(bill: dict, lines: list[dict], terms: dict | None) -> dict:
    """The bill's amounts from its settled lines, GST, and any part of the total nothing explains."""
    taxable = {place: round(sum(line[place] for line in lines), 2) for place in PLACES}
    charges = [_settle_gst(bill, taxable, terms)]
    totals = {place: round(taxable[place] + charges[0][place], 2) for place in PLACES}
    total = round(rules.as_number(bill.get("total_amount")) or 0.0, 2)
    difference = round(total - sum(totals.values()), 2)
    if difference > settings.total_abs_tolerance:
        charges.append(_charge("difference", difference, "disputed", "The total is more than the charges add up to"))
        totals["disputed"] = round(totals["disputed"] + difference, 2)
    elif abs(difference) <= settings.total_abs_tolerance:  # rounded to the rupee: it follows the money
        largest = max(totals, key=totals.get)
        totals[largest] = round(totals[largest] + difference, 2)
    else:  # never pay more than the bill asks for
        for place in ("disputed", "unverified", "held", "payable"):
            taken = min(totals[place], -difference)
            totals[place] = round(totals[place] - taken, 2)
            difference = round(difference + taken, 2)
    return {**totals, "charges": charges, "lines": lines, "lines_payable": sum(line["outcome"] == "pay" for line in lines)}


def summary(settlement: dict) -> str:
    """One sentence for a bill with many lines."""
    lines = settlement["lines"]
    total = sum(settlement[place] for place in PLACES)
    return (f"{settlement['lines_payable']} of {len(lines)} lines are payable as billed; "
            f"₹{settlement['payable']:,.2f} of ₹{total:,.2f} is payable")
