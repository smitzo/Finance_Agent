# Landing-Page Interactive Demo

The public landing page includes a small interactive demo in its **How it works** section. A visitor picks one of six sample invoices, runs the audit and watches the steps the product takes, the findings and the outcome. It needs no account and makes no API call: every calculation runs in the visitor's browser on synthetic data, so it works while the hosted backend is asleep and costs nothing to serve.

It is not shown inside workspaces. Signed-in users work with their own data; the shared `demo/demo` workspace serves visitors who want to try the full product (see [Demo scenario catalogue](demo-scenarios.md)). Old `/#demo` links scroll to the section.

## Boundary

| Landing demo | Product |
|---|---|
| Six fixed sample invoices from a JSON fixture | Invoices submitted by form or batch import, persisted by FastAPI |
| Deterministic TypeScript in the browser | Durable Celery and LangGraph workflow |
| Evidence derived from local scenario fixtures | Tenant-scoped evidence graph projected from PostgreSQL |
| Overlapping contracts resolved by a local closest-rate rule | The model may choose only among graph-supplied contracts, with a deterministic fallback |
| Nothing is stored; refreshing discards the run | Decisions, evidence, audit events and checkpoints are stored |

The demo states that it uses sample data processed in the browser, so it cannot be mistaken for live processing.

## Flow

```mermaid
flowchart LR
    PICK[Visitor picks a sample invoice] --> INTAKE[Invoice received]
    INTAKE --> QUEUE[Queued for audit]
    QUEUE --> GRAPH[Evidence matched: carrier, contracts, shipment, BOL]
    GRAPH --> RULES[Financial checks]
    RULES --> GATE{Overlapping contracts?}
    GATE -->|Yes| MODEL[AI assist chooses among graph results]
    GATE -->|No| DECISION
    MODEL --> DECISION[Decision and confidence]
    DECISION --> TRAIL[Recorded in audit trail]
```

Steps reveal one at a time (instantly when the visitor prefers reduced motion). Findings show once the financial checks finish; the outcome, its explanation and what happens next show once the decision is made.

## Scenarios

| Scenario | Control path | Outcome |
|---|---|---|
| Clean invoice | One carrier, contract, shipment and matching BOL | Approved automatically |
| Contract ambiguity | Two valid contracts cover the lane | Bounded contract choice, then approval |
| Weight overbilling | Billed weight exceeds connected BOL weight | Disputed with the carrier |
| Duplicate invoice | Bill number already exists in the workspace | Rejected |
| Inconsistent total | Total differs from base + surcharge + tax | Held for review |
| Unknown carrier | Carrier ID is absent from master data | Disputed until master data is corrected |

## Code

- Sample invoices: `frontend/demo/demo-bills.json`.
- Reference evidence, graph construction, controls and outcomes: `frontend/src/demo/demoEngine.ts`.
- Presentation: `frontend/src/features/landing/WorkflowDemo.tsx`, loaded lazily so it does not enlarge the landing page's first paint.

Keep every name and identifier synthetic, and update the engine together with this table when production decision rules change.
