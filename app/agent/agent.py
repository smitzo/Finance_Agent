"""
Freight Bill Processing Agent
==============================
A LangGraph stateful agent with the following node flow:

  START
    │
    ▼
  [load_context]          ← load PostgreSQL evidence and supplemental graph findings
    │
    ▼
  [validate]              ← run all deterministic rules from rules.py
    │
    ▼
  [resolve_ambiguity]     ← if multiple contracts match, use LLM to pick one
    │
    ▼
  [decide]                ← compute confidence, emit decision
    │
    ├─── confidence >= threshold ──► [finalize] ──► END
    │
    └─── confidence < threshold  ──► [human_review] ←── interrupt()
                                          │
                                          └──► [finalize] ──► END

A bill with one line keeps that line's evidence at the top of the state. A bill
with many keeps one entry per line under ``lines``, and every node runs the same
checks on each; duplicate, carrier, date, GST and total belong to the whole bill.

State is persisted via LangGraph's AsyncPostgresSaver so interrupted workflows
survive API and worker restarts.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TypedDict, Annotated
import operator

from langgraph.graph import StateGraph, END
from langgraph.types import interrupt

from app.config import get_settings
from app.db.session import AsyncSessionLocal
from app.services import audit_context
from app.services.audit_context import LineContext
from app.services.graph_service import get_graph_service
from app.agent import rules, settlement
from app.agent.rules import Finding
from app.agent import llm_service
from app.agent.scoring import ScoringPolicy, default_policy, judge, assess_risk, unique_findings

logger = logging.getLogger(__name__)
settings = get_settings()

HARD_STOP_CODES_FOR_LLM = {"DUPLICATE_BILL", "UNKNOWN_CARRIER", "WEIGHT_MISMATCH", "TOTAL_INCONSISTENT", "INVALID_BILL_DATE"}
# On a bill with many lines a wrong total must not leave every line unchecked.
LINE_STOP_CODES = HARD_STOP_CODES_FOR_LLM - {"TOTAL_INCONSISTENT"}
# Later lines use the lowest agreed rate and stay marked ambiguous.
MAX_MODEL_CHOICES_PER_BILL = 10


class AgentState(TypedDict):
    # takes input
    bill: dict                          # raw freight bill dict
    bill_id: str
    tenant_id: str

    # context gathered during load_context
    carrier: dict | None
    carrier_id: str | None
    all_candidate_contracts: list[dict]
    chosen_contract: dict | None
    shipment: dict | None
    bols: list[dict]
    prior_billed_weight: float
    prior_bill_ids: list[str]
    prior_lines: list[int]              # earlier lines of this bill on the same shipment
    lr_billed_on: list[str]
    prior_extra_charges: dict[str, float]
    existing_bill_ids: list[str]
    graph_anomalies: list[dict]
    lines: list[dict]                   # one entry like the fields above per line, when there are many

    # validation
    findings: Annotated[list[dict], operator.add]   # accumulate across nodes
    ambiguity_note: str | None
    contract_ambiguous: bool            # more than one eligible contract and none named by the shipment

    # decision
    confidence: float
    scoring_policy: dict
    risk_assessment: dict
    settlement: dict | None             # what is payable, disputed, held and unverified
    decision: str | None                # auto_approve | flag | dispute
    explanation: str | None

    # human review
    reviewer_decision: str | None
    reviewer_notes: str | None

    # audit trail
    audit: Annotated[list[dict], operator.add]


def _finding_to_dict(f: Finding) -> dict:
    return {"code": f.code, "severity": f.severity, "message": f.message, "detail": f.detail}


def _parts(state: AgentState) -> list[dict]:
    """The bill's lines; a bill with one line is its own only part."""
    return state.get("lines") or [state]


def _on_line(state: AgentState, part: dict, findings: list[dict]) -> list[dict]:
    """Findings that say which line they are about, when there are several."""
    if not state.get("lines"):
        return findings
    return [{**f, "line": part["bill"]["line_number"]} for f in findings]


