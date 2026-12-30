# API

Every business endpoint needs `Authorization: Bearer <token>` (or HTTP Basic for the demo identity) and is scoped to the caller's workspace. Lists return `{items, total, limit, offset}` (`limit` up to 500). The full contract is served as OpenAPI at <http://localhost:8000/docs>.

## Sign in

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email": "demo", "password": "demo"}' | python3 -c 'import sys, json; print(json.load(sys.stdin)["token"])')

curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/session
```

The shared demo login also accepts HTTP Basic (`curl -u demo:demo -H 'X-Tenant-ID: demo' ...`). Workspace users always sign in for a bearer token. Sessions last 12 hours and are bound to their workspace; a session sent with another workspace's `X-Tenant-ID` gets `403`.

## Roles

| Role | Can |
|---|---|
| Viewer | Read invoices, records and analytics |
| User | Also enter invoices (form and import), shipments and BOLs, and correct held invoices |
| Manager | Also decide exceptions, re-audit, resolve disputes and maintain carriers, contracts and shipments, including deletes |
| Workspace admin | Also manage the team, company, partner firms and sign-in policy, delete invoices and run admin tools |

The shared demo signs in as workspace admin, but cannot change the team, company profile, sign-in policy, partner firms or scoring policy, or delete all data (`403`).

## Limits

Requests are rate limited per client (`429` with `Retry-After`; health checks are exempt): 600 a minute, 120 writes a minute, with smaller budgets for ingest, bulk actions, scoring previews and demo resets. Bodies over 2 MB get `413`. A workspace adds at most 2,000 invoices per 24 hours, and the shared demo holds at most 1,000.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/auth/signup`, `/auth/login`, `/auth/logout` | Create a workspace, sign in with email and password, sign out |
| `GET` | `/auth/oidc/config`, `/auth/oidc/start`, `/auth/oidc/callback` | Single sign-on discovery and redirects |
| `POST` | `/auth/oidc/exchange` | Trade the one-time SSO ticket for a session |
| `GET` | `/session` | Read the signed-in identity, role and workspace |
| `GET/POST` `PATCH/DELETE` | `/users`, `/users/{id}` | Team members and roles (admin) |
| `POST` | `/freight-bills` | Ingest one bill or an array (at most 500) and queue work |
| `GET` | `/freight-bills` | Filter by `status` (comma list), `q`, `carrier_id`, `shipment_reference`, `date_from`, `date_to`; `sort` such as `-created_at` |
| `GET` | `/freight-bills/export.csv` | Every bill matching the same filters as CSV, streamed with no row limit; `layout=invoices` (default), `payment` (approved-for-payment file with how and when each bill was approved) or `lines` (a row per lorry receipt with its result, amounts and reasons) |
| `GET/PATCH/DELETE` | `/freight-bills/{id}` | Read full evidence; correct a held, rejected or failed bill (re-audits it); delete |
| `POST` | `/freight-bills/{id}/reaudit` | Run a fresh audit |
| `POST` | `/review/{id}` | Submit `approve`, `approve_payable`, `dispute` or `reject` (`409` if already decided) |
| `POST` | `/freight-bills/{id}/resolve-dispute` | Close a dispute: `credit_note` (with `approved_amount`), `withdrawn` or `upheld` |
| `GET` | `/freight-bills/{id}/audit` | Ordered audit events with their actor |
| `GET/POST`, `GET/PATCH/DELETE` | `/carriers`, `/contracts`, `/shipments` and `/{id}` | Master data; lists take `q`, `status`, `carrier_id` and `date_from`/`date_to` (onboarded, in force, shipped); deletes that would orphan records return `409` |
| `POST` | `/freight-bills/bulk` | `approve`, `approve_payable`, `dispute`, `reject`, `reaudit` (manager) or `delete` (admin) up to 200 `ids`, with a result per id |
| `POST` | `/carriers/bulk`, `/contracts/bulk`, `/shipments/bulk` | `delete` or `set_status` up to 200 `ids` with the single-record rules |
| `POST`, `PATCH/DELETE` | `/shipments/{id}/bols`, `/bols/{id}` | Bills of lading |
| `GET/PUT` | `/company` | Workspace company profile and audit partner |
| `GET/POST`, `PATCH/DELETE` | `/partner-firms`, `/partner-firms/{id}` | Audit partner firms |
| `GET` | `/metrics` | Counts plus billed, approved, held (of which disputed), recovered and rejected value, automation rate, backlog age, top exceptions, carrier and lane totals, monthly and 30-day series; `date_from`, `date_to` (bill date) and `carrier_id` filter every figure |
| `GET/PUT` | `/scoring-policy` | Active scoring policy; preview and history endpoints are described in [Scoring policy](scoring-policy.md) |
| `GET` | `/review-queue` | Oldest-first review cases (kept for API clients) |
| `POST` | `/admin/rebuild-graph` | Rebuild the workspace projection |
| `POST` | `/admin/demo/load` | Load and queue the 120-bill demo (in the shared demo: a full reset) |
| `DELETE` | `/admin/demo` | Remove only demo-prefixed records (not in the shared demo) |
| `DELETE` | `/admin/data?confirm=DELETE_ALL` | Remove all of the workspace's application data |
| `GET` | `/health`, `/health/db`, `/health/graph` | Liveness and dependency probes |

