# Edge Cases and Failure Handling

## Covered business cases

| Case | Current handling | Primary control |
|---|---|---|
| Repeated bill ID in the same workspace | Reject intake with conflict | PostgreSQL lookup |
| Same record ID in two workspaces | Both accepted and audited independently | Composite keys `(tenant_id, id)` |
| Retried idempotency key | Return previously accepted bill | Tenant/workflow unique key |
| Repeated carrier bill number, including reformatted (`KRW/25-26/001` vs `krw-25-26-001`) | Reject at intake or agent decision; the later-ingested bill is the duplicate | Normalized-number lookup in PostgreSQL |
| Imported file with several rows for one carrier and bill number | One bill with a line per row; GST and total may be given once, repeated, or split over the rows, and the reading that adds up is used | `billImport.ts` |
| Missing carrier ID, name differs only in formatting | Deterministic match | `match_carrier_exactly` |
| Missing carrier ID with similar name | Bounded fuzzy normalization | LLM service |
| Unparseable bill date | Hard error; contract checks cannot run | `check_bill_date` |
| Explicit unknown carrier ID | Deterministic error; skip ambiguity work | `check_carrier_known` |
| Bill from a carrier other than the shipment's | Error; a person decides, since subcontracting can be legitimate | `check_shipment_carrier` |
| No contract for carrier/lane | Error finding | `check_contract_active(None, ...)` |
| Expired/future contract | Error finding | ISO-date comparisons |
| Shipment names its contract | That contract is used; no ambiguity penalty | `resolve_ambiguity` |
| Rate changes with weight | The lane's slab covering the whole shipment's weight applies, also to part deliveries | `pick_rate_row` |
| No slab covers the weight | Error; nothing else on the rate card is compared | `rate_missing_for_weight` |
| Multiple active contracts | Filter by date and weight slab, then model or lowest-rate fallback (lowest rate without the model when only the price differs); penalty only if still ambiguous | `resolve_ambiguity` |
| Billed rate above contract | Error (any overcharge beyond `RATE_OVERCHARGE_TOLERANCE_PCT`, 0.25% by default) | `check_rate` |
| Billed rate below contract | Warning | `check_rate` |
| GST not at the contracted rate or a rate in force on the bill date | Error when overcharged; reverse charge and unverifiable cases are noted | `check_gst` |
| Contract GST rate has ended (12% from 22 Sep 2025) | Not enforced; a valid 5% or 18% bill gives a warning to update the contract | `check_gst` |
| Full-truckload contract | Base charge = rate per truck × trucks needed | `expected_base_charge` |
| Extra charge (pickup, loading, detention, ...) | Payable up to the agreed amount per shipment, across all its bills, and only when the shipment records the service unless the contract says it always applies | `check_extra_charges` |
| Billed by size | Accepted up to volume / contract divisor, using the volume on the shipment record; a volume claimed on the bill does not count | `volumetric_weight` |
| Minimum charge | Expected base is max(weight x rate, minimum) | `check_base_charge` |
| Revised surcharge | Select revised percentage on/after revision date | `check_fuel_surcharge` |
| FTL contract with kg bill | Use alternate kg rate when present; otherwise warn | `check_uom_mismatch` |
| Multiple BOLs | Sum actual weight | `check_weight_vs_bol` |
| Prior partial billing | Subtract the weight of bills ingested earlier on the shipment (not rejected) | PostgreSQL context plus weight rule |
| Shipment billed again under a new number | Error at any weight once earlier bills cover most of the billed weight; without a BOL the booked weight is used | `check_weight_vs_bol` |
| Two bills compete for the same delivered weight | The earlier-ingested claim wins; the later is held until a person rejects or withdraws one and re-audits the other | Ingestion order |
| Bill with many lorry receipts | Each line is audited alone; lines that disagree send the bill to a person, who can approve the payable part | `scoring.judge`, `settlement.py` |
| Same shipment twice in one bill | The later line is held as already billed | `load_audit_context` |
| Lorry receipt billed again, no shipment on record | Held; compared per carrier without punctuation | `check_lorry_receipt` |
| Held line billed again after a part payment | Payable: a line paid ₹0 no longer claims its shipment | `_claim` |
| Many lines with overlapping contracts | At most 10 model choices per bill, then the lowest agreed rate | `resolve_ambiguity` |
| Missing BOL | Warning and confidence reduction | `check_weight_vs_bol` |
| Overbilled weight | Hard error/dispute | Rule plus graph anomaly |
| Underbilled weight | Warning | Weight rule |
| Inconsistent total (beyond ₹1) | Hard error; skip model (lines of a long bill are still checked) | `check_total_amount` |
| Model unavailable | Deterministic fallback or no fuzzy match; reviewed bills never wait on the model | LLM service |
| Model quota storm | Open cooldown circuit | Process-local circuit breaker |