def _said(state: AgentState) -> list[dict]:
    """Findings as sentences for an explanation: for many lines, the worst ones, each naming its line."""
    findings = state.get("findings", [])
    if not state.get("lines"):
        return [{"severity": f["severity"], "message": f["message"]} for f in findings]
    problems = [f for f in unique_findings(findings) if f["severity"] != "ok"]
    problems.sort(key=lambda f: f["severity"] != "error")
    return [{"severity": f["severity"], "message": f"Line {f['line']}: {f['message']}" if f.get("line") else f["message"]}
            for f in problems[:20]]


def _now() -> str:
    return datetime.utcnow().isoformat()


def _contract_is_active_for_bill(contract: dict, bill_date: str) -> bool:
    return rules.check_contract_active(contract, bill_date).severity == "ok"


def _has_rate_for_weight(contract: dict) -> bool:
    """False when the contract prices the lane but no weight slab covers the shipment."""
    return contract.get("matched_rate_row", {}) is not None


def _contract_covers_weight(state: AgentState, contract: dict) -> bool:
    return _has_rate_for_weight(contract) and rules.check_min_weight(
        state["bill"], contract.get("matched_rate_row") or {}, _rating_weight(state, contract),
    ).severity != "error"


def _rating_weight(state: AgentState, contract: dict | None = None) -> float:
    return rules.rating_weight(state["bill"], state.get("shipment"), state.get("bols"), contract)


def _weight_finding(state: AgentState, contract: dict | None = None) -> Finding:
    shipment = state.get("shipment")
    earlier = [*(state.get("prior_bill_ids") or []), *(f"line {n} of this bill" for n in state.get("prior_lines") or [])]
    return rules.check_weight_vs_bol(
        state["bill"], state.get("bols", []), state.get("prior_billed_weight", 0.0), earlier,
        (shipment or {}).get("total_weight_kg"), rules.volumetric_weight(shipment, contract),
    )


def _volumetric_possible(shipment: dict | None, contracts: list[dict] | None) -> bool:
    return any(rules.volumetric_weight(shipment, contract) for contract in contracts or [])


def _weight_awaits_contract(state: AgentState) -> bool:
    """Billed above the actual weight, but one of the contracts may charge by size."""
    return (_volumetric_possible(state.get("shipment"), state.get("all_candidate_contracts"))
            and _weight_finding(state).severity == "error")


