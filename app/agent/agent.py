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
from app.services.graph_service import get_graph_service
from app.agent import rules
from app.agent.rules import ValidationResult, Finding
from app.agent import llm_service
from app.agent.scoring import ScoringPolicy, default_policy, confidence_score, route_decision, assess_risk

logger = logging.getLogger(__name__)
settings = get_settings()

HARD_STOP_CODES_FOR_LLM = {"DUPLICATE_BILL", "UNKNOWN_CARRIER", "WEIGHT_MISMATCH", "TOTAL_INCONSISTENT", "INVALID_BILL_DATE"}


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
    prior_extra_charges: dict[str, float]
    existing_bill_ids: list[str]
    graph_anomalies: list[dict]

    # validation
    findings: Annotated[list[dict], operator.add]   # accumulate across nodes
    ambiguity_note: str | None
    contract_ambiguous: bool            # more than one eligible contract and none named by the shipment

    # decision
    confidence: float
    scoring_policy: dict
    risk_assessment: dict
    decision: str | None                # auto_approve | flag | dispute
    explanation: str | None

    # human review
    reviewer_decision: str | None
    reviewer_notes: str | None

    # audit trail
    audit: Annotated[list[dict], operator.add]


def _finding_to_dict(f: Finding) -> dict:
    return {"code": f.code, "severity": f.severity, "message": f.message, "detail": f.detail}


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
    return rules.check_weight_vs_bol(
        state["bill"], state.get("bols", []), state.get("prior_billed_weight", 0.0), state.get("prior_bill_ids"),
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
        if _volumetric_possible(ctx.shipment, ctx.contracts):
            # The projection knows actual weights only; check_weight_vs_bol also knows the size.
            graph_anomalies = [a for a in graph_anomalies if a.get("code") != "GRAPH_WEIGHT_OVER_BOL"]
    except Exception as exc:  # projection outage must not stop the audit
        logger.warning("[%s] Graph anomalies unavailable: %s", bill_id, exc)
        audit.append({"event": "graph_anomalies_unavailable", "error": str(exc)[:200], "ts": _now()})

    audit.append({
        "event": "context_loaded",
        "carrier_id": carrier_id,
        "contracts_found": len(ctx.contracts),
        "shipment": ctx.shipment.get("id") if ctx.shipment else None,
        "bols": len(ctx.bols),
        "prior_bill_ids": ctx.prior_bill_ids,
        "prior_billed_weight": ctx.prior_billed_weight,
        "duplicates_found": ctx.duplicate_bill_ids,
        "graph_anomalies": len(graph_anomalies),
        "ts": _now(),
    })
    logger.info(
        "[%s] Stage=load_context done carrier_id=%s contracts=%d shipment=%s duplicates=%d",
        bill_id,
        carrier_id,
        len(ctx.contracts),
        ctx.shipment.get("id") if ctx.shipment else None,
        len(ctx.duplicate_bill_ids),
    )

    return {
        "carrier": ctx.carrier,
        "tenant_id": tenant_id,
        "carrier_id": carrier_id,
        "all_candidate_contracts": ctx.contracts,
        "chosen_contract": None,
        "shipment": ctx.shipment,
        "bols": ctx.bols,
        "prior_billed_weight": ctx.prior_billed_weight,
        "prior_bill_ids": ctx.prior_bill_ids,
        "prior_extra_charges": ctx.prior_extra_charges,
        "existing_bill_ids": ctx.duplicate_bill_ids,
        "graph_anomalies": graph_anomalies,
        "findings": [],
        "ambiguity_note": None,
        "contract_ambiguous": False,
        "audit": audit,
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

    # A bill for another carrier's shipment must not be paid on its own contract
    if resolved_carrier.get("id") and state.get("shipment"):
        findings.append(_finding_to_dict(rules.check_shipment_carrier(resolved_carrier, state["shipment"])))

    # 3. Internal total consistency (base + fsc + gst = total) and a valid date
    findings.append(_finding_to_dict(rules.check_total_amount(bill)))
    findings.append(_finding_to_dict(rules.check_bill_date(bill.get("bill_date"))))

    # GST against valid slabs; re-checked against the contract rate once chosen
    findings.append(_finding_to_dict(rules.check_gst(bill, None)))

    # 5. Graph-native anomaly findings from traversal/Cypher layer
    findings.extend(state.get("graph_anomalies", []))

    # 4. Weight vs BOL (always deterministic). Above the actual weight it waits for
    # the contract when that may charge volumetric weight.
    if not _weight_awaits_contract(state):
        weight = _weight_finding(state)
        shipment = state.get("shipment")
        if (weight.severity == "error" and shipment and not shipment.get("volume_m3")
                and any(c.get("volumetric_divisor") for c in state.get("all_candidate_contracts") or [])):
            weight.message += ". The contract allows volumetric weight: record the shipment's volume if it applies"
        findings.append(_finding_to_dict(weight))

    audit = [{"event": "validation_complete", "finding_count": len(findings), "ts": _now()}]
    err_count = len([f for f in findings if f.get("severity") == "error"])
    warn_count = len([f for f in findings if f.get("severity") == "warn"])
    logger.info("[%s] Stage=validate done findings=%d errors=%d warns=%d", bill_id, len(findings), err_count, warn_count)
    return {"findings": findings, "audit": audit}


# Node: resolve_ambiguity

async def resolve_ambiguity(state: AgentState) -> dict:
    """Choose the governing contract, then check everything that depends on it."""
    result = await _resolve_contract(state)
    if _weight_awaits_contract(state):
        result["findings"] = [
            *result["findings"], _finding_to_dict(_weight_finding(state, result["chosen_contract"])),
        ]
    return result


async def _resolve_contract(state: AgentState) -> dict:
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
        if f.get("severity") == "error" and f.get("code") in HARD_STOP_CODES_FOR_LLM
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
    shipment_contract = next((c for c in candidates if c["id"] == shipment.get("contract_id")), None)

    if shipment_contract is not None:
        # The shipment names its contract: that is the governing agreement.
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
        # Contracts active on the bill date with a rate for the shipment's weight.
        active_candidates = [
            c for c in candidates
            if _contract_is_active_for_bill(c, bill.get("bill_date", ""))
        ]
        if not active_candidates:
            active_candidates = candidates  # contract checks will report the lapse

        eligible_candidates = [
            c for c in active_candidates
            if _contract_covers_weight(state, c)
        ]
        if not any(_has_rate_for_weight(c) for c in active_candidates):
            logger.info("[%s] Stage=resolve_ambiguity done no rate for weight", bill_id)
            return {
                "chosen_contract": None,
                "ambiguity_note": None,
                "findings": [_finding_to_dict(rules.rate_missing_for_weight(active_candidates, bill.get("lane"), weight))],
                "audit": audit,
            }
        candidates_for_resolution = eligible_candidates or [c for c in active_candidates if _has_rate_for_weight(c)]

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
            chosen, reasoning = await llm_service.resolve_ambiguous_contract(
                bill, candidates_for_resolution, shipment or None, weight
            )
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
    recheck_findings.append(_finding_to_dict(rules.check_gst(bill, rate_row)))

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
    vr = ValidationResult()

    # De-duplicate findings: later findings (from re-check in resolve_ambiguity)
    # override earlier ones for the same code — keyed by code, last-write wins.
    all_findings = state["findings"]
    deduped: dict[str, Finding] = {}
    for fd in all_findings:
        code = fd["code"]
        deduped[code] = Finding(
            code=fd["code"],
            severity=fd["severity"],
            message=fd["message"],
            detail=fd.get("detail", {}),
        )
    for f in deduped.values():
        vr.add(f)

    snapshot = state.get("scoring_policy") or {"version": 0, "config": default_policy(settings).model_dump()}
    policy = ScoringPolicy.model_validate(snapshot["config"])
    final_findings = [_finding_to_dict(f) for f in vr.findings]
    ambiguous = bool(state.get("contract_ambiguous"))
    confidence = confidence_score(final_findings, policy, ambiguous)
    decision = route_decision(final_findings, confidence, policy)
    risk = assess_risk(state.get("bill", {}), final_findings, ambiguous, policy)

    audit = [{
        "event": "decision_made",
        "scoring_policy": snapshot,
        "risk_assessment": risk,
        "decision": decision,
        "confidence": confidence,
        "error_count": len(vr.errors),
        "warn_count": len(vr.warnings),
        "ts": _now(),
    }]
    logger.info("[%s] Stage=decide done decision=%s confidence=%.3f errors=%d warns=%d", bill_id, decision, confidence, len(vr.errors), len(vr.warnings))

    return {
        "confidence": confidence,
        "scoring_policy": snapshot,
        "risk_assessment": risk,
        "decision": decision,
        "audit": audit,
    }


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

    findings_for_llm = [
        {"severity": f["severity"], "message": f["message"]}
        for f in state.get("findings", [])
    ]

    deterministic_error_codes = HARD_STOP_CODES_FOR_LLM
    hard_errors = [
        f for f in state.get("findings", [])
        if f.get("severity") == "error" and f.get("code") in deterministic_error_codes
    ]
    reviewer_decision = state.get("reviewer_decision")
    if reviewer_decision:
        # A person decided; their decision and notes are the explanation, and a
        # slow or unavailable model must not delay applying it.
        verbs = {"approve": "approved", "dispute": "disputed", "reject": "rejected"}
        issues = [f["message"] for f in findings_for_llm if f["severity"] in ("error", "warn")]
        explanation = f"Reviewer {verbs.get(reviewer_decision, reviewer_decision)} the bill"
        explanation += f": {state['reviewer_notes'].strip()}" if (state.get("reviewer_notes") or "").strip() else "."
        if issues:
            explanation += f" Audit findings: {'; '.join(issues[:3])}"
        logger.info("[%s] Stage=finalize used the reviewer's decision as the explanation", bill_id)
    elif hard_errors:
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
