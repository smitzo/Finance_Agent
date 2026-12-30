# Important Code Paths

This guide identifies methods that define product behavior. Small serializers and UI presentation helpers are intentionally omitted.

## API and authorization

| Method | Responsibility | Important invariant |
|---|---|---|
| `app.auth.require_current_user` | Resolves a bearer session (or a bootstrap Basic identity) to user, role and tenant | A session is bound to its tenant; a different `X-Tenant-ID` is `403`; role and status changes apply to live sessions |
| `app.auth.current_tenant` | The tenant every route queries | Always the caller's own tenant, never read from the header directly |
| `app.auth.require_user` / `require_manager` / `require_admin` | Role gates on mutating routes | Viewer < user < manager < admin |
| `app.api.accounts_routes.signup` / `login` | Workspace creation and email sign-in | One account per email; the workspace ID is derived from the company name; only token hashes are stored |
| `app.api.sso_routes` / `app.services.oidc` | OpenID Connect start, callback and ticket exchange | PKCE, verified ID token and email; single-use state and tickets; tokens never in URLs |
| `app.api.routes._ingest_one_bill` | Validates workflow, ID, idempotency, duplicate state, persists, and optionally queues | Commit happens before enqueue |
| `app.api.routes.ingest_freight_bill` | Supports one bill or independent bulk outcomes | One invalid bulk item does not erase accepted items |
| `app.api.routes.submit_review` | Accepts one locked, attributed decision and queues a resume | A concurrent second decision gets `409` |
| `app.api.routes.correct_freight_bill` | Edits a held, rejected or failed bill and re-audits it | Field-level `bill_edited` audit entry; commit before enqueue |
| `app.api.routes.resolve_dispute` | Closes a dispute as credit note, withdrawn or upheld | Credit note must be above 0 and below the billed total |
| `app.api.records_routes` | Carriers, contracts, shipments, BOLs, company, partner firms | Deletes that would orphan records return `409` naming the dependants |
| `metrics_service.get_metrics` | Workspace KPIs in SQL | Value definitions are documented in the module |
| `app.api.routes.load_and_process_demo_data` | Loads, projects, and queues the demo | Uses the same worker path as real intake |

## Service and persistence layer

| Method | Responsibility | Important invariant |
|---|---|---|
| `freight_service.create_bill` | Creates the ORM row and preserves unknown input fields in evidence | Only allow-listed fields reach ORM constructor |
| `freight_service.find_by_idempotency_key` | Finds retry-equivalent work | Key is scoped by tenant and workflow |
| `freight_service.find_duplicate_bill` | Intake and edit duplicate guard | Same rule as the audit (`duplicates.CarrierIdentity`) |
| `duplicates.CarrierIdentity` | Decides whether two bills come from the same carrier | Equal IDs when both are known; otherwise `carrier_name_key` of the printed or on-record name (M/s, Pvt Ltd, case and punctuation ignored) |
| `freight_service.adopt_matched_carrier` | Stores the carrier the audit matched from the printed name | Never over a bill from that carrier holding the same number; a re-audit clears it to match afresh |
| `freight_service.persist_result` | Writes findings, evidence, decision, status, and audit events | Interrupted workflows become `awaiting_review` |
| `freight_service.apply_reviewer_decision` | Records reviewer input under `SELECT ... FOR UPDATE` and returns the bill to processing | Review metadata and reviewer are persisted before resume enqueue |
| `freight_service.reset_for_reaudit` | Clears the previous outcome and returns a bill to `pending` | Refuses bills in flight, except pending bills idle for 2 minutes (lost queue message) |
| `audit_context.load_audit_context` | Reads carrier, contracts, shipment, BOLs, earlier bills and duplicates from PostgreSQL | "Earlier" means ingested earlier (`created_at`, `id`); rejected bills never count |
| `demo_data_service.build_demo_dataset` | Builds deterministic synthetic reference and bill data | No external or real customer data |
| `demo_data_service.clear_demo_data` | Removes demo-prefixed records in dependency order | Non-demo records remain untouched |

## Agent execution