async def load_context(state: AgentState) -> dict:
    """
    Load everything validation needs from PostgreSQL (the system of record):
    carrier, contracts covering the lane, shipment, BOLs, earlier bills on the
    shipment and earlier bills with the same number. Neo4j contributes
    supplemental anomaly findings only, and its absence never blocks an audit.
    """
    bill = state["bill"]
    bill_id = state["bill_id"]
    tenant_id = state.get("tenant_id", "default")
    logger.info("[%s] Stage=load_context start", bill_id)

    audit = [{"event": "load_context_start", "bill_id": bill_id, "ts": _now()}]

    carrier_id = bill.get("carrier_id")
    async with AsyncSessionLocal() as db:
        # A submitted but unknown carrier_id is a deterministic unknown-carrier
        # case; the model only maps a printed name when no ID was given.
        if not carrier_id and bill.get("carrier_name"):
            known = await audit_context.list_carriers(db, tenant_id)
            matched_id = await llm_service.normalize_carrier_name(bill["carrier_name"], known)
            if matched_id:
                carrier_id = matched_id
                method = "exact_name" if llm_service.match_carrier_exactly(bill["carrier_name"], known) else "model"
                audit.append({"event": "carrier_name_matched", "matched_to": carrier_id, "method": method, "ts": _now()})

        ctx = await audit_context.load_audit_context(db, tenant_id, bill_id, bill, carrier_id)

    graph_anomalies: list[dict] = []
    try:
        # Duplicates are decided from PostgreSQL in ingestion order; the projection's
        # order-blind duplicate signal would also flag the original bill.
        graph_anomalies = await get_graph_service().detect_anomalies_for_bill(tenant_id, bill_id, include_duplicates=False)
        if any(_volumetric_possible(line.shipment, line.contracts) for line in ctx.lines):
            # The projection knows actual weights only; check_weight_vs_bol also knows the size.
            graph_anomalies = [a for a in graph_anomalies if a.get("code") != "GRAPH_WEIGHT_OVER_BOL"]
    except Exception as exc:  # projection outage must not stop the audit
        logger.warning("[%s] Graph anomalies unavailable: %s", bill_id, exc)
        audit.append({"event": "graph_anomalies_unavailable", "error": str(exc)[:200], "ts": _now()})

    lines = [_line_state(line) for line in ctx.lines]
    contracts = {contract["id"] for line in ctx.lines for contract in line.contracts}
    loaded = {
        "event": "context_loaded",
        "carrier_id": carrier_id,
        "contracts_found": len(contracts),
        "duplicates_found": ctx.duplicate_bill_ids,
        "graph_anomalies": len(graph_anomalies),
        "ts": _now(),
    }
    if len(lines) == 1:
        only = ctx.lines[0]
        loaded |= {"shipment": only.shipment.get("id") if only.shipment else None, "bols": len(only.bols),
                   "prior_bill_ids": only.prior_bill_ids, "prior_billed_weight": only.prior_billed_weight}
    else:
        loaded |= {"lines": len(lines), "lines_with_shipment": sum(line.shipment is not None for line in ctx.lines)}
    audit.append(loaded)
    logger.info("[%s] Stage=load_context done carrier_id=%s contracts=%d lines=%d duplicates=%d",
                bill_id, carrier_id, len(contracts), len(lines), len(ctx.duplicate_bill_ids))

    many = len(lines) > 1
    return {
        **(_line_state(LineContext(bill={k: v for k, v in bill.items() if k != "lines"})) if many else lines[0]),
        "lines": lines if many else [],
        "carrier": ctx.carrier,
        "tenant_id": tenant_id,
        "carrier_id": carrier_id,
        "existing_bill_ids": ctx.duplicate_bill_ids,
        "graph_anomalies": graph_anomalies,
        "findings": [],
        "audit": audit,
    }


def _line_state(line: LineContext) -> dict:
    return {
        "bill": line.bill,
        "all_candidate_contracts": line.contracts,
        "shipment": line.shipment,
        "bols": line.bols,
        "prior_billed_weight": line.prior_billed_weight,
        "prior_bill_ids": line.prior_bill_ids,
        "prior_lines": line.prior_lines,
        "prior_extra_charges": line.prior_extra_charges,
        "lr_billed_on": line.lr_billed_on,
        "chosen_contract": None,
        "ambiguity_note": None,
        "contract_ambiguous": False,
    }


# Node: validate 

