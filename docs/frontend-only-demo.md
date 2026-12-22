# Landing-Page Interactive Demo

The public landing page includes a small interactive demo in its **How it works** section. One click audits a batch of seven sample invoices from four carriers; the visitor sees what was billed, approved and held back, the overcharges stopped before payment, and each invoice's outcome, which opens to show its checks. It needs no account and makes no API call: every calculation runs in the visitor's browser on synthetic data, so it works while the hosted backend is asleep and costs nothing to serve.

It is not shown inside workspaces. Signed-in users work with their own data; the shared `demo/demo` workspace serves visitors who want to try the full product (see [Demo scenario catalogue](demo-scenarios.md)). Old `/#demo` links scroll to the section.

## Boundary

| Landing demo | Product |
|---|---|
| Seven fixed sample invoices in TypeScript | Invoices submitted by form or batch import, persisted by FastAPI |
| Deterministic TypeScript in the browser | Durable Celery and LangGraph workflow |
| Contracts and proof of delivery from local fixtures | Tenant-scoped evidence from PostgreSQL and the evidence graph |
| Overlapping contracts told apart by the shipment's booked service | The model may choose only among graph-supplied contracts, with a deterministic fallback |
| Nothing is stored; refreshing discards the run | Decisions, evidence, audit events and checkpoints are stored |

The demo states that it uses sample data processed in the browser, so it cannot be mistaken for live processing.

## Flow

```mermaid
flowchart LR
    RUN[Visitor presses Audit 7 invoices] --> EACH[Each invoice: duplicate, contract, rate, weight vs proof of delivery, fuel surcharge, GST, total]
    EACH --> ROUTE{Routing, as in the product}
    ROUTE -->|Already paid| REJ[Rejected]
    ROUTE -->|Weight overbilled| DIS[Disputed]
    ROUTE -->|Any other error| HELD[Held for review]
    ROUTE -->|Clean| OK[Approved]
```

Invoices are marked audited one at a time (all at once when the visitor prefers reduced motion). The summary then shows billed, approved and held-back value and the overcharges stopped, and the first invoice that needs attention opens. Overcharges include fuel surcharge and GST on the excess; a rejected duplicate counts in full.

## Scenarios

| Sample invoice | Control path | Outcome |
|---|---|---|
| Clean invoice | One contract; every check passes | Approved |
| Two contracts on one lane | AI picks the contract matching the booked service; amounts checked by rules | Approved |
| Weight overbilled | 1,150 kg billed, 890 kg on proof of delivery | Disputed |
| Rate above contract | ₹14.20/kg billed, ₹12.80/kg contracted | Held for review |
| GST mismatch | 18% charged on a 12% contract | Held for review |
| Total doesn't add up | Total exceeds base + fuel surcharge + GST | Held for review |
| Duplicate | Bill number already paid | Rejected |

## Code

- Sample invoices, contracts, checks, routing and the summary: `frontend/src/demo/demoEngine.ts`.
- Presentation: `frontend/src/features/landing/WorkflowDemo.tsx`, loaded lazily so it does not enlarge the landing page's first paint.

Keep every name and identifier synthetic, and update the engine together with this table when production decision rules change.
