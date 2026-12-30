"""
Deterministic Validation Rules
================================
All charge, weight, date, rate and tax validations are done here; no model is
involved. Each check returns a structured finding that feeds the confidence
score and the reviewer's evidence.

Policy (see docs/architecture-decisions.md):

* Overcharges beyond a small rounding tolerance are errors; undercharges are
  warnings because they do not leak money but usually signal a wrong rate.
* Totals must add up to the rupee.
* GST follows the contract's ``gst_percent`` when present, otherwise one of the
  GTA/courier rates in force on the bill date. A contract rate that has ended
  is not enforced.
* Weight is compared with the BOL weight not yet claimed by earlier bills.
* The rate slab follows the weight of the whole shipment, not of one bill.
* Extra charges and volumetric weight count only as far as the contract and our
  own shipment record support them, never on the carrier's word.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from app.config import get_settings

settings = get_settings()

# Kept for backward compatibility with callers that imported the constant.
TOLERANCE = 0.02

VALID_GST_RATES_PERCENT = (5.0, 18.0)
# Rates no longer in force, with the first day they stopped applying.
ENDED_GST_RATES_PERCENT = {12.0: date(2025, 9, 22)}
ACCEPTED_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y")


@dataclass
class Finding:
    code: str
    severity: str          # "ok" | "warn" | "error"
    message: str
    detail: dict = field(default_factory=dict)


@dataclass
class ValidationResult:
    findings: list[Finding] = field(default_factory=list)

    @property
    def errors(self):
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self):
        return [f for f in self.findings if f.severity == "warn"]

    @property
    def oks(self):
        return [f for f in self.findings if f.severity == "ok"]

    def add(self, finding: Finding):
        self.findings.append(finding)


# Helpers

def parse_bill_date(value: object) -> date | None:
    """Parse ISO, DD/MM/YYYY or DD-MM-YYYY dates; return None for anything else."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for fmt in ACCEPTED_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def normalize_bill_number(value: str | None) -> str:
    """Compare invoice numbers without case, spaces or punctuation."""
    return "".join(ch for ch in str(value or "").upper() if ch.isalnum())