## Examples

### Ingest a bill

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://localhost:8000/freight-bills \
  -H 'Content-Type: application/json' \
  -H 'X-Correlation-ID: import-2026-08-17-001' \
  -d '{
    "idempotency_key": "erp-freight-2026-00821",
    "carrier_id": "TR-DECCAN",
    "carrier_name": "Sample Deccan Carriers",
    "bill_number": "DC-1190",
    "bill_date": "2026-10-13",
    "lr_number": "DC-77131",
    "shipment_reference": "TRIP-2003",
    "lane": "HYD-PNQ",
    "billed_weight_kg": 1400,
    "rate_per_kg": 7.2,
    "billing_unit": "kg",
    "base_charge": 10080,
    "fuel_surcharge": 907.2,
    "gst_amount": 1977.7,
    "total_amount": 12964.9
  }'
```

`TR-DECCAN` and `TRIP-2003` come from the sample data in `seed_data.json`; use records from your own workspace. The response is `202 Accepted`. Keep the returned `X-Correlation-ID` to trace the bill across API and worker logs.

Extra lines before GST go in `extra_charges`, for example `[{"type": "pickup", "amount": 150}]`, and count towards `total_amount`. Types: `pickup`, `delivery`, `loading`, `unloading`, `docket`, `detention`, `toll`, `insurance`, `other`.

Contracts state what is payable: `extra_charges` with an `amount` per shipment and `always`, `volumetric_divisor` in cm³ per kg, and one `rate_card` row per weight slab (`min_weight_kg`, `max_weight_kg`). Shipments record what happened: `extra_services` and `volume_m3`.

A bill for many lorry receipts sends `lines` (up to 500) in place of the shipment, lane, weight and charge fields. GST and the total stay on the bill:

```json
{
  "carrier_id": "TR-WEST", "carrier_name": "Sample Western Roadways",
  "bill_number": "WR/2026/OCT", "bill_date": "2026-10-31",
  "lines": [
    {"lr_number": "LR-7781", "vehicle_number": "MH12AB1234", "shipment_reference": "SHP-1", "lane": "DEL-BLR",
     "billed_weight_kg": 850, "rate_per_kg": 15, "base_charge": 12750, "fuel_surcharge": 1020},
    {"lr_number": "LR-7790", "shipment_reference": "SHP-2", "lane": "DEL-BLR",
     "billed_weight_kg": 400, "rate_per_kg": 15, "base_charge": 6000, "fuel_surcharge": 480}
  ],
  "gst_amount": 3645, "total_amount": 23895
}
```

`GET /freight-bills/{id}` returns every bill's `lines`, one for a single shipment. After the audit each has an `outcome` (`pay`, `pay_agreed`, `hold`, `cannot_verify`), its `payable_amount`, `disputed_amount`, `held_amount` and `unverified_amount`, and the same split for each charge with the reason and any missing record. `evidence.settlement` has the bill's amounts, GST included; the four always add up to `total_amount`. `PATCH` with `lines` replaces them all.

### Submit a review

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST \
  -H 'Content-Type: application/json' \
  http://localhost:8000/review/FB-EXAMPLE \
  -d '{
    "reviewer_decision": "approve",
    "reviewer_notes": "Contract and delivery evidence verified."
  }'
```

`approve_payable` approves only the payable amount: `approved_amount` is then below `total_amount`, and the rest is unpaid, not counted as recovered. It is refused when all or nothing is payable.

The bill must currently be `awaiting_review`; a second, concurrent decision receives `409`.
