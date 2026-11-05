# FreightFlow operator app

React + TypeScript + Tailwind app for the FreightFlow freight-bill audit API.

## Run

```bash
npm ci
npm run dev
```

The app expects the FastAPI backend on `http://localhost:8000` and calls it through `/api` (proxied by Vite in development and by Nginx in the container).

Create a workspace from the landing page, or use a local bootstrap sign-in (`default` / `admin` / `admin`, `demo` / `demo` / `demo`). Vite dev mode and the Compose build list these on the sign-in screen; set `VITE_SHOW_DEV_ACCOUNTS=true` to list them in another build.

## Screens

- Landing page, workspace sign-up and sign-in
- Overview: value KPIs, setup progress, intake trend, exceptions and top exception reasons
- Intake: single invoice form and CSV/JSON batch import
- Invoices: searchable, filterable register with CSV export; invoice detail with findings, evidence, audit trail, review, correction, re-audit and delete
- Exceptions: oldest-first review queue and failed audits
- Disputes: open disputes and recorded outcomes (credit note, withdrawn, upheld)
- Approved: payable register with dispute outcomes
- Carriers, contracts (lane rate cards) and shipments (with BOLs)
- Analytics, team management and workspace settings
- Browser-only interactive demo (`#demo`)

Actions follow the signed-in role (viewer, reviewer, admin). Every screen supports light and dark themes and phone widths.