## Infrastructure failures

| Failure | Current behavior | Recommended operational response |
|---|---|---|
| API restart after enqueue | Worker continues | Trace with correlation ID |
| Worker loss during task | Late-acked task is re-delivered; its own task ID may re-claim the bill | Trace with correlation ID |
| Redis unavailable | Enqueue fails; bill may remain pending | Re-audit re-queues a pending bill idle for 2 minutes; implement an outbox |
| Transient database or network error in a worker | Bill returns to `pending` and the task retries with backoff | Watch `agent_retry_scheduled` events |
| Non-transient agent error | Bill becomes `failed` with the error recorded | Correct or re-audit from the UI |
| PostgreSQL unavailable | Health fails and processing cannot commit | Fail closed; restore database connectivity |
| Neo4j unavailable | Audits continue from PostgreSQL; supplemental graph anomalies are skipped and recorded | Alert and rebuild the projection |
| LLM unavailable | Exact checks continue | Review increased unresolved/fuzzy cases |
| Review delayed | Durable checkpoint remains | Track queue age and service-level objective |
| Duplicate task delivery | Atomic claim; the second task is skipped | None |
| Concurrent reviews of one bill | Row lock; exactly one is accepted, the other gets `409` | None |

## Validation gaps to address

These are current limitations, not implemented safeguards:

- Bill dates are normalized to ISO at intake and master-data dates are validated by the API, but rows loaded directly into the database are trusted.
- Detention per day, and extra charges that carry no GST or a different rate, are not modelled: one amount per shipment, taxed with the freight.
- Currency is implicit; cross-currency invoices and exchange-rate evidence are not modelled.
- GST is checked against the contracted rate or the rates in force on the bill date, not derived from place of supply, HSN/SAC or IGST/CGST split.
- Negative values are blocked on API intake, but seed/database paths rely on trusted data.
- Tolerances are global settings, not carrier-, lane- or rule-specific.
- MFA depends on the configured identity provider; password-only workspaces have none, and workspace admins keep password sign-in even when SSO is required.
- An email can belong to only one workspace account.
- A committed bill and its Celery message are not atomically coupled; re-audit recovers lost messages manually.
- Neo4j projection freshness has no stored watermark or reconciliation job.
- Bulk intake is bounded only by API request limits and per-item work; very large files need asynchronous import jobs.

## Recommended handling patterns

### Fail closed for money and identity

Unknown carrier, inconsistent total, unsupported workflow, missing tenant authorization, and malformed financial input should not be auto-approved.

### Degrade gracefully for optional intelligence

Model unavailability should never disable exact checks. Record the fallback used, reduce confidence when necessary, and route ambiguity to review.

### Make retries idempotent

Use idempotency keys at intake, unique event keys for audit writes, a processing lease/version on bills, and a transactional outbox for queue publication.

### Reconcile derived stores

Periodically compare PostgreSQL record counts/versions with Neo4j projection watermarks. Rebuild one tenant at a time without allowing workers to delete shared data concurrently.

### Test boundary values

For every tolerance or threshold, test immediately below, exactly at, and immediately above the boundary. Include zero/rounding, high-value invoices, multiple BOLs, prior billing, and provider-offline behavior.
