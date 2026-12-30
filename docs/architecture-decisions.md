# Architecture Decisions and Alternatives

## Current strategy at a glance

The current implementation is a modular monolith at the code level with separately deployable runtime processes. PostgreSQL owns truth, Neo4j owns traversal, Redis/Celery owns asynchronous delivery, LangGraph owns workflow sequencing/checkpoints, deterministic Python owns exact validation, and an LLM assists only with ambiguity.

This is a deliberate middle ground: production-shaped process boundaries without the operational cost of many independently versioned business microservices.

## Decision summary

| Decision | Current choice | Main reason |
|---|---|---|
| Exact validation | Python rules | Repeatable, testable, explainable |
| Ambiguity | Bounded LLM with fallback | Useful on messy language without delegating accounting |
| Business source of truth | PostgreSQL | Transactions, constraints, migrations, reporting |
| Relationship lookup | Neo4j projection | Natural multi-hop evidence traversal |
| Background execution | Celery + Redis | Work survives API request/process lifetime |
| Workflow state | LangGraph + PostgreSQL saver | Durable interrupt/resume semantics |
| Schema evolution | Alembic | Reviewable, ordered deployment changes |
| Runtime shape | Modular monolith + separate API/worker | Clear ownership with manageable operations |
| Demo | Deterministic synthetic portfolio | Safe, repeatable, comprehensive product exercise |

## Rules plus bounded AI

Chosen approach:

- Python calculates totals, tolerances, dates, charges, and weights.
- The model normalizes fuzzy names, chooses among allowed contracts, and writes explanations.
- Hard deterministic blockers skip model calls.
- Unavailable or malformed model output has a deterministic fallback.

Alternatives:

- **LLM-only audit:** flexible, but arithmetic and policy outcomes can vary and are difficult to prove. Not suitable for the control layer.
- **Rules-only audit:** maximally deterministic, but brittle for name variants, unstructured notes, and overlapping choices. A valid option for deployments that forbid external models; the current fallback path already supports degraded operation.
- **Classical similarity model:** embeddings or edit-distance matching can replace carrier-name LLM calls at lower cost. This is attractive once labelled aliases exist.

## PostgreSQL plus Neo4j

Chosen approach: retain normalized transactional state in PostgreSQL and project relationship data to Neo4j.

Alternatives:

- **PostgreSQL only:** recursive CTEs and indexed join tables reduce infrastructure. This may be the better choice until traversals become deep or highly connected. It also avoids dual-write/projection freshness concerns.
- **Neo4j only:** simplifies the number of stores but weakens conventional transaction/reporting/migration workflows for this product.
- **Event-sourced projection:** publish committed changes and build Neo4j asynchronously. This is the strongest long-term consistency model but adds a broker, consumers, replay, and lag monitoring.

Current limitation: graph refresh is imperative and not backed by a durable projection event stream. PostgreSQL remains authoritative whenever stores disagree.

## Celery rather than request background tasks

FastAPI background tasks are simple but disappear with an API process and compete with request capacity. Celery provides independent scaling, late acknowledgement, retry controls, and operational queue visibility.

Alternatives include Dramatiq/RQ for a smaller surface, or Kafka/Temporal for higher-throughput event processing and stronger workflow orchestration. Temporal could replace both Celery and LangGraph durability, but would be a significant architectural rewrite and offers less native graph/LLM state-machine ergonomics.

## PostgreSQL checkpoints

In-memory checkpointing is useful in tests but loses human-review state on restart. `AsyncPostgresSaver` keeps workflow threads next to the existing durable database boundary. A separate workflow database could isolate load at scale, but one PostgreSQL service is simpler today.

## Application schema ownership

Alembic exclusively owns application tables. LangGraph owns its own checkpoint tables via `setup()`. Runtime `create_all()` is intentionally absent because it cannot safely express production schema evolution.

## Confidence policy

The weighted-deduction model is understandable and easy to inspect, but it is heuristic. [Versioned tenant policies](scoring-policy.md) retain the existing defaults and separate routing from a configurable monetary-impact review score. Alternatives include:

- a policy matrix where specific code combinations map directly to decisions;
- a calibrated statistical model trained on reviewer outcomes;
- carrier-, lane-, or customer-specific thresholds;
- expected-loss optimization using invoice value and error cost.

The next mature step is to preserve rule findings while calibrating the routing policy on labelled history. A model should assist prioritization, not erase the underlying evidence.

## Tenant strategy

Tenant scope is carried through request dependencies, database queries, graph nodes, agent state, and worker payloads. This is necessary but not sufficient for a regulated production deployment.

Alternatives for stronger isolation:

- PostgreSQL row-level security with tenant session variables;
- separate schemas per tenant;
- separate databases and graph databases for high-value tenants.

Row-level security is the best next defense-in-depth step for a shared-database deployment.

## Authentication strategy

