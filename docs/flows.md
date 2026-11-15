# Functional and Technical Flows

## Functional flow

```mermaid
flowchart TD
    A[Bill arrives] --> B[Validate required fields]
    B --> C{Previously accepted?}
    C -->|Same idempotency key| D[Return existing bill]
    C -->|Duplicate invoice| E[Reject intake with conflict]
    C -->|New bill| F[Queue audit]
    F --> G[Join carrier, contract, shipment and BOL evidence]
    G --> H[Run exact audit rules]
    H --> I{Ambiguous context?}
    I -->|Yes, safe to continue| J[Bounded AI resolution or deterministic fallback]
    I -->|No| K[Score and decide]
    J --> K
    K -->|Approve, dispute, reject| L[Persist final decision]
    K -->|Flag| M[Pause in review queue]
    M --> N[Reviewer decides]
    N --> L
    L --> O[Metrics, evidence and audit trail available]
```

### Operator journey

1. Create a workspace (or sign in with email, password or SSO) and invite users, managers and viewers.
2. Record carriers, contracts with lane rate cards, and shipments with their BOLs.
3. Add a bill on the intake form, import a CSV/JSON batch, or load the synthetic demo.
4. Clean bills are approved in the background; the overview shows billed, approved, held and recovered value.
5. Work the exceptions queue: each paused bill shows why it paused, its findings and evidence. Approve, dispute or reject with notes.
6. Correct a held, rejected or failed bill when the carrier or data entry was wrong; it is re-audited automatically.
7. When the carrier responds to a dispute, record a credit note, withdrawal or upheld charge.
8. Export the approved register for payment.

## Technical intake flow

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Queue as Redis/Celery
    participant Worker

    Client->>API: POST /freight-bills + Bearer session
    API->>API: authenticate, take tenant from identity, check user role, validate, bind correlation ID
    API->>DB: check ID, idempotency key, duplicate
    API->>DB: insert bill + bill_ingested audit event
    DB-->>API: commit
    API->>Queue: enqueue process_bill(bill_id, tenant_id, correlation_id)
    API->>DB: persist Celery task ID
    API-->>Client: 202 Accepted + X-Correlation-ID
    Queue-->>Worker: deliver task
```

For bulk intake, each accepted item is committed through the same service logic and then enqueued independently. Invalid or duplicate items are reported without discarding unrelated accepted items.

## Technical agent flow

```mermaid
sequenceDiagram
    participant Worker
    participant DB as PostgreSQL
    participant Graph as Neo4j
    participant LG as LangGraph
    participant Model as OpenAI

    Worker->>DB: atomically claim pending bill, store thread/task IDs
    Worker->>DB: load the bill
    Worker->>Graph: add current bill node (best effort)
    Worker->>LG: start durable thread
    LG->>DB: load carrier/contracts/shipment/BOLs and earlier-ingested bills
    LG->>Graph: supplemental anomalies (skipped if unavailable)
    LG->>LG: run deterministic rules
    alt hard deterministic blocker
        LG->>LG: skip model calls
    else genuinely fuzzy name or overlapping contracts
        LG->>Model: bounded prompt
        Model-->>LG: carrier/contract choice
        LG->>LG: deterministic fallback if unavailable/invalid
    end
    LG->>LG: compute confidence and decision
    LG->>DB: persist result, evidence, and audit events
```

## Human-review resume flow

```mermaid
sequenceDiagram
    participant Agent as LangGraph
    participant CP as PostgreSQL checkpoint
    participant UI
    participant API
    participant Queue as Celery

    Agent->>CP: interrupt and persist state
    UI->>API: GET /freight-bills?status=awaiting_review
    API-->>UI: paused bills with issues
    UI->>API: POST /review/{id}
    API->>API: lock row, verify status and thread, record reviewer
    API->>Queue: enqueue resume_bill
    Queue->>Agent: Command(resume={decision, notes, reviewer})
    Agent->>CP: resume same thread
    Agent->>API: no synchronous callback
    Agent->>CP: persist final checkpoint
```

The worker also writes the final business result to normal PostgreSQL tables, adding only the audit events created after the interrupt. A checkpoint alone is not considered a completed product decision.

## Demo load flow

1. `POST /admin/demo/load` removes only demo-prefixed records for the current tenant.
2. It inserts synthetic company, partner, carrier, contract, shipment, BOL, bill, and audit records.
3. Each bill stores its demo category, scenario, and expected behavior in `evidence`.
4. The API rebuilds the tenant graph once.
5. All 120 bills are queued through the same Celery path as normal bills.
6. `DELETE /admin/demo` removes only the synthetic portfolio and rebuilds the tenant graph.

## Failure flow

- Validation failures return an HTTP error before persistence.
- Duplicate/idempotent behavior is resolved before queueing.
- Connection and timeout task failures retry with backoff up to three times.
- Unhandled agent errors move the bill to `awaiting_review`, add an `agent_error` audit event, and retain the exception message for operators.
- Provider quota/rate-limit failures open a process-local circuit breaker; deterministic processing continues.
- Health endpoints isolate API, database, and graph reachability.