_LEGAL_WORDS = {"M", "S", "MS", "PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "CO", "COMPANY", "INC", "CORP", "THE"}


def carrier_name_key(name: str | None) -> str:
    """Comparable form of a carrier name: case, punctuation, M/s and legal suffixes ignored."""
    words = re.sub(r"[^A-Z0-9]+", " ", (name or "").upper()).split()
    return " ".join(w for w in words if w not in _LEGAL_WORDS)


def as_number(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _money(value: float) -> float:
    return round(value + 0.0, 2)


def _round_rupee(value: float) -> float:
    return float(math.floor(value + 0.5))


def _rupee_diff(billed: float, expected: float) -> float:
    """Difference to the expected amount, allowing invoices that round to whole rupees."""
    exact = billed - expected
    rounded = billed - _round_rupee(expected)
    return rounded if abs(rounded) < abs(exact) else exact


def charge_tolerance(expected: float) -> float:
    return max(settings.charge_abs_tolerance, expected * settings.charge_pct_tolerance / 100)


def _is_ftl(rate_row: dict) -> bool:
    return str(rate_row.get("unit") or "").upper() == "FTL" or (
        rate_row.get("rate_per_kg") is None and rate_row.get("rate_per_unit") is not None
    )


def _contract_rate_per_kg(rate_row: dict) -> float | None:
    return as_number(rate_row.get("rate_per_kg")) or as_number(rate_row.get("alternate_rate_per_kg"))


# Weight slabs

# Slabs written in whole kilos ("0-99", "100-249") leave fractions between them.
_SLAB_GAP_KG = 1.0


def shipment_weight(bill: dict, shipment: dict | None, bols: list[dict] | None) -> float:
    """The weight that decides the rate slab: the whole shipment, or the bill when no shipment is known.

    Until a shipment is fully delivered, the booked weight counts too, so the
    first part delivery is not priced as a small load.
    """
    delivered = sum(as_number(b.get("actual_weight_kg")) or 0.0 for b in bols or [])
    booked = as_number((shipment or {}).get("total_weight_kg")) or 0.0
    if delivered and (shipment or {}).get("status") == "delivered":
        return round(delivered, 3)
    return round(max(delivered, booked), 3) or as_number(bill.get("billed_weight_kg")) or 0.0


def volumetric_weight(shipment: dict | None, contract: dict | None) -> float | None:
    """Weight by size, when the contract charges it and we recorded the shipment's volume."""
    volume = as_number((shipment or {}).get("volume_m3"))
    divisor = as_number((contract or {}).get("volumetric_divisor"))
    return round(volume * 1_000_000 / divisor, 2) if volume and divisor else None


def rating_weight(bill: dict, shipment: dict | None, bols: list[dict] | None, contract: dict | None) -> float:
    """The weight one contract prices: actual or volumetric, whichever is greater."""
    return max(shipment_weight(bill, shipment, bols), volumetric_weight(shipment, contract) or 0.0)


def _slab_start(row: dict) -> float:
    return as_number(row.get("min_weight_kg")) or 0.0


def pick_rate_row(rows: list[dict], weight: float) -> dict | None:
    """The rate-card row of one lane whose weight range covers the shipment, or None.

    Ranges may be given by minimums alone: the heaviest slab reached applies. A
    lone row is returned below its minimum too, which check_min_weight reports.
    """
    ordered = sorted(rows, key=_slab_start)
    reached = [row for row in ordered if _slab_start(row) <= weight]
    if not reached:
        return ordered[0] if len(ordered) == 1 else None
    row = reached[-1]
    end = as_number(row.get("max_weight_kg"))
    if end is None or weight <= end:
        return row
    following = ordered[len(reached)] if len(reached) < len(ordered) else None
    if following is not None and _slab_start(following) - end <= _SLAB_GAP_KG:
        return row
    return None


def weight_range(row: dict) -> str:
    start, end = _slab_start(row), as_number(row.get("max_weight_kg"))
    return f"{start:g}-{end:g} kg" if end is not None else f"{start:g} kg and above"


def rate_missing_for_weight(contracts: list[dict], lane: str | None, weight: float) -> Finding:
    """No slab on the lane covers the shipment's weight, so no price was agreed."""
    ranges = {c["id"]: [weight_range(r) for r in c.get("rate_card") or [] if r.get("lane") == lane] for c in contracts}
    agreed = "; ".join(f"{cid} covers {', '.join(r)}" for cid, r in ranges.items() if r)
    return Finding(
        code="NO_RATE_FOR_WEIGHT",
        severity="error",
        message=f"No rate is agreed for {weight:g}kg on {lane}" + (f" ({agreed})" if agreed else ""),
        detail={"weight_kg": weight, "lane": lane, "agreed_ranges": ranges},
    )


def check_bill_date(bill_date: object) -> Finding:
    parsed = parse_bill_date(bill_date)
    if parsed is None:
        return Finding(
            code="INVALID_BILL_DATE",
            severity="error",
            message=f"Bill date '{bill_date}' is not a valid date; contract validity cannot be verified",
            detail={"bill_date": bill_date},
        )
    return Finding(code="BILL_DATE_VALID", severity="ok", message=f"Bill date {parsed.isoformat()} is valid")


# Individual checks

def check_duplicate(bill_number: str, carrier_id: str, existing_bill_ids: list[str]) -> Finding:
    if existing_bill_ids:
        return Finding(
            code="DUPLICATE_BILL",
            severity="error",
            message=f"Bill number {bill_number} already exists (IDs: {existing_bill_ids})",
            detail={"existing": existing_bill_ids},
        )
    return Finding(code="NO_DUPLICATE", severity="ok", message="No duplicate found")


def check_carrier_known(carrier_id: str | None, carrier_name: str) -> Finding:
    if not carrier_id:
        return Finding(
            code="UNKNOWN_CARRIER",
            severity="error",
            message=f"Carrier '{carrier_name}' has no record in the system",
        )
    return Finding(code="CARRIER_KNOWN", severity="ok", message=f"Carrier {carrier_id} found")


def check_shipment_carrier(carrier: dict, shipment: dict) -> Finding:
    """The bill must come from the carrier the shipment was booked with."""
    booked = shipment.get("carrier_name") or shipment.get("carrier_id")
    if carrier["id"] == shipment.get("carrier_id"):
        return Finding(code="SHIPMENT_CARRIER_MATCH", severity="ok",
                       message=f"Shipment {shipment['id']} was booked with {booked}")
    return Finding(
        code="SHIPMENT_CARRIER_MISMATCH",
        severity="error",
        message=(f"Shipment {shipment['id']} was booked with {booked}, "
                 f"but {carrier.get('name') or carrier['id']} billed it"),
        detail={"shipment_carrier_id": shipment.get("carrier_id"), "billing_carrier_id": carrier["id"]},
    )


def check_lorry_receipt(lr_number: str, billed_on: list[str]) -> Finding | None:
    """A receipt billed before. Asked only when no shipment record can settle it by weight."""
    if not billed_on:
        return None
    return Finding(
        code="LR_ALREADY_BILLED",
        severity="error",
        message=f"Lorry receipt {lr_number} is already billed on {', '.join(billed_on)}",
        detail={"lr_number": lr_number, "billed_on": billed_on},
    )


def check_contract_active(contract: dict | None, bill_date: str) -> Finding:
    if not contract:
        return Finding(
            code="NO_CONTRACT",
            severity="error",
            message="No matching contract found for carrier + lane",
        )
    bd = parse_bill_date(bill_date)
    if bd is None:
        return Finding(
            code="INVALID_BILL_DATE",
            severity="error",
            message=f"Bill date '{bill_date}' cannot be checked against contract {contract.get('id')}",
            detail={"contract_id": contract.get("id"), "bill_date": bill_date},
        )
    eff = parse_bill_date(contract.get("effective_date", ""))
    exp = parse_bill_date(contract.get("expiry_date", ""))

    if contract.get("status") == "expired":
        return Finding(
            code="CONTRACT_EXPIRED",
            severity="error",
            message=f"Contract {contract['id']} is marked expired",
            detail={"contract_id": contract["id"]},
        )
    if exp and bd > exp:
        return Finding(
            code="CONTRACT_DATE_LAPSED",
            severity="error",
            message=f"Bill date {bd.isoformat()} is after contract expiry {contract['expiry_date']}",
            detail={"contract_id": contract["id"], "expiry": contract["expiry_date"]},
        )
    if eff and bd < eff:
        return Finding(
            code="CONTRACT_NOT_YET_ACTIVE",
            severity="error",
            message=f"Bill date {bd.isoformat()} is before contract effective date {contract['effective_date']}",
            detail={"contract_id": contract["id"]},
        )
    return Finding(
        code="CONTRACT_ACTIVE",
        severity="ok",
        message=f"Contract {contract['id']} is active on bill date",
    )


def check_rate(bill: dict, rate_row: dict, bill_date: str) -> Finding:
    """Compare the billed per-kg rate with the contracted rate."""
    contracted_rate = _contract_rate_per_kg(rate_row)
    billed_rate = as_number(bill.get("rate_per_kg"))

    if billed_rate is None:
        if _is_ftl(rate_row):
            return Finding(
                code="RATE_NOT_APPLICABLE",
                severity="ok",
                message="Flat truckload billing; the truck price is verified by the base-charge check",
            )
        return Finding(
            code="RATE_NOT_STATED",
            severity="warn",
            message="Bill does not state a per-kg rate; only the base charge can be verified",
        )
    if contracted_rate is None:
        return Finding(
            code="RATE_UNKNOWN",
            severity="warn",
            message="Contract has no per-kg rate for this lane (FTL contract without alternate rate)",
        )

    pct = ((billed_rate - contracted_rate) / contracted_rate) * 100
    if abs(pct) <= settings.rate_overcharge_tolerance_pct or (pct < 0 and abs(pct) <= 2):
        return Finding(
            code="RATE_MATCH",
            severity="ok",
            message=f"Rate ₹{billed_rate}/kg matches contracted ₹{contracted_rate}/kg",
        )
    over = pct > 0
    return Finding(
        code="RATE_MISMATCH",
        severity="error" if over else "warn",
        message=(
            f"Billed ₹{billed_rate}/kg vs contracted ₹{contracted_rate}/kg ({pct:+.2f}%)"
            + ("" if over else " — carrier under-billed")
        ),
        detail={"billed": billed_rate, "contracted": contracted_rate, "pct_diff": round(pct, 2)},
    )


def check_min_weight(bill: dict, rate_row: dict, weight: float | None = None) -> Finding:
    """Validate rate-card minimum weight eligibility when provided.

    ``weight`` is the shipment's weight; without it the billed weight is used.
    """
    min_weight = as_number(rate_row.get("min_weight_kg"))
    if min_weight is None:
        return Finding(
            code="MIN_WEIGHT_NOT_APPLICABLE",
            severity="ok",
            message="No minimum weight constraint on selected rate row",
        )

    billed_weight = as_number(bill.get("billed_weight_kg")) or 0.0
    subject = "Billed weight" if weight is None or weight == billed_weight else "Shipment weight"
    weight = billed_weight if weight is None else weight
    detail = {"billed_weight": billed_weight, "shipment_weight": weight, "min_weight_kg": min_weight}
    if weight >= min_weight:
        return Finding(
            code="MIN_WEIGHT_MET",
            severity="ok",
            message=f"{subject} {weight}kg meets minimum weight {min_weight}kg",
            detail=detail,
        )

    return Finding(
        code="MIN_WEIGHT_NOT_MET",
        severity="error",
        message=f"{subject} {weight}kg is below minimum contract weight {min_weight}kg",
        detail=detail,
    )


def fuel_percent(rate_row: dict, bill_date: str) -> tuple[float, str]:
    revised_on = parse_bill_date(rate_row.get("revised_on")) if rate_row.get("revised_on") else None
    bd = parse_bill_date(bill_date)
    if revised_on and bd and bd >= revised_on:
        pct = rate_row.get("revised_fuel_surcharge_percent", rate_row.get("fuel_surcharge_percent", 0))
        return float(pct or 0), "revised"
    return float(rate_row.get("fuel_surcharge_percent", 0) or 0), "original"


def check_fuel_surcharge(bill: dict, rate_row: dict, bill_date: str) -> Finding:
    """Check fuel surcharge against the revision-aware contracted percentage."""
    base = as_number(bill.get("base_charge")) or 0.0
    billed_fsc = as_number(bill.get("fuel_surcharge")) or 0.0
    fsc_pct, source = fuel_percent(rate_row, bill_date)

    expected_fsc = _money(base * fsc_pct / 100)
    diff = _rupee_diff(billed_fsc, expected_fsc)
    detail = {"billed_fsc": billed_fsc, "expected_fsc": expected_fsc, "pct": fsc_pct, "source": source}
    if abs(diff) <= settings.charge_abs_tolerance:
        return Finding(
            code="FSC_MATCH",
            severity="ok",
            message=f"Fuel surcharge ₹{billed_fsc} matches {fsc_pct}% ({source})",
        )
    if diff > 0:
        return Finding(
            code="FSC_MISMATCH",
            severity="error",
            message=f"Fuel surcharge ₹{billed_fsc} exceeds expected ₹{expected_fsc} ({fsc_pct}% {source})",
            detail={**detail, "overcharge": _money(diff)},
        )
    return Finding(
        code="FSC_MISMATCH",
        severity="warn",
        message=f"Fuel surcharge ₹{billed_fsc} is below expected ₹{expected_fsc} ({fsc_pct}% {source}); a supplementary bill may follow",
        detail=detail,
    )


def expected_base_charge(bill: dict, rate_row: dict) -> tuple[float | None, dict]:
    """Return the contracted base charge for the billed weight, or None when unknown."""
    weight = as_number(bill.get("billed_weight_kg")) or 0.0
    min_charge = as_number(rate_row.get("min_charge")) or 0.0
    billing_unit = str(bill.get("billing_unit") or "kg").upper()
    per_kg = _contract_rate_per_kg(rate_row)
    truck_price = as_number(rate_row.get("rate_per_unit"))

    if truck_price and (billing_unit == "FTL" or per_kg is None):
        capacity = as_number(rate_row.get("unit_capacity_kg"))
        trucks = max(1, math.ceil(weight / capacity)) if capacity and weight else 1
        return max(truck_price * trucks, min_charge), {"basis": "FTL", "trucks": trucks, "truck_price": truck_price}
    if per_kg is None:
        return None, {}
    return max(weight * per_kg, min_charge), {"basis": "per_kg", "weight": weight, "rate": per_kg, "min_charge": min_charge}


def check_base_charge(bill: dict, rate_row: dict) -> Finding:
    """Check base charge = contracted price for the billed weight (respecting minimum charge)."""
    expected, basis = expected_base_charge(bill, rate_row)
    billed = as_number(bill.get("base_charge")) or 0.0
    if expected is None:
        return Finding(
            code="BASE_CHARGE_UNKNOWN",
            severity="warn",
            message="Cannot validate base charge — no contracted rate available",
        )
    expected = _money(expected)
    diff = billed - expected
    detail = {"billed": billed, "expected": expected, **basis}
    if abs(diff) <= charge_tolerance(expected):
        return Finding(
            code="BASE_CHARGE_MATCH",
            severity="ok",
            message=f"Base charge ₹{billed} matches contracted ₹{expected} ({basis.get('basis')})",
        )
    if diff > 0:
        return Finding(
            code="BASE_CHARGE_MISMATCH",
            severity="error",
            message=f"Base charge ₹{billed} exceeds contracted ₹{expected} by ₹{_money(diff)}",
            detail={**detail, "overcharge": _money(diff)},
        )
    return Finding(
        code="BASE_CHARGE_MISMATCH",
        severity="warn",
        message=f"Base charge ₹{billed} is below contracted ₹{expected}",
        detail=detail,
    )


def extra_charges_total(bill: dict) -> float:
    return _money(sum(as_number(extra.get("amount")) or 0.0 for extra in bill.get("extra_charges") or []))


def agreed_extras(
    bill: dict, contract: dict, shipment: dict | None = None, prior_extra_charges: dict[str, float] | None = None,
) -> list[tuple[str, float, float, str, str | None]]:
    """(type, billed, payable, why no more is payable, missing record) for each extra on the bill.

    Each extra is payable up to the agreed amount per shipment, across all its
    bills. Unless the contract says it always applies, the shipment must record
    that the service was used.
    """
    billed: dict[str, float] = {}
    for extra in bill.get("extra_charges") or []:
        billed[extra["type"]] = _money(billed.get(extra["type"], 0.0) + (as_number(extra.get("amount")) or 0.0))
    terms = {term["type"]: term for term in contract.get("extra_charges") or []}
    used = (shipment or {}).get("extra_services") or []
    results = []
    for kind, amount in billed.items():
        term, already = terms.get(kind), _money((prior_extra_charges or {}).get(kind, 0.0))
        agreed = as_number(term.get("amount")) or 0.0 if term else 0.0
        if term is None:
            results.append((kind, amount, 0.0, "not agreed in the contract", None))
        elif not term.get("always") and kind not in used:
            results.append((kind, amount, 0.0, "agreed, but the shipment does not record this service",
                            f"Shipment record of the {kind} service"))
        else:
            reason = f"above the agreed ₹{agreed:g} per shipment" + (f" (₹{already:g} already billed)" if already else "")
            results.append((kind, amount, max(0.0, _money(agreed - already)), reason, None))
    return results


def check_extra_charges(
    bill: dict, contract: dict, shipment: dict | None = None, prior_extra_charges: dict[str, float] | None = None,
) -> Finding | None:
    """Extras beyond the agreement (see ``agreed_extras``). None when the bill has no extra charges."""
    extras = agreed_extras(bill, contract, shipment, prior_extra_charges)
    if not extras:
        return None
    problems, overcharge = [], 0.0
    for kind, amount, payable, reason, _ in extras:
        excess = _money(amount - payable)
        if excess > settings.charge_abs_tolerance:
            overcharge += excess
            problems.append(f"{kind} ₹{amount:g} is {reason}")
    if problems:
        return Finding(
            code="EXTRA_CHARGE_MISMATCH",
            severity="error",
            message=f"Extra charges: {'; '.join(problems)}",
            detail={"billed": {kind: amount for kind, amount, *_ in extras},
                    "agreed": {t["type"]: t.get("amount") for t in contract.get("extra_charges") or []},
                    "services_recorded": (shipment or {}).get("extra_services") or [], "overcharge": _money(overcharge)},
        )
    return Finding(
        code="EXTRA_CHARGES_MATCH",
        severity="ok",
        message=f"Extra charges match the contract: {', '.join(f'{kind} ₹{amount:g}' for kind, amount, *_ in extras)}",
    )


def _gst_rate_ended_on(rate: float | None, bill_date: date | None) -> date | None:
    """The day a GST rate ended, if it no longer applied on the bill date (today's rates when undated)."""
    ended = ENDED_GST_RATES_PERCENT.get(rate) if rate is not None else None
    return ended if ended and (bill_date is None or bill_date >= ended) else None


def check_gst(bill: dict, rate_row: dict | None) -> Finding:
    """Validate GST against the contracted rate or the GTA/courier rates in force on the bill date."""
    taxable = (as_number(bill.get("base_charge")) or 0.0) + (as_number(bill.get("fuel_surcharge")) or 0.0) + extra_charges_total(bill)
    gst = as_number(bill.get("gst_amount")) or 0.0
    if gst == 0:
        return Finding(
            code="GST_REVERSE_CHARGE",
            severity="ok",
            message="No GST charged; treated as reverse charge payable by the recipient",
        )
    if taxable <= 0:
        return Finding(code="GST_UNVERIFIABLE", severity="warn", message="GST charged on a zero taxable value")

    contracted = as_number((rate_row or {}).get("gst_percent"))
    effective_pct = gst / taxable * 100
    bill_date = parse_bill_date(bill.get("bill_date"))
    contract_rate_ended = _gst_rate_ended_on(contracted, bill_date)
    if contracted is not None and not contract_rate_ended:
        expected = _money(taxable * contracted / 100)
        diff = _rupee_diff(gst, expected)
        if abs(diff) <= settings.charge_abs_tolerance:
            return Finding(code="GST_MATCH", severity="ok", message=f"GST ₹{gst} matches contracted {contracted:g}%")
        return Finding(
            code="GST_MISMATCH",
            severity="error" if diff > 0 else "warn",
            message=f"GST ₹{gst} ({effective_pct:.2f}%) differs from contracted {contracted:g}% (₹{expected})",
            detail={"billed_gst": gst, "expected_gst": expected, "contracted_pct": contracted,
                    "effective_pct": round(effective_pct, 2), "overcharge": _money(max(diff, 0))},
        )

    def charged_at(rate: float) -> bool:
        return abs(_rupee_diff(gst, taxable * rate / 100)) <= settings.charge_abs_tolerance

    in_force = [*VALID_GST_RATES_PERCENT,
                *(rate for rate in ENDED_GST_RATES_PERCENT if not _gst_rate_ended_on(rate, bill_date))]
    charged = next((rate for rate in in_force if charged_at(rate)), None)
    if charged is not None and contract_rate_ended:
        return Finding(
            code="GST_CONTRACT_RATE_ENDED",
            severity="warn",
            message=(f"GST ₹{gst} is charged at {charged:g}%, a valid rate, but the contract still says {contracted:g}%, "
                     f"which ended on {contract_rate_ended:%d %b %Y}. Update the contract's GST rate"),
            detail={"billed_gst": gst, "contracted_pct": contracted, "effective_pct": round(effective_pct, 2)},
        )
    if charged is not None:
        return Finding(code="GST_MATCH", severity="ok", message=f"GST ₹{gst} matches the {charged:g}% rate")
    ended_rate = next((rate for rate in ENDED_GST_RATES_PERCENT if charged_at(rate)), None)
    reason = (f"{ended_rate:g}% GST ended on {ENDED_GST_RATES_PERCENT[ended_rate]:%d %b %Y}"
              if ended_rate is not None else "not a valid GST rate")
    return Finding(
        code="GST_MISMATCH",
        severity="error",
        message=f"GST ₹{gst} is {effective_pct:.2f}% of taxable value; {reason}",
        detail={"billed_gst": gst, "taxable_value": _money(taxable), "effective_pct": round(effective_pct, 2)},
    )


def _weight_tolerance(weight: float) -> float:
    """Allowed difference in kg: rounding on small loads, a flat cap on ordinary ones, a share of very large ones."""
    small = max(settings.weight_rounding_tolerance_kg, weight * settings.weight_small_load_tolerance_pct / 100)
    return round(max(min(settings.weight_abs_tolerance_kg, small), weight * settings.weight_pct_tolerance / 100), 3)


def _claimed_twice(billed: float, remaining: float, prior_billed: float) -> bool:
    """Earlier bills already cover most of this bill's weight, however small it is."""
    return prior_billed > 0 and billed - remaining > billed / 2


def _already_billed(billed: float, total: float, basis: str, prior_billed: float, prior_bill_ids: list[str] | None) -> Finding:
    earlier = f" ({', '.join(prior_bill_ids)})" if prior_bill_ids else ""
    remaining = max(0.0, total - prior_billed)
    return Finding(
        code="WEIGHT_MISMATCH",
        severity="error",
        message=(f"Shipment already billed: earlier bills{earlier} claim {prior_billed:g}kg of the {total:g}kg {basis}, "
                 f"and this one bills {billed:g}kg more"),
        detail={"billed_weight": billed, "bol_total": total, "prior_billed": prior_billed, "remaining": remaining,
                "over_by": round(billed - remaining, 2), "prior_bill_ids": prior_bill_ids or [], "already_billed": True},
    )


def check_weight_vs_bol(
    bill: dict,
    bols: list[dict],
    prior_billed_weight: float = 0,
    prior_bill_ids: list[str] | None = None,
    booked_weight: float | None = None,
    volumetric: float | None = None,
) -> Finding:
    """
    Check billed weight against BOL weight not yet claimed by earlier bills.

    A bill may claim the remaining delivered weight or exactly one BOL (per-drop
    billing). Billing more than the unclaimed weight is over-billing. Without a
    BOL the booked weight still shows whether the shipment was billed before.
    ``volumetric`` is the shipment's agreed weight by size: it may be billed
    instead when it is greater.
    """
    finding = _check_weight(bill, bols, prior_billed_weight, prior_bill_ids, booked_weight)
    delivered = sum(as_number(b.get("actual_weight_kg")) or 0.0 for b in bols)
    if finding.severity == "error" and volumetric and volumetric > delivered:
        return _check_weight(bill, bols, prior_billed_weight, prior_bill_ids, booked_weight, volumetric)
    return finding


def _check_weight(
    bill: dict,
    bols: list[dict],
    prior_billed_weight: float,
    prior_bill_ids: list[str] | None,
    booked_weight: float | None,
    volumetric: float | None = None,
) -> Finding:
    billed_weight = as_number(bill.get("billed_weight_kg")) or 0.0
    prior_billed_weight = round(prior_billed_weight or 0.0, 3)
    bol_weights = [as_number(b.get("actual_weight_kg")) or 0.0 for b in bols]
    bol_total = round(volumetric or sum(bol_weights), 3)
    basis, source = ("volumetric", "volumetric") if volumetric else ("delivered", "BOL")

    if not bols:
        if booked_weight and _claimed_twice(billed_weight, max(0.0, booked_weight - prior_billed_weight), prior_billed_weight):
            return _already_billed(billed_weight, booked_weight, "booked", prior_billed_weight, prior_bill_ids)
        return Finding(code="NO_BOL", severity="warn", message="No BOL found to validate weight")

    remaining = round(max(0.0, bol_total - prior_billed_weight), 3)
    if _claimed_twice(billed_weight, remaining, prior_billed_weight):
        return _already_billed(billed_weight, bol_total, basis, prior_billed_weight, prior_bill_ids)

    tolerance = _weight_tolerance(bol_total)
    detail = {
        "billed_weight": billed_weight,
        "bol_total": bol_total,
        "prior_billed": prior_billed_weight,
        "remaining": remaining,
    }

    over = round(billed_weight - remaining, 3)
    if abs(over) <= tolerance:
        return Finding(
            code="WEIGHT_MATCH",
            severity="ok",
            message=f"Billed {billed_weight}kg matches unbilled {source} weight {remaining}kg ({source} total {bol_total}kg, prior billed {prior_billed_weight}kg)",
            detail=detail,
        )

    if over > tolerance:
        return Finding(
            code="WEIGHT_MISMATCH",
            severity="error",
            message=f"Billed {billed_weight}kg exceeds unbilled {source} weight {remaining}kg by {round(over, 2)}kg ({source} total {bol_total}kg, prior billed {prior_billed_weight}kg)",
            detail={**detail, "over_by": round(over, 2)},
        )

    for weight in bol_weights:
        if round(abs(billed_weight - weight), 3) <= _weight_tolerance(weight):
            return Finding(
                code="WEIGHT_MATCH",
                severity="ok",
                message=f"Billed {billed_weight}kg matches one delivery of {weight}kg (partial billing)",
                detail=detail,
            )
    return Finding(
        code="WEIGHT_MISMATCH",
        severity="warn",
        message=f"Billed {billed_weight}kg is below unbilled {source} weight {remaining}kg and matches no single delivery",
        detail={**detail, "over_by": round(over, 2)},
    )


def check_against_records(bill: dict, bols: list[dict], contracts: list[dict], by_size: bool = False) -> list[Finding]:
    """Gross differences to our records, whichever contract is chosen later.

    They need a named shipment. The rate is compared with the highest agreed on
    the lane, so a premium contract or a light load at its own slab's rate is
    no outlier. ``by_size``: a contract may charge volume, so weight alone says little.
    """
    if not bill.get("shipment_reference"):
        return []
    findings = []
    weight = as_number(bill.get("billed_weight_kg")) or 0.0
    delivered = sum(as_number(b.get("actual_weight_kg")) or 0.0 for b in bols)
    if delivered and weight > delivered * 1.05 and not by_size:
        findings.append(Finding(
            code="WEIGHT_OVER_BOL",
            severity="error",
            message=f"Billed {weight:g}kg is more than 5% above the {delivered:g}kg delivered",
            detail={"billed_weight_kg": weight, "bol_weight_kg": delivered},
        ))
    rates = [as_number(row.get("rate_per_kg")) for contract in contracts for row in contract.get("rate_card") or []]
    agreed = max((rate for rate in rates if rate is not None), default=None)
    rate = as_number(bill.get("rate_per_kg")) or 0.0
    if bill.get("carrier_id") and agreed is not None and rate > agreed * 1.20:
        findings.append(Finding(
            code="RATE_OUTLIER",
            severity="error",
            message=f"Billed ₹{rate:g}/kg is more than 20% above ₹{agreed:g}/kg, the highest agreed rate on this lane",
            detail={"billed_rate": rate, "contracted_rate": agreed},
        ))
    return findings


def check_uom_mismatch(bill: dict, rate_row: dict) -> Finding:
    """Detect unit-of-measure differences (per-kg bill vs FTL contract)."""
    billing_unit = str(bill.get("billing_unit") or "kg")
    contract_unit = str(rate_row.get("unit") or "kg")
    alt_rate = rate_row.get("alternate_rate_per_kg")

    if contract_unit.upper() == "FTL" and billing_unit.lower() == "kg":
        if alt_rate:
            return Finding(
                code="UOM_ALT_BILLING",
                severity="ok",
                message=f"Contract is FTL but alternate per-kg rate (₹{alt_rate}/kg) applies — semantically valid",
                detail={"contract_unit": contract_unit, "bill_unit": billing_unit},
            )
        return Finding(
            code="UOM_MISMATCH",
            severity="warn",
            message="Contract unit is FTL but bill is per-kg with no alternate rate",
            detail={"contract_unit": contract_unit, "bill_unit": billing_unit},
        )
    if contract_unit.lower() == "kg" and billing_unit.upper() == "FTL":
        return Finding(
            code="UOM_MISMATCH",
            severity="warn",
            message="Bill is per truckload but the contract lane is priced per kg",
            detail={"contract_unit": contract_unit, "bill_unit": billing_unit},
        )
    return Finding(code="UOM_MATCH", severity="ok", message=f"Billing unit consistent ({billing_unit})")


def check_total_amount(bill: dict) -> Finding:
    """Verify total = base + fuel + extra charges + GST to the rupee."""
    base = as_number(bill.get("base_charge")) or 0.0
    fsc = as_number(bill.get("fuel_surcharge")) or 0.0
    gst = as_number(bill.get("gst_amount")) or 0.0
    total = as_number(bill.get("total_amount")) or 0.0
    extras = extra_charges_total(bill)
    expected = _money(base + fsc + extras + gst)
    if abs(total - expected) <= settings.total_abs_tolerance:
        return Finding(
            code="TOTAL_CONSISTENT",
            severity="ok",
            message=f"Total ₹{total} is internally consistent",
        )
    return Finding(
        code="TOTAL_INCONSISTENT",
        severity="error",
        message=f"Total ₹{total} ≠ base+fsc{'+extras' if extras else ''}+gst = ₹{expected} (difference ₹{_money(total - expected)})",
        detail={"total": total, "expected": expected, "difference": _money(total - expected)},
    )


# Confidence score

def compute_confidence(result: ValidationResult) -> float:
    """
    Score from 0.0 to 1.0 based on findings.
    - Start at 1.0
    - Each error deducts 0.25 (floored at 0)
    - Each warning deducts 0.08
    - Genuine contract ambiguity deducts 0.15 separately (applied in decide node)
    """
    from app.agent.scoring import ScoringPolicy, confidence_score
    return confidence_score([{"code": f.code, "severity": f.severity} for f in result.findings], ScoringPolicy())
