# FreightFlow operator app

React + TypeScript + Tailwind app for the FreightFlow freight-bill audit API.

## Run

```bash
npm ci
npm run dev
```

The app expects the FastAPI backend on `http://localhost:8000` and calls it through `/api` (proxied by Vite in development and by Nginx in the container).

Create a workspace from the landing page, or use the demo login (email `demo`, password `demo`). Everyone signs in with email and password, or single sign-on when the API has OpenID Connect configured. Vite dev mode and the Compose build show the demo-login hint; set `VITE_SHOW_DEV_ACCOUNTS=true` to show it in another build.

## Screens

- Landing page, workspace sign-up, email sign-in and single sign-on
- Overview: value KPIs, setup progress, intake trend, exceptions and top exception reasons
- Intake: single invoice form and CSV/JSON batch import
- Invoices: searchable, filterable register with CSV export; invoice detail with findings, evidence, audit trail, review, correction, re-audit and delete
- Exceptions: oldest-first review queue and failed audits
- Disputes: open disputes and recorded outcomes (credit note, withdrawn, upheld)
- Approved: payable register with dispute outcomes
- Carriers, contracts (lane rate cards) and shipments (with BOLs)
- Analytics, team management (viewer, user, manager, workspace admin) and workspace settings, including the SSO policy
- Landing page with an in-browser interactive demo in its How it works section

Actions follow the signed-in role. Every screen supports light and dark themes and phone widths.
