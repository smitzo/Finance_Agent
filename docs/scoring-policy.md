# Scoring policy and review priority

Two independent scores serve different purposes. Routing confidence selects an agent decision using deterministic findings. Review risk prioritizes investigation; it never releases a hold or changes the agent decision. Neither score is a calibrated probability.

## Tenant policy and history

Settings → Scoring exposes the current configuration and policy history. All roles can read; only workspace admins can preview or activate. The default deductions remain error 0.25, warning 0.08, ambiguity 0.15. Default approval/dispute thresholds are 0.85/0.40; environment thresholds remain the fallback for tenants without an activated policy.

`GET /scoring-policy` returns active policy and defaults. `GET /scoring-policy/history` returns up to 50 versions (configurable limit, maximum 200). `PUT /scoring-policy` accepts `{config, expected_version, reason}`. Configuration rejects unknown fields, non-finite/out-of-range values, unordered bands, decreasing points and conflicting routing thresholds. The API validates the full configuration; the UI requires a preview before activation. Direct API clients are responsible for previewing first.

Activation serializes per tenant with a PostgreSQL transaction advisory lock and checks the expected version. Conflicting edits receive 409. Each immutable application-level version retains configuration, author, reason and timestamp; the newest version is active. Database administrators can still modify the underlying table.

The worker snapshots the policy at claim time, before running checks, and saves it in bill evidence. A retry or review resume retains this snapshot. Explicit re-audit clears scoring evidence and selects the current policy on the next claim. Historical scores are not silently recomputed. Old invoices without a score display “Not scored”. The static browser-only demo continues to illustrate its original default routing; it does not edit live workspace policies.

## Priority calculation

Risk is the sum of four contributions, capped at 100:

| Factor | Default points |
|---|---|
| Identified overcharge, INR | ≥0: 0; ≥100: 5; ≥1,000: 15; ≥10,000: 30; ≥100,000: 45; ≥1,000,000: 60 |
| Identified overcharge as share of invoice total | ≥0%: 0; ≥1%: 3; ≥5%: 5; ≥10%: 10; ≥25%: 20 |
| Highest finding severity | Error: 10; warning: 3; otherwise: 0 |
| Genuine contract ambiguity | 10 |

Each band contributes only the points for the highest satisfied minimum. First band must be 0 → 0. Amount bands use rupees, matching the current application; multi-currency conversion is not implemented.

Only positive overcharge amounts from error findings for base charge, fuel surcharge, extra charges and GST are added, plus positive arithmetic excess in the invoice total. Rate discrepancies are not added again because their monetary effect overlaps the base charge. Duplicate invoices expose their entire total, without adding component discrepancies again. The amount is capped at the invoice total. Findings are deduplicated by code, with the last check authoritative.

This is quantified evidence, not a complete calculation of recoverable loss: indirect tax/fuel effects of an excessive base, weight-only discrepancies and missing-contract exposure are not estimated. Unknown monetary exposure is null when issues or ambiguity exist but no positive amount was quantified; it is not presented as zero loss. A clean invoice has zero risk regardless of size.

For a ₹1 crore invoice, a single ₹10 base overcharge scores 10 (severity only), while ₹10 lakh scores 80 (60 amount + 10 percentage + 10 severity). Both still receive `flag` under the default routing policy. Two warnings retain the original 0.84 confidence and human-review routing. Even zero configured deductions cannot bypass duplicate rejection, weight disputes, review of unknown carriers, or the requirement for no errors before automatic approval.

## Preview and operational limits

`POST /scoring-policy/preview` accepts the candidate configuration and compares routing/risk on up to 200 recent scored audits in the current tenant. It uses saved findings and ambiguity evidence, not a rerun of database or model checks. Older evidence without the ambiguity flag is skipped. Baseline routing is reconstructed from the audit's original policy; reviewer overrides are not treated as the original agent decision. The response includes counts, changed outcomes and risk scores; it mutates neither bills nor policies. It measures differences, not accuracy.

The Exceptions screen defaults to descending risk, with oldest-first ties and unscored invoices last; operators can choose oldest first. `GET /freight-bills?sort=-risk_score` sorts before pagination. The legacy `/review-queue` retains oldest-first behavior. Policy snapshots and per-factor contributions are recorded in decision audit events and bill evidence.

Before using custom values for broader automation, evaluate them against confirmed reviewer/dispute outcomes, false approvals, unnecessary review volume and financial impact. Repeated-issue features, learned probability calibration, currency conversion and automatic policy optimization are not implemented.