async def validate(state: AgentState) -> dict:
    """
    Run deterministic checks that do not depend on the final contract choice.
    Contract-dependent checks run only after resolve_ambiguity selects the contract,
    so stale findings from an arbitrary first candidate cannot affect the decision.
    """
    bill = state["bill"]
    bill_id = state["bill_id"]
    logger.info("[%s] Stage=validate start", bill_id)
    findings: list[dict] = []

    # 1. Duplicate bill check
    findings.append(_finding_to_dict(rules.check_duplicate(
        bill.get("bill_number", ""),
        state.get("carrier_id", "") or "",
        state.get("existing_bill_ids", []),
    )))

    # 2. Carrier known in system
    # Presence of a submitted carrier_id is not proof that the carrier exists.
    # Only the graph-resolved carrier object establishes known reference data.
    resolved_carrier = state.get("carrier") or {}
    findings.append(_finding_to_dict(
        rules.check_carrier_known(resolved_carrier.get("id"), bill.get("carrier_name", ""))
    ))

    # 3. Internal total consistency (base + fsc + gst = total) and a valid date
    findings.append(_finding_to_dict(rules.check_total_amount(bill)))
    findings.append(_finding_to_dict(rules.check_bill_date(bill.get("bill_date"))))

    # GST against valid slabs; re-checked against the contract rate once chosen
    findings.append(_finding_to_dict(rules.check_gst(bill, None)))

    # 5. Graph-native anomaly findings from traversal/Cypher layer
    findings.extend(state.get("graph_anomalies", []))

    for part in _parts(state):
        findings.extend(_on_line(state, part, _line_findings(part, resolved_carrier)))
        if state.get("lines") and not part["bill"].get("shipment_reference"):
            # The graph says this of a bill with one line, so a long bill is no easier to approve.
            findings.extend(_on_line(state, part, [_finding_to_dict(Finding(
                code="MISSING_SHIPMENT_REFERENCE", severity="warn", message="No shipment is named, so delivery cannot be checked",
            ))]))

    audit = [{"event": "validation_complete", "finding_count": len(findings), "ts": _now()}]
    err_count = len([f for f in findings if f.get("severity") == "error"])
    warn_count = len([f for f in findings if f.get("severity") == "warn"])
    logger.info("[%s] Stage=validate done findings=%d errors=%d warns=%d", bill_id, len(findings), err_count, warn_count)
    return {"findings": findings, "audit": audit}


def _line_findings(part: dict, carrier: dict) -> list[dict]:
    """Checks of one line that need no contract."""
    findings = []
    shipment = part.get("shipment")
    # A bill for another carrier's shipment must not be paid on its own contract
    if carrier.get("id") and shipment:
        findings.append(rules.check_shipment_carrier(carrier, shipment))
    receipt = rules.check_lorry_receipt(part["bill"].get("lr_number"), part.get("lr_billed_on") or [])
    if receipt:
        findings.append(receipt)
    # Weight vs BOL (always deterministic). Above the actual weight it waits for
    # the contract when that may charge volumetric weight.
    if not _weight_awaits_contract(part):
        weight = _weight_finding(part)
        if (weight.severity == "error" and shipment and not shipment.get("volume_m3")
                and any(c.get("volumetric_divisor") for c in part.get("all_candidate_contracts") or [])):
            weight.message += ". The contract allows volumetric weight: record the shipment's volume if it applies"
        findings.append(weight)
    return [_finding_to_dict(f) for f in findings]


# Node: resolve_ambiguity

async def resolve_ambiguity(state: AgentState) -> dict:
    """Choose each line's governing contract, then check everything that depends on it."""
    many = bool(state.get("lines"))
    findings: list[dict] = []
    audit: list[dict] = []
    resolved: list[dict] = []
    model_choices = 0
    for part in _parts(state):
        number = part["bill"].get("line_number")
        known = [f for f in state.get("findings", []) if not many or f.get("line") in (None, number)]
        result = await _resolve_contract(
            {**part, "bill_id": state["bill_id"], "findings": known},
            stop_codes=LINE_STOP_CODES if many else HARD_STOP_CODES_FOR_LLM,
            use_model=model_choices < MAX_MODEL_CHOICES_PER_BILL,
        )
        model_choices += bool(result.get("contract_ambiguous"))
        found = result.pop("findings")
        if _weight_awaits_contract(part):
            found = [*found, _finding_to_dict(_weight_finding(part, result["chosen_contract"]))]
        findings.extend(_on_line(state, part, found))
        # A long bill logs the choices a model or fallback made; the rest is in its lines.
        audit.extend({**event, "line": number} if many else event for event in result.pop("audit")
                     if not many or event["event"] == "contract_ambiguity_resolved")
        resolved.append({**part, **result})

    if any(part.get("chosen_contract") for part in resolved):
        terms = settlement.gst_terms([p.get("chosen_contract") for p in resolved], [p["bill"] for p in resolved])
        if terms is not None:
            findings.append(_finding_to_dict(rules.check_gst(state["bill"], terms)))
    if many:
        audit.append({"event": "contracts_chosen", "lines": len(resolved),
                      "without_contract": [p["bill"]["line_number"] for p in resolved if not p.get("chosen_contract")][:50],
                      "ts": _now()})
        return {"lines": resolved, "contract_ambiguous": any(p.get("contract_ambiguous") for p in resolved),
                "findings": findings, "audit": audit}
    only = resolved[0]
    return {"chosen_contract": only["chosen_contract"], "ambiguity_note": only.get("ambiguity_note"),
            "contract_ambiguous": bool(only.get("contract_ambiguous")), "findings": findings, "audit": audit}