Workspaces own their accounts. Sign-up creates the company profile and first workspace admin; admins invite viewers, users, managers and admins. People sign in with email and password alone: an email belongs to exactly one account (a case-insensitive unique index), so the workspace is resolved from the account rather than typed in. This makes an email unusable in a second workspace, the accepted cost of a single-field sign-in; a person in two companies uses two addresses. Passwords are PBKDF2-SHA256 with 600,000 iterations. Sign-in issues an opaque random token valid for 12 hours; only its SHA-256 is stored, so a database read does not yield usable sessions, and logout, deactivation or a password reset revokes sessions server-side. A session is bound to its tenant and every route takes the tenant from the identity, so the `X-Tenant-ID` header can no longer select another workspace.

Opaque sessions were chosen over signed JWTs because revocation and live role changes matter more here than avoiding one indexed lookup per request. HTTP Basic is accepted only for the environment bootstrap identities (local development and seeding scripts), so the deliberately slow password hash runs once per sign-in rather than once per request. Bootstrap identities can be disabled with `BOOTSTRAP_AUTH_ENABLED=false`.

Roles are `viewer < user < manager < admin`. Users enter work (invoices, shipments, BOLs, corrections); managers make the decisions that change what is paid or what it is checked against (reviews, re-audits, dispute outcomes, carriers and contracts, master-data deletes); admins govern the workspace (team, company, sign-in policy, invoice deletion). Splitting entry from decision keeps the person who keyed an invoice from approving it on their own. Role checks live in the API; the UI mirrors them only to hide actions.

## Single sign-on through OpenID Connect

Any OpenID Connect provider can be configured per deployment. The authorization code flow with PKCE runs through the API; the ID token is verified locally against the provider's published keys (signature, issuer, audience, expiry, and a nonce bound to the login attempt), and only a verified email that belongs to an active account signs in, so the provider authenticates and FreightFlow still authorizes. Accounts are invited first, not created on first SSO sign-in, which keeps workspace membership an admin decision.

The callback hands the browser a one-time, 60-second ticket that the app exchanges for a session, so session tokens never appear in URLs, history or proxy logs. Login state and tickets are stored as hashes and consumed with a conditional update, which makes them single-use.

MFA is delegated to the identity provider rather than built in. A workspace admin can require SSO, which turns off password sign-in for everyone except workspace admins; admins keep it as a fallback so a provider outage or email mismatch cannot lock a workspace out. Service accounts for ERP integrations remain future work.

## JSON evidence and rate cards

JSON keeps heterogeneous rate cards and read-as-a-whole evidence flexible. It avoids premature nullable tables for every pricing shape.

The trade-off is weaker database constraints and harder analytics. Frequently queried rate-card fields should eventually move into versioned relational rows while raw source documents remain JSON/object storage.

## Decisions that should not be changed casually

- Do not move financial math into prompts.
- Do not make Neo4j the silent source of truth.
- Do not resume a review with a newly generated thread ID.
- Do not let workers perform destructive shared-graph rebuilds.
- Do not create application tables at runtime outside Alembic.
- Do not authorize by a tenant header alone.
- Do not log full model prompts or credentials by default.

## Audit context comes from PostgreSQL, in ingestion order

Facts that decide money (carrier, contracts, shipment, BOLs, earlier bills, duplicates) are read from PostgreSQL, the system of record, not from the Neo4j projection. "Earlier" means ingested earlier (`created_at`, then `id`). Before this, prior billed weight and duplicates came from the projection and depended on which worker finished first: the same batch could approve a re-bill in one run and hold it in the next.

Ingestion order makes outcomes reproducible without an advisory lock: the first claim on delivered weight wins, the later one is held. When two bills genuinely compete, a person rejects or withdraws one and re-audits the other. Neo4j still contributes supplemental anomaly findings; its outage is recorded and never blocks an audit.

## Every overcharge is held

Money is compared in rupees with an absolute tolerance (₹1 by default, accepting the exact or rupee-rounded expected value), not a relative percentage. A relative 2% tolerance silently paid rate creep and padded totals on large invoices. Overcharges are errors; undercharges are warnings, since the shipper is not harmed. GST is checked against the contracted rate, or the rates in force on the bill date. 12% ended on 22 September 2025: later bills charging it are errors, and a contract row still saying 12% gives a warning to update it instead of turning a valid 5% or 18% bill into an overcharge.

## Weight slabs are a rule, not a model choice

A lane may appear several times in a rate card, once per weight range. The slab follows the weight of the whole shipment (delivered weight once delivered, otherwise the larger of booked and delivered), because carriers price the load, not each invoice. Ranges may be given by starting weights alone. A weight no slab covers is reported as unpriced instead of being compared with a neighbouring slab. The model is asked only when several contracts still price the same lane, date and weight; asking it to pick slabs without the weight approved light-load rates on heavy loads.

## Extras and size are checked against our own record

An extra charge needs two facts: the contract agreed an amount, and the shipment records that the service was used. Amounts are per shipment, so a second bill cannot charge pickup again. Volumetric weight likewise uses the volume the shipper recorded, not dimensions printed on the invoice; otherwise the carrier would be both claimant and witness. Terms live on the contract, not on each rate row, because carriers quote them once for all lanes. Extra lines are JSON on the bill: they are always read with it and never queried alone.

## A bill has lines, and keeps their totals