| Method | Responsibility | Important invariant |
|---|---|---|
| `worker.tasks.enqueue_bill` | Sends a new audit to Celery | API does not execute the graph |
| `execution.claim_bill` | Atomically moves a `pending` bill to `processing` | Duplicate or redelivered tasks for finished bills do nothing |
| `execution.process_agent_for_bill` | Loads the bill from PostgreSQL, creates a unique durable thread, runs the graph, persists the outcome | Transient errors return the bill to `pending` for a retry; others mark it `failed` |
| `execution.resume_agent_for_bill` | Resumes with `Command(resume=...)` | Uses the exact thread stored on the bill; persists only events created after the interrupt |
| `checkpoint.initialize_agent_runtime` | Opens process-local psycopg pool and compiles graph | Pool is reused within one worker child only |
| `checkpoint.setup_checkpoint_schema` | Creates/upgrades LangGraph tables | Runs once before workers start |
| `checkpoint_cleanup.forget_threads` / `prune_orphaned_threads` | Deletes checkpoints no bill needs: after a final decision (worker), on re-audit, bill delete and data removal, and hourly from the recovery loop | Threads of pending, processing and awaiting-review bills are kept; claims commit the thread ID before the graph writes |
| `agent.build_agent` | Declares nodes, edges, and conditional routing | `flag` is the only decision routed to interrupt |

## Agent nodes

| Node | Inputs used | Outputs produced |
|---|---|---|
| `load_context` | Bill, tenant, PostgreSQL context, graph facade | Carrier, contracts, shipment, BOLs, earlier bills and their weight, duplicates, supplemental graph anomalies |
| `validate` | Bill and loaded evidence | Contract-independent deterministic findings, each line's on its own |
| `resolve_ambiguity` | Candidate contracts and blocker findings | Chosen contract, ambiguity note, contract-dependent findings |
| `decide` | De-duplicated findings and thresholds | Confidence, `auto_approve`, `flag`, `dispute`, or `reject`, and the amounts from `settlement.py` |
| `human_review` | Bill ID, confidence, preliminary decision | Durable interrupt and reviewer input |
| `finalize` | Final decision and findings | Explanation (from the reviewer's decision after a review, otherwise template or model) and final audit event |

## Validation methods

`app/agent/rules.py` is the finance-control boundary:

- `check_duplicate`
- `check_carrier_known`
- `check_shipment_carrier`
- `check_lorry_receipt`
- `check_bill_date`
- `check_contract_active`
- `check_rate`
- `check_gst`
- `pick_rate_row` and `rate_missing_for_weight`
- `check_min_weight`
- `check_fuel_surcharge`
- `check_base_charge`
- `check_extra_charges` and `agreed_extras`
- `check_weight_vs_bol`
- `check_uom_mismatch`
- `check_total_amount`
- `compute_confidence`

These functions return structured `Finding` values and do not call external services. Money is compared in rupees: a difference within the configured absolute tolerance (₹1 by default, accepting either the exact or the rupee-rounded expected amount) matches; any larger overcharge is an error and any undercharge a warning. Weight allows 2% (at least 1 kg, at most 10 kg), or 0.5% on loads over 2,000 kg, against delivered BOL weight minus weight billed on earlier bills. Full-truckload contracts are priced per truck (`rate_per_unit × ceil(weight / capacity)`).

`app/agent/settlement.py` turns the same rules into amounts: `settle_line` places each charge as payable, disputed, held or unverified, and `settle_bill` adds GST and any part of the total nothing explains. A new rule that stops payment needs its place there.

## Graph methods

`GraphService` is the backend-neutral facade. The audit reads its decision-relevant context from PostgreSQL; from the graph it uses only `detect_anomalies_for_bill` for supplemental findings, and a projection outage never blocks an audit.

`MemoryGraphBackend` supports fast unit tests and restricted local runs. `Neo4jGraphBackend` owns constraints, Cypher projection, relationship traversal, and graph-native anomaly queries.

## LLM methods

The adapter is OpenAI-only (`AsyncOpenAI` with a timeout, bounded retries and JSON mode where needed).

- `normalize_carrier_name`: resolves names that match once case, punctuation, `M/s` and legal suffixes are ignored without the model; otherwise asks the model and accepts only a known carrier ID.
- `resolve_ambiguous_contract`: asks for one candidate ID, given the shipment weight but not the billed rate; falls back to the lowest rate on unavailable or invalid output.
- `generate_explanation`: converts structured findings into operator text for non-automatic outcomes; falls back to a deterministic summary.
- `_call_llm`: controls debug logging, handles errors, and enforces the circuit breaker.

Prompts receive only the evidence needed for their bounded task. Debug payload logging is off by default because prompts may contain business data.

## Safe modification checklist

Before changing a critical method, verify:

1. tenant scope remains explicit;
2. exact finance logic stays deterministic;
3. API execution remains short and enqueue-only;
4. workflow state can survive restarts;
5. evidence and audit events remain reconstructable;
6. old idempotent requests retain their semantics;
7. migration and model changes stay synchronized;
8. the demo and focused tests cover the new branch.