def _named_contract(part: dict) -> dict | None:
    """The contract the shipment names: that is the governing agreement."""
    named = (part.get("shipment") or {}).get("contract_id")
    return next((c for c in part.get("all_candidate_contracts") or [] if c["id"] == named), None)


def _eligible_contracts(part: dict) -> tuple[list[dict], list[dict]]:
    """(active on the bill date, of those with a rate for the shipment's weight).

    With none active every contract is kept, and the contract checks report the lapse.
    """
    candidates = part.get("all_candidate_contracts") or []
    active = [c for c in candidates if _contract_is_active_for_bill(c, part["bill"].get("bill_date", ""))] or candidates
    return active, ([c for c in active if _contract_covers_weight(part, c)] or [c for c in active if _has_rate_for_weight(c)])


def _pricing_contract(part: dict) -> dict | None:
    """The contract that prices a line. Lines stopped before one was chosen use the lowest agreed rate."""
    chosen = part.get("chosen_contract") or _named_contract(part)
    if chosen:
        return chosen
    active, eligible = _eligible_contracts(part)
    return llm_service.lowest_rate_contract(eligible) if eligible else next(iter(active), None)


async def _resolve_contract(state: dict, stop_codes: set[str] = HARD_STOP_CODES_FOR_LLM, use_model: bool = True) -> dict:
    """
    If there is exactly one candidate contract, confirm it.
    If multiple overlap, use the LLM to pick the best match given the bill details.
    Re-run contract-dependent checks with the chosen contract.
    """
    bill = state["bill"]
    bill_id = state["bill_id"]
    candidates = state.get("all_candidate_contracts", [])
    audit = []
    logger.info("[%s] Stage=resolve_ambiguity start candidates=%d", bill_id, len(candidates))

    hard_blockers = [
        f for f in state.get("findings", [])
        if f.get("severity") == "error" and f.get("code") in stop_codes
    ]
    if hard_blockers:
        blocker_codes = sorted({f.get("code") for f in hard_blockers})
        logger.info("[%s] Stage=resolve_ambiguity skipped due to hard blockers=%s", bill_id, blocker_codes)
        audit.append({
            "event": "ambiguity_resolution_skipped",
            "reason": "hard_blocker_findings",
            "blockers": blocker_codes,
            "ts": _now(),
        })
        return {"chosen_contract": None, "ambiguity_note": None, "findings": [], "audit": audit}

    if not candidates:
        # No contract found — nothing to resolve
        logger.info("[%s] Stage=resolve_ambiguity done no candidates", bill_id)
        return {
            "chosen_contract": None,
            "ambiguity_note": None,
            "findings": [_finding_to_dict(rules.check_contract_active(None, bill.get("bill_date", "")))],
            "audit": audit,
        }

    chosen: dict | None = None
    ambiguity_note: str | None = None
    contract_ambiguous = False
    shipment = state.get("shipment") or {}
    # Weight picks the slab by rule; only what overlaps after that needs the model.
    weight = _rating_weight(state)
    shipment_contract = _named_contract(state)

    if shipment_contract is not None:
        chosen = shipment_contract
        if len(candidates) > 1:
            ambiguity_note = f"Shipment {shipment.get('id')} names contract {chosen['id']}"
            audit.append({
                "event": "contract_selected_from_shipment",
                "candidates": [c["id"] for c in candidates],
                "chosen": chosen["id"],
                "ts": _now(),
            })
    elif len(candidates) == 1:
        chosen = candidates[0]
    else:
        active_candidates, candidates_for_resolution = _eligible_contracts(state)
        if not candidates_for_resolution:
            logger.info("[%s] Stage=resolve_ambiguity done no rate for weight", bill_id)
            return {
                "chosen_contract": None,
                "ambiguity_note": None,
                "findings": [_finding_to_dict(rules.rate_missing_for_weight(active_candidates, bill.get("lane"), weight))],
                "audit": audit,
            }
        if len(candidates_for_resolution) != len(candidates):
            audit.append({
                "event": "contracts_filtered",
                "before": [c["id"] for c in candidates],
                "after": [c["id"] for c in candidates_for_resolution],
                "ts": _now(),
            })

        if len(candidates_for_resolution) == 1:
            chosen = candidates_for_resolution[0]
            ambiguity_note = f"Only {chosen['id']} is eligible for this bill date and weight"
        else:
            contract_ambiguous = True
            if use_model:
                chosen, reasoning = await llm_service.resolve_ambiguous_contract(
                    bill, candidates_for_resolution, shipment or None, weight
                )
            else:
                chosen = llm_service.lowest_rate_contract(candidates_for_resolution)
                reasoning = "Chose the lowest contracted rate; this bill has too many lines with overlapping contracts"
            ambiguity_note = reasoning
            audit.append({
                "event": "contract_ambiguity_resolved",
                "candidates": [c["id"] for c in candidates_for_resolution],
                "chosen": chosen["id"] if chosen else None,
                "reasoning": reasoning,
                "ts": _now(),
            })
            logger.info("[%s] Stage=resolve_ambiguity selected=%s from=%d", bill_id, chosen["id"] if chosen else None, len(candidates_for_resolution))

    if not chosen:
        logger.info("[%s] Stage=resolve_ambiguity done no chosen contract", bill_id)
        return {
            "chosen_contract": None,
            "ambiguity_note": ambiguity_note,
            "contract_ambiguous": contract_ambiguous,
            "findings": [_finding_to_dict(rules.check_contract_active(None, bill.get("bill_date", "")))],
            "audit": audit,
        }

    if not _has_rate_for_weight(chosen):
        logger.info("[%s] Stage=resolve_ambiguity done chosen_contract=%s has no rate for weight", bill_id, chosen.get("id"))
        return {
            "chosen_contract": chosen,
            "ambiguity_note": ambiguity_note,
            "contract_ambiguous": contract_ambiguous,
            "findings": [
                _finding_to_dict(rules.check_contract_active(chosen, bill.get("bill_date", ""))),
                _finding_to_dict(rules.rate_missing_for_weight([chosen], bill.get("lane"), _rating_weight(state, chosen))),
            ],
            "audit": audit,
        }

    # Run all contract-dependent checks with the definitive chosen contract.
    rate_row = chosen.get("matched_rate_row") or {}
    recheck_findings: list[dict] = []

    recheck_findings.append(_finding_to_dict(rules.check_contract_active(chosen, bill.get("bill_date", ""))))
    recheck_findings.append(_finding_to_dict(rules.check_min_weight(bill, rate_row, _rating_weight(state, chosen))))
    recheck_findings.append(_finding_to_dict(rules.check_rate(bill, rate_row, bill.get("bill_date", ""))))
    recheck_findings.append(_finding_to_dict(rules.check_fuel_surcharge(bill, rate_row, bill.get("bill_date", ""))))
    recheck_findings.append(_finding_to_dict(rules.check_base_charge(bill, rate_row)))
    extras = rules.check_extra_charges(bill, chosen, shipment, state.get("prior_extra_charges"))
    if extras:
        recheck_findings.append(_finding_to_dict(extras))
    recheck_findings.append(_finding_to_dict(rules.check_uom_mismatch(bill, rate_row)))

    logger.info("[%s] Stage=resolve_ambiguity done chosen_contract=%s", bill_id, chosen.get("id"))
    return {
        "chosen_contract": chosen,
        "ambiguity_note": ambiguity_note,
        "contract_ambiguous": contract_ambiguous,
        "findings": recheck_findings,
        "audit": audit,
    }