A transporter's bill may cover a whole month, so each lorry receipt is a row in `freight_bill_lines` with its own shipment, weight and charges. GST and the total stay on the bill, where the transporter charges them. The bill's own charge and weight columns remain as the sum of its lines, which keeps lists, exports and metrics to one table; shipment and lane are filled on the bill only when every line shares them. The model's constructor always creates the lines, so no writer can store a bill without one.

## A finding says what is wrong, a settlement says what to pay

Finance needs an amount, not only a verdict. Each charge is placed as payable, disputed (above what was agreed), held (already billed, or another carrier's trip) or unverified (a named record is missing), and the four add up to the bill to the paisa. Weight not delivered, fuel on an overbilled base and GST on both are cut together, which a list of findings cannot show.

A long bill is judged by its weakest line rather than by adding up penalties, so forty lines with one warning each are treated like one. When lines disagree a person decides, and may approve the payable part. The remainder is reported as unpaid until the transporter issues a credit note, because an amount withheld is not yet an amount recovered. The bill is never approved automatically below its total.

## Idempotent workers and locked reviews

Tasks carry only identifiers. A worker claims a bill with a single conditional `UPDATE` (`pending`, or `processing` under its own task ID for redelivery), so duplicate deliveries do nothing. Transient infrastructure errors return the bill to `pending` and retry with backoff; other errors mark it `failed`, visible to operators, instead of leaving it stuck in `processing`.

A review takes a row lock, accepts exactly one decision, records the reviewer, and resumes the checkpointed thread with `Command(resume=...)`, so the review step runs and is audited. A resumed thread persists only the audit events created after the interrupt. After a human decision the explanation is written from the decision and notes, so a slow model never delays applying it.

## Money is NUMERIC; disputes have outcomes

Amounts are `NUMERIC(14,2)` (rates `NUMERIC(12,4)`); the ORM hands floats to rule code. Disputes close as a credit note (approved at a lower `approved_amount`), withdrawn (rejected) or upheld (approved in full), recording who resolved them. Recovered value is the credit-note difference plus withdrawn disputes; bills rejected at review are reported separately because they may be re-billed.

## OpenAI-only model adapter

One provider keeps the bounded model paths (fuzzy carrier names, overlapping contracts, explanations) simple to configure, test and observe. Every path has a deterministic fallback, names that differ only in formatting never reach the model, and the billed rate is never shown to the model when it chooses a contract.

## Identifiers are scoped per workspace

Carrier, contract, shipment, BOL and freight-bill identifiers come from customers' ERPs and TMSs, so two workspaces will legitimately use the same values. They are keyed by `(tenant_id, id)` and the foreign keys include the tenant, which also makes a cross-workspace reference impossible at the database level rather than only in application code. Globally unique keys were simpler but leaked existence (a `409` revealed that another workspace used an ID) and forced customers to rename their records.

## One container for the free hosted tier

The free hosted deployment (Render) runs the API and a single-process Celery worker in one container, because the platform offers no free background worker. The cost is shared CPU and memory and a worker that sleeps with the API. The container still fails as a unit: if either process exits, the start script stops the other and exits, so the platform restarts it instead of accepting bills that nothing processes. Migrations and checkpoint setup run in the same interpreter as the API before it listens. On a 0.1 CPU instance this roughly halves a cold start, because SQLAlchemy, the models and LangGraph are imported once, and the worker starts only after the API answers. Paid deployments should run the worker as its own service, as Compose does. The queue (free Key Value) is memory-only, so a restart loses every queued message. PostgreSQL already records what each bill still needs, so the API runs a recovery sweep instead of a transactional outbox: rows idle in `pending` past a short window, or in `processing` past a longer stall window, get their audit or reviewer-resume message again. Rows are locked `FOR UPDATE SKIP LOCKED`, and each republished row is touched so it waits another full window. A duplicate message is harmless because claims are atomic and resumes check status and thread. The cost is latency: lost work restarts after minutes, not seconds, and an audit genuinely running longer than the stall window could run twice.

## Abuse controls in the API process

The hosted service is public and offers a shared demo login, so limits live in the application rather than only at an edge the free tier does not provide. A pure ASGI middleware, outside CORS so a refusal still carries CORS headers, applies sliding-window budgets per client, a smaller one for writes, tighter ones for expensive endpoints (graph rebuild, demo reload, invoice ingest, policy preview), and a 2 MB body cap that also covers chunked bodies. Each request is counted twice: under the first `X-Forwarded-For` hop, which the Vercel proxy sets and a direct caller can forge, and under the last hop, which the platform's load balancer appends and nobody can forge, with a looser budget. Forging addresses therefore buys at most the network budget. Sign-in failures are counted per account and client, with a looser account-wide cap, so a stranger cannot lock an owner out. Invoice ingest has a daily quota per workspace, and the shared demo is capped in size and reset from scratch on a schedule.

The windows are process memory: they reset on restart and are per instance. That is correct for one instance and would need a shared store, such as Redis, before scaling out. Email verification at sign-up and a browser-bound SSO state are not yet implemented; see the roadmap.

