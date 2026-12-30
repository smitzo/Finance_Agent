# Low-Level Design

## Module structure

```mermaid
flowchart TD
    MAIN[app/main.py] --> ROUTES[app/api/routes.py]
    ROUTES --> AUTH[app/auth.py]
    ROUTES --> FREIGHT[app/services/freight_service.py]
    ROUTES --> DEMO[app/services/demo_data_service.py]
    ROUTES --> GRAPH[app/services/graph_service.py]
    ROUTES --> TASKS[app/worker/tasks.py]

    TASKS --> EXEC[app/agent/execution.py]
    EXEC --> CHECKPOINT[app/agent/checkpoint.py]
    CHECKPOINT --> AGENT[app/agent/agent.py]
    AGENT --> RULES[app/agent/rules.py]
    AGENT --> LLM[app/agent/llm_service.py]
    AGENT --> GRAPH
    EXEC --> FREIGHT

    FREIGHT --> ORM[app/models/db_models.py]
    DEMO --> ORM
    GRAPH --> ORM
```

## Relational data model

```mermaid
erDiagram
    PARTNER_FIRMS ||--o{ COMPANIES : advises
    COMPANIES ||--o{ APP_USERS : employs
    CARRIERS ||--o{ CARRIER_CONTRACTS : has
    CARRIERS ||--o{ SHIPMENTS : carries
    CARRIER_CONTRACTS ||--o{ SHIPMENTS : governs
    SHIPMENTS ||--o{ BILLS_OF_LADING : proves
    FREIGHT_BILLS ||--o{ AUDIT_LOGS : records
    FREIGHT_BILLS ||--|{ FREIGHT_BILL_LINES : "bills one LR each"
    SHIPMENTS |o..o{ FREIGHT_BILL_LINES : "named by"

    FREIGHT_BILLS {
      string id PK
      string tenant_id
      string workflow_type
      string idempotency_key
      string carrier_id
      string bill_number
      string shipment_reference
      enum status
      numeric total_amount
      numeric approved_amount
      float confidence_score
      string decision
      json evidence
      string thread_id
      string correlation_id
      string celery_task_id
      string reviewed_by
      string resolution
      string resolved_by
      int line_count
    }

    FREIGHT_BILL_LINES {
      int line_number PK
      string lr_number
      string shipment_reference
      string lane
      float billed_weight_kg
      numeric base_charge
      numeric fuel_surcharge
      json extra_charges
      string outcome
      numeric payable_amount
      numeric disputed_amount
      numeric held_amount
      numeric unverified_amount
      json charges
    }
```

`USER_SESSIONS` stores the SHA-256 of each bearer token with its tenant, user, role snapshot, expiry and revocation time. `APP_USERS` holds tenant-bound accounts with `viewer`, `user`, `manager` or `admin` roles; `lower(email)` is unique across workspaces because people sign in by email alone. `AUTH_HANDOFFS` holds hashed, single-use OIDC login state (10 minutes) and SSO tickets (60 seconds). `COMPANIES.sso_required` turns off password sign-in for non-admins.

Every business query is scoped by `tenant_id`, taken from the caller's identity. Carriers, contracts, shipments, BOLs and freight bills are keyed by `(tenant_id, id)`, and every reference between them includes the tenant, so workspaces can reuse identifiers from their own ERP and a row can never point at another workspace's record. Server-generated identifiers (companies, partner firms, users, sessions) remain globally unique random values.

## Graph projection

```mermaid
flowchart LR
    C[Carrier] -->|HAS_CONTRACT| CC[Contract]
    CC -->|COVERS_LANE<br/>rate data on edge| L[Lane]
    C -->|HAS_SHIPMENT| S[Shipment]
    CC -->|HAS_SHIPMENT| S
    S -->|HAS_BOL| B[BOL]
    FB[FreightBill] -->|REFERENCES| S
```

All graph nodes contain `tenant_id`; Neo4j uniqueness constraints use `(tenant_id, id)`. The projection serves supplemental anomaly queries; the audit's carrier, contract, shipment, BOL, prior-bill and duplicate context is read from PostgreSQL.

## Agent state machine

```mermaid
stateDiagram-v2
    [*] --> LoadContext
    LoadContext --> Validate
    Validate --> ResolveAmbiguity
    ResolveAmbiguity --> Decide
    Decide --> Finalize: auto_approve / dispute / reject
    Decide --> HumanReview: flag
    HumanReview --> HumanReview: durable interrupt
    HumanReview --> Finalize: approve / approve_payable / dispute / reject
    Finalize --> [*]
```

The state includes the raw bill, tenant, resolved evidence, findings, confidence, decision, reviewer input, and accumulated audit events. `findings` and `audit` use LangGraph reducers to append node outputs. A bill with several lines keeps one evidence entry per line under `lines`, and its line findings carry the line number.

## Deterministic validation sequence

1. Duplicate number check against earlier-ingested bills, on normalized numbers.
2. Known-carrier check, and that the carrier is the one the shipment was booked with.
3. Bill-date check (unparseable dates are hard errors).
4. Internal total check: base + fuel + extra charges + GST (₹1 tolerance).
5. Supplemental graph anomaly findings.
6. Weight versus delivered BOL weight minus weight billed on earlier, non-rejected bills. A bill above the actual weight waits for step 9 when a contract may charge volumetric weight.
7. Skip model work if a duplicate, unknown carrier, invalid date, weight mismatch, or inconsistent total is already decisive.
8. Pick each contract's rate row by the shipment's weight, then select the shipment's contract, a single active contract, or resolve a genuine overlap (only that case reduces confidence).
9. Re-run contract-dependent date, weight-slab, rate, surcharge, base-charge (per kg or per truck), extra-charge, GST and UOM checks against the chosen contract.
10. De-duplicate findings by line and code, with the later contract-specific result winning.
11. Settle every charge, compute confidence and route the workflow.

Steps 2 (booked carrier), 6, 8 and 9 run for each line; the rest, GST included, for the whole bill.

## Persistence ownership

Alembic owns application tables through the migrations in `migrations/versions`. `AsyncPostgresSaver.setup()` owns the LangGraph checkpoint tables. Alembic excludes those tables from autogeneration so the two migration systems do not fight over ownership.

## Concurrency invariants

- The API never runs the agent in a request process.
- Each Celery prefork child reuses one asyncio event loop so async pools remain loop-bound.
- Each new processing attempt receives a unique `thread_id`; review resumes use the exact persisted thread.
- A bill is claimed with one conditional `UPDATE` (`pending`, or `processing` under the same task ID); any other delivery is skipped.
- Prior billed weight and duplicates consider only bills ingested earlier (`created_at`, `id`), so concurrent workers reach the same outcome in any order.
- A review locks the bill row (`SELECT ... FOR UPDATE`); exactly one decision is accepted per pause.
- A resumed thread persists only audit events created after its interrupt.
- API endpoints commit before publishing a task, so a worker never sees an uncommitted state.
- Shared Neo4j workers do not perform a full graph rebuild.
- A task stores its correlation ID and Celery task ID on the freight bill for reconstruction.