# Node: decide 

async def decide(state: AgentState) -> dict:
    """
    Compute final confidence score and emit a decision.
    Ambiguous contract selection penalises confidence by 0.15.

    Decision logic:
    - auto_approve  → confidence >= threshold AND no errors
    - dispute       → confidence <= dispute_threshold OR hard-error codes present
    - flag          → everything else (goes to human review)
    """
    bill_id = state["bill_id"]
    logger.info("[%s] Stage=decide start", bill_id)

    # Later findings (from the re-check in resolve_ambiguity) override earlier
    # ones with the same line and code.
    final_findings = unique_findings(state["findings"])
    error_count = sum(f["severity"] == "error" for f in final_findings)
    warn_count = sum(f["severity"] == "warn" for f in final_findings)

    snapshot = state.get("scoring_policy") or {"version": 0, "config": default_policy(settings).model_dump()}
    policy = ScoringPolicy.model_validate(snapshot["config"])
    ambiguous = bool(state.get("contract_ambiguous"))
    confidence, decision = judge(final_findings, policy, ambiguous, {
        part["bill"]["line_number"]: bool(part.get("contract_ambiguous")) for part in state.get("lines") or []
    })
    settled = _settle(state, final_findings) if state.get("bill") else None
    if decision == "auto_approve" and settled and settled["payable"] < round(float(state["bill"].get("total_amount") or 0), 2):
        decision = "flag"  # never pay automatically what the records do not support
    risk = assess_risk(state.get("bill", {}), final_findings, ambiguous, policy)

    audit = [{
        "event": "decision_made",
        "scoring_policy": snapshot,
        "risk_assessment": risk,
        "decision": decision,
        "confidence": confidence,
        "error_count": error_count,
        "warn_count": warn_count,
        "ts": _now(),
    }]
    logger.info("[%s] Stage=decide done decision=%s confidence=%.3f errors=%d warns=%d", bill_id, decision, confidence, error_count, warn_count)

    return {
        "confidence": confidence,
        "scoring_policy": snapshot,
        "risk_assessment": risk,
        "settlement": settled,
        "decision": decision,
        "audit": audit,
    }


def _settle(state: AgentState, findings: list[dict]) -> dict:
    """What to pay on each line and on the bill."""
    parts = _parts(state)
    contracts = [_pricing_contract(part) for part in parts]
    lines = []
    for part, contract in zip(parts, contracts):
        number = part["bill"].get("line_number")
        own = [f for f in findings if f.get("line") in (None, number)]
        lines.append(settlement.settle_line(part["bill"], contract, own, part.get("shipment"), part.get("prior_extra_charges")))
    return settlement.settle_bill(state["bill"], lines, settlement.gst_terms(contracts, [p["bill"] for p in parts]))


# Node: human_review (interrupt) 

async def human_review(state: AgentState) -> dict:
    """
    Pause execution using LangGraph's interrupt().
    The worker resumes the thread with Command(resume={...}) after POST
    /review/{id}; that payload becomes the return value of interrupt().
    """
    logger.info(
        "[%s] Stage=human_review paused confidence=%.2f decision=%s",
        state["bill_id"],
        state["confidence"],
        state["decision"],
    )

    reviewer_input = interrupt({
        "bill_id": state["bill_id"],
        "decision": state["decision"],
        "confidence": state["confidence"],
        "summary": (
            f"Bill {state['bill_id']} needs review — "
            f"confidence {state['confidence']:.0%}, decision: {state['decision']}"
        ),
    })

    reviewer_input = reviewer_input or {}
    reviewer_decision = reviewer_input.get("reviewer_decision", "approve")
    reviewer_notes = reviewer_input.get("reviewer_notes", "")
    reviewer = reviewer_input.get("reviewer")

    return {
        "reviewer_decision": reviewer_decision,
        "reviewer_notes": reviewer_notes,
        "audit": [{
            "event": "human_review_received",
            "reviewer_decision": reviewer_decision,
            "reviewer": reviewer,
            "ts": _now(),
        }],
    }


# Node: finalize 

async def finalize(state: AgentState) -> dict:
    """Generate a plain-English explanation and write the final decision."""
    bill_id = state["bill_id"]
    decision = state.get("reviewer_decision") or state.get("decision", "flag")
    confidence = state.get("confidence", 0.0)
    logger.info("[%s] Stage=finalize start decision=%s confidence=%.3f", bill_id, decision, confidence)

    findings_for_llm = _said(state)

    deterministic_error_codes = HARD_STOP_CODES_FOR_LLM
    hard_errors = [
        f for f in state.get("findings", [])
        if f.get("severity") == "error" and f.get("code") in deterministic_error_codes
    ]
    reviewer_decision = state.get("reviewer_decision")
    if reviewer_decision:
        # A person decided; their decision and notes are the explanation, and a
        # slow or unavailable model must not delay applying it.
        verbs = {"approve": "approved", "approve_payable": "approved the payable part of", "dispute": "disputed", "reject": "rejected"}
        issues = [f["message"] for f in findings_for_llm if f["severity"] in ("error", "warn")]
        explanation = f"Reviewer {verbs.get(reviewer_decision, reviewer_decision)} the bill"
        explanation += f": {state['reviewer_notes'].strip()}" if (state.get("reviewer_notes") or "").strip() else "."
        if issues:
            explanation += f" Audit findings: {'; '.join(issues[:3])}"
        logger.info("[%s] Stage=finalize used the reviewer's decision as the explanation", bill_id)
    elif hard_errors and not state.get("lines"):
        top = hard_errors[0]
        explanation = (
            f"Freight bill {bill_id} {decision} due to deterministic validation failure: "
            f"{top.get('message', top.get('code'))}."
        )
        logger.info("[%s] Stage=finalize skipped LLM explanation due to hard deterministic error", bill_id)
    else:
        explanation = await llm_service.generate_explanation(
            bill_id, findings_for_llm, decision, confidence
        )
    if state.get("lines") and state.get("settlement"):
        explanation = f"{settlement.summary(state['settlement'])}. {explanation}"

    audit = [{"event": "finalized", "decision": decision, "ts": _now()}]
    logger.info("[%s] Stage=finalize done", bill_id)
    return {"explanation": explanation, "decision": decision, "audit": audit}


# Routing 

def route_after_decide(state: AgentState) -> str:
    """
    auto_approve / dispute / reject → finalize directly (no human needed)
    flag → human_review (interrupt, wait for POST /review/{id})
    """
    if state.get("decision") in {"auto_approve", "dispute", "reject"}:
        return "finalize"
    return "human_review"


# Build Graph 

def build_agent(checkpointer):
    """
    Build and compile the LangGraph agent with a durable checkpointer.
    """
    builder = StateGraph(AgentState)

    builder.add_node("load_context", load_context)
    builder.add_node("validate", validate)
    builder.add_node("resolve_ambiguity", resolve_ambiguity)
    builder.add_node("decide", decide)
    builder.add_node("human_review", human_review)
    builder.add_node("finalize", finalize)

    builder.set_entry_point("load_context")
    builder.add_edge("load_context", "validate")
    builder.add_edge("validate", "resolve_ambiguity")
    builder.add_edge("resolve_ambiguity", "decide")
    builder.add_conditional_edges("decide", route_after_decide, {
        "finalize": "finalize",
        "human_review": "human_review",
    })
    builder.add_edge("human_review", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)
