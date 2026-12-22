# FreightFlow AI

FreightFlow AI is a multi-tenant freight-bill audit control tower. It validates carrier invoices against contracts, shipments, and bills of lading; uses bounded AI only for ambiguous context; and durably pauses uncertain cases for accountable human review.

The repository contains a React operations UI, FastAPI API, Celery worker fleet, Redis queue, PostgreSQL business state and LangGraph checkpoints, Neo4j evidence traversal, Alembic migrations, structured JSON logging, and a comprehensive synthetic demo.

Scoring controls are available under **Settings → Scoring** after applying migrations through `0009_scoring_policy` (`python -m alembic upgrade head`). Existing defaults are preserved; risk scores prioritize review without releasing payment holds. See [Scoring policy](docs/scoring-policy.md).

## Product capabilities

- Sign up a workspace, invite viewers, users, managers and workspace admins, and sign in with email and password or single sign-on (any OpenID Connect provider); sessions expire and are bound to the workspace.
- Maintain carriers, contracts with lane rate cards (per-kg or full-truckload, fuel-surcharge revisions, GST), shipments and their bills of lading.
- Ingest one bill, a bulk JSON array or a CSV batch, with optional idempotency keys.
- Check duplicates (including reformatted bill numbers), carrier identity, bill and contract dates, minimum weight and charge, rates, base charges, fuel surcharges, GST, delivered BOL weight against earlier bills, units, and totals. Any overcharge beyond rupee rounding is held; undercharges are warnings.
- Resolve carrier names that differ only in formatting deterministically, and use OpenAI only for genuinely fuzzy names and overlapping contracts, with deterministic fallbacks.
- Auto-approve clean bills, dispute or reject hard failures, and checkpoint review cases; correct, re-audit, delete and resolve disputes by credit note, withdrawal or upholding.
- Resume the exact paused workflow after API or worker restarts; worker claims are idempotent and reviews are locked and attributed.
- Inspect evidence, explanations, attributed audit history, value metrics (billed, approved, held, recovered), and correlation-aware logs.
- Present the processing architecture through a backend-free, browser-local interactive demonstration.
- Exercise 120 synthetic bills across clean, ambiguity, boundary, and failure scenarios.

### Start the complete stack

```bash
cp .env.example .env

# Optional: add an OpenAI key for fuzzy carrier names, contract overlaps and
# reviewer-facing explanations. Every exact check runs without it.
# OPENAI_API_KEY=...

docker compose up --build -d
docker compose ps
```

The first start builds both application images, applies every Alembic migration, initializes LangGraph checkpoint tables, loads reference seed data, and starts the API, worker, frontend, PostgreSQL, Redis, and Neo4j.

Open:

| Surface | URL |
|---|---|
| Product UI | <http://localhost:3000> |
| OpenAPI/Swagger | <http://localhost:8000/docs> |
| API health | <http://localhost:8000/health> |
| Neo4j Browser | <http://localhost:7474> |

### Choose a workspace

**Demo login:** sign in with email `demo` and password `demo`. It opens the `demo` workspace (filled with demo data on first sign-in) as workspace admin, so every screen is available. Because every visitor shares that workspace, the demo cannot change the team, company profile, sign-in policy, partner firms or scoring policy, or delete all data (`403`); invoices, reviews, records, scoring previews and **Use demo data** (which restores it) still work.

To use your own workspace, choose **Create a workspace** and enter your company name, your name, work email and a password. You become its workspace admin and invite people on the **Team** page. Everyone signs in with their email and password alone: an email belongs to one account, and the workspace comes from the account. Sessions last 12 hours, are stored only as hashes, and are bound to their workspace; a session sent with another workspace's `X-Tenant-ID` is refused with `403`.

| Role | Can |
|---|---|
| Viewer | Read invoices, records and analytics |
| User | Also enter invoices (form and import), shipments and BOLs, and correct held invoices |
| Manager | Also decide exceptions, re-audit, resolve disputes and maintain carriers, contracts and shipments, including deletes |
| Workspace admin | Also manage the team, company, partner firms and sign-in policy, delete invoices and run admin tools |

The only identity configured from the environment is the shared demo login, `demo` / `demo` (`DEMO_USERNAME` / `DEMO_PASSWORD`), which opens the demo workspace and cannot change workspace-wide settings; `BOOTSTRAP_AUTH_ENABLED=false` turns it off. There is no environment admin account: every admin is a workspace account. The demo-login hint on the sign-in screen appears in Vite dev mode and builds with `VITE_SHOW_DEV_ACCOUNTS=true`.

### Single sign-on

Set `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_REDIRECT_URI` (and `OIDC_CLIENT_SECRET` for a confidential client) to enable **Continue with SSO** on the sign-in screen; see `.env.example`. Register the redirect URI `<app origin>/api/auth/oidc/callback` with your provider and set `FRONTEND_URL` to the app origin. Sign-in uses the authorization code flow with PKCE; the ID token's signature, issuer, audience, expiry and nonce are verified and only a verified email that belongs to an active account signs in. People are invited on the **Team** page as usual and then use either method. A workspace admin can require SSO under **Settings → Sign-in**; members' passwords then stop working, while workspace admins keep password sign-in as a fallback. Multi-factor authentication is enforced by the identity provider.

Sign in from the command line and reuse the token:

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email": "demo", "password": "demo"}' | python3 -c 'import sys, json; print(json.load(sys.stdin)["token"])')

curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/session
```

The demo identity may also use HTTP Basic (`curl -u demo:demo -H 'X-Tenant-ID: demo' ...`), as the examples below do; workspace users always sign in for a bearer token.

## Run the comprehensive full-stack demo

Sign in with `demo` / `demo`; the shared demo workspace holds 120 invoices dated across 2025 and a five-person team (managers, users and a viewer) and is filled on first sign-in. Visitors share it, so it is reset completely (every row, not only demo records) at the first sign-in after `DEMO_RESET_HOURS`, and **Use demo data** resets it on demand at most once every two minutes for everyone. Wait for workers to drain the queue.

CLI equivalent:

```bash
curl -u demo:demo -X POST \
  -H 'X-Tenant-ID: demo' \
  -H 'X-Correlation-ID: demo-run-001' \
  http://localhost:8000/admin/demo/load

docker compose logs -f worker
```

The 120-bill portfolio contains:

| Cohort | Count | Coverage |
|---|---:|---|
| Deterministic baseline | 60 | Clean single-contract bills with complete evidence |
| AI-assisted ambiguity | 40 | 20 known-carrier contract overlaps and 20 fuzzy-carrier plus contract-overlap cases |
| Edge/control cases | 20 | Duplicate, rate, weight, total, surcharge, contract, missing evidence, UOM, minimum charge, and multi-BOL behavior |

Every bill records its demo scenario and expected behavior in `evidence`. The load response also returns cohort ID lists and a scenario catalogue. Without a model key, exact checks still run, carrier names that differ only in case, punctuation or legal suffixes still match, overlapping contracts use the lowest-rate fallback, and genuinely fuzzy carrier names may become unknown-carrier disputes.

See [Demo scenario catalogue](docs/demo-scenarios.md) for the complete matrix.

Check progress:

```bash
curl -u demo:demo \
  -H 'X-Tenant-ID: demo' \
  http://localhost:8000/metrics
```

Demo loading returns `202`; final distributions are meaningful after `pending` and `processing` are zero.

Remove only synthetic records:

```bash
curl -u demo:demo -X DELETE \
  -H 'X-Tenant-ID: demo' \
  http://localhost:8000/admin/demo
```

## How the system works

```mermaid
flowchart LR
    UI[React + Nginx] -->|authenticated API| API[FastAPI]
    API -->|business state| PG[(PostgreSQL)]
    API -->|enqueue| REDIS[(Redis)]
    REDIS --> WORKER[Celery worker]
    WORKER -->|durable checkpoints and results| PG
    WORKER -->|evidence traversal| NEO[(Neo4j)]
    WORKER -. bounded ambiguity .-> LLM[OpenAI]
```

1. The API authenticates the caller, takes the tenant from the caller's identity, validates input, checks idempotency/duplicates, commits the bill, and enqueues its ID.
2. A worker atomically claims the pending bill, loads it from PostgreSQL, creates a unique durable LangGraph thread, and projects the bill into the graph.
3. The agent loads carrier, contracts, shipment, BOLs, earlier bills on the shipment and earlier bills with the same number from PostgreSQL, in ingestion order, so outcomes do not depend on worker order. Neo4j adds supplemental anomaly findings only.
4. Deterministic Python rules evaluate exact facts. Hard blockers skip model calls.
5. A model may normalize a missing carrier ID or choose among allowed overlapping contracts. Unavailable or invalid output has a deterministic fallback.
6. Confidence and policy produce `auto_approve`, `flag`, `dispute`, or `reject`.
7. `flag` interrupts and checkpoints in PostgreSQL. A reviewer's decision is accepted once under a row lock, recorded with their name, and resumes the same thread.
8. Final status, explanation, findings, evidence, and audit events are committed to PostgreSQL.

Read the [high-level design](docs/high-level-design.md), [low-level design](docs/low-level-design.md), and [functional and technical flows](docs/flows.md) for diagrams and invariants.

## Decision policy

The confidence score starts at `1.0`, subtracts `0.25` per unique error and `0.08` per unique warning, and subtracts `0.15` for genuine contract ambiguity.

| Default condition | Decision | Action |
|---|---|---|
| Duplicate finding | `reject` | Finalize |
| Confidence `>= 0.85` and no errors | `auto_approve` | Finalize |
| Confidence `<= 0.40` or hard carrier/weight error | `dispute` | Finalize |
| Remaining cases | `flag` | Durable human review |

This is an explainable routing heuristic, not a probability model. Production thresholds should be calibrated with labelled reviewer outcomes and false-approval cost.

## API essentials

Every business endpoint needs `Authorization: Bearer <token>` (or HTTP Basic for the demo identity) and is scoped to the caller's workspace. Roles are viewer, user, manager and admin, as in the table above. Lists return `{items, total, limit, offset}` (`limit` up to 500). The full contract is in OpenAPI at `/docs`.

Requests are rate limited per client (`429` with `Retry-After`; health checks are exempt): 600 a minute, 120 writes a minute, with smaller budgets for ingest, bulk actions, scoring previews and demo resets. Bodies over 2 MB get `413`. A workspace adds at most 2,000 invoices per 24 hours, and the shared demo holds at most 1,000.

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/auth/signup`, `/auth/login`, `/auth/logout` | Create a workspace, sign in with email and password, sign out |
| `GET` | `/auth/oidc/config`, `/auth/oidc/start`, `/auth/oidc/callback` | Single sign-on discovery and redirects |
| `POST` | `/auth/oidc/exchange` | Trade the one-time SSO ticket for a session |
| `GET` | `/session` | Read the signed-in identity, role and workspace |
| `GET/POST` `PATCH/DELETE` | `/users`, `/users/{id}` | Team members and roles (admin) |
| `POST` | `/freight-bills` | Ingest one bill or an array (at most 500) and queue work |
| `GET` | `/freight-bills` | Filter by `status` (comma list), `q`, `carrier_id`, `shipment_reference`, `date_from`, `date_to`; `sort` such as `-created_at` |
| `GET/PATCH/DELETE` | `/freight-bills/{id}` | Read full evidence; correct a held, rejected or failed bill (re-audits it); delete |
| `POST` | `/freight-bills/{id}/reaudit` | Run a fresh audit |
| `POST` | `/review/{id}` | Submit `approve`, `dispute`, or `reject` (`409` if already decided) |
| `POST` | `/freight-bills/{id}/resolve-dispute` | Close a dispute: `credit_note` (with `approved_amount`), `withdrawn` or `upheld` |
| `GET` | `/freight-bills/{id}/audit` | Ordered audit events with their actor |
| `GET/POST`, `GET/PATCH/DELETE` | `/carriers`, `/contracts`, `/shipments` and `/{id}` | Master data; lists take `q`, `status`, `carrier_id` and `date_from`/`date_to` (onboarded, in force, shipped); deletes that would orphan records return `409` |
| `POST` | `/freight-bills/bulk` | `approve`, `dispute`, `reject`, `reaudit` (manager) or `delete` (admin) up to 200 `ids`, with a result per id |
| `POST` | `/carriers/bulk`, `/contracts/bulk`, `/shipments/bulk` | `delete` or `set_status` up to 200 `ids` with the single-record rules |
| `POST`, `PATCH/DELETE` | `/shipments/{id}/bols`, `/bols/{id}` | Bills of lading |
| `GET/PUT` | `/company` | Workspace company profile and audit partner |
| `GET/POST`, `PATCH/DELETE` | `/partner-firms`, `/partner-firms/{id}` | Audit partner firms |
| `GET` | `/metrics` | Counts plus billed, approved, held, recovered and rejected value, automation rate, backlog age, top exceptions, carrier and lane totals, monthly and 30-day series; `date_from`, `date_to` (bill date) and `carrier_id` filter every figure |
| `GET` | `/review-queue` | Oldest-first review cases (kept for API clients) |
| `POST` | `/admin/rebuild-graph` | Rebuild the workspace projection |
| `POST` | `/admin/demo/load` | Load and queue the 120-bill demo (in the shared demo: a full reset) |
| `DELETE` | `/admin/demo` | Remove only demo-prefixed records (not in the shared demo) |
| `DELETE` | `/admin/data?confirm=DELETE_ALL` | Remove all of the workspace's application data |
| `GET` | `/health`, `/health/db`, `/health/graph` | Liveness and dependency probes |

### Ingest a bill

```bash
curl -u admin:admin -X POST http://localhost:8000/freight-bills \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-ID: default' \
  -H 'X-Correlation-ID: import-2026-08-17-001' \
  -d '{
    "idempotency_key": "erp-freight-2026-00821",
    "carrier_id": "CAR001",
    "carrier_name": "Safexpress Logistics",
    "bill_number": "SFX/2026/00821",
    "bill_date": "2026-08-17",
    "shipment_reference": "SHP-2025-002",
    "lane": "DEL-BLR",
    "billed_weight_kg": 850,
    "rate_per_kg": 15,
    "billing_unit": "kg",
    "base_charge": 12750,
    "fuel_surcharge": 1020,
    "gst_amount": 2479,
    "total_amount": 16249
  }'
```

The response is `202 Accepted`. Keep the returned `X-Correlation-ID` to trace the bill across API and worker logs.

### Submit a review

```bash
curl -u admin:admin -X POST \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-ID: default' \
  http://localhost:8000/review/FB-EXAMPLE \
  -d '{
    "reviewer_decision": "approve",
    "reviewer_notes": "Contract and delivery evidence verified."
  }'
```

The bill must currently be `awaiting_review`; a second, concurrent decision receives `409`.

## Configuration

Copy `.env.example` to `.env`. Compose overrides internal service addresses, so local container DNS remains correct even when host defaults differ.

| Variable | Default or example | Purpose |
|---|---|---|
| `DATABASE_URL` | local PostgreSQL DSN fallback | Application and checkpoint database; any `postgres://`, `postgresql://` or `postgresql+asyncpg://` URL, including `sslmode`/`channel_binding` parameters |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `10` / `20` | Per-process SQLAlchemy pool; lower both on small hosted databases |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Celery broker |
| `CELERY_RESULT_BACKEND` | `redis://localhost:6379/1` | Short-lived task results |
| `CELERY_CONCURRENCY` | `4` in Compose command | Worker child count |
| `CHECKPOINT_POOL_SIZE` | `5` | Per-worker-process checkpoint pool cap |
| `DEFAULT_TENANT_ID` | `default` | Workspace for tenant-less scripts and seed data |
| `BOOTSTRAP_AUTH_ENABLED` | `true` | Accept the shared demo login (`DEMO_USERNAME`/`DEMO_PASSWORD`) |
| `DEMO_RESET_HOURS` | `6` | Age after which the next demo sign-in resets the shared demo |
| `SESSION_TTL_HOURS` | `12` | Bearer session lifetime |
| `LOGIN_FAILURES_PER_ACCOUNT` / `LOGIN_FAILURE_WINDOW_SECONDS` | `10` / `900` | Failed sign-ins that lock an account for the failing client (`429`), so others cannot lock the owner out; `LOGIN_FAILURES_PER_ACCOUNT_ALL_CLIENTS` (`100`) caps all clients together. The demo login is exempt. Counted per API process |
| `LOGIN_ATTEMPTS_PER_CLIENT` / `SIGNUPS_PER_CLIENT` | `30` per 5 min / `10` per hour | Sign-in and sign-up attempts per client address; looser `*_PER_NETWORK` budgets count the last forwarding hop, which a caller cannot forge |
| `API_REQUESTS_PER_MINUTE` / `API_WRITES_PER_MINUTE` | `600` / `120` | API-wide per-client limits (`API_NETWORK_REQUESTS_PER_MINUTE`, `3000`, per forwarding hop) |
| `MAX_REQUEST_BYTES` | `2000000` | Request-body cap (`413`) |
| `WORKSPACE_BILLS_PER_DAY` / `DEMO_WORKSPACE_MAX_BILLS` | `2000` / `1000` | Invoices a workspace may add per 24 hours; total held by the shared demo |
| `CORS_ALLOWED_ORIGINS` | Vite dev origins | Browser origins allowed to call the API directly (the bundled UI uses its `/api` proxy) |
| `OIDC_ISSUER/CLIENT_ID/CLIENT_SECRET/REDIRECT_URI` | empty | OpenID Connect single sign-on; enabled when issuer, client ID and redirect URI are set |
| `OIDC_PROVIDER_NAME` / `OIDC_SCOPES` | `SSO` / `openid email profile` | Button label and requested scopes |
| `FRONTEND_URL` | `http://127.0.0.1:3000` | App origin the SSO callback returns to |
| `DEMO_TENANT_ID/USERNAME/PASSWORD` | `demo/demo/demo` | Demo login: workspace admin of the demo workspace only, without workspace-wide settings changes |
| `GRAPH_BACKEND` | `neo4j` | `neo4j` or test/local `memory` |
| `NEO4J_URI/USER/PASSWORD/DATABASE` | environment-specific | Graph connection |
| `OPENAI_API_KEY` | empty | Optional; without it every model path uses its deterministic fallback |
| `LLM_OPENAI_MODEL` | `gpt-5.4-mini` | OpenAI model name |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `20` / `2` | Per-call bound before falling back |
| `LLM_EXPLAIN_AUTO_DECISIONS` | `false` | Also ask the model to explain automatic decisions |
| `TOTAL_ABS_TOLERANCE` and other `*_TOLERANCE*` | see `.env.example` | Rupee rounding and weight tolerances for the exact checks |
| `LLM_DEBUG_PAYLOADS` | `false` | Logs prompts/responses; avoid with sensitive data |
| `AUTO_APPROVE_THRESHOLD` | `0.85` | Direct approval boundary |
| `DISPUTE_THRESHOLD` | `0.40` | Low-confidence dispute boundary |
| `VITE_SHOW_DEV_ACCOUNTS` | `true` in Compose, otherwise `false` | Frontend build flag showing the demo-login hint |

See `.env.example` for logging, circuit-breaker, graph-pool, and other settings.

## Deploy: Vercel, Render and Neon

The hosted setup keeps the static frontend on Vercel, runs the API and one Celery worker together in a free Render web service, queues on a free Render Key Value, and stores data in a free Neon PostgreSQL database. The browser keeps calling same-origin `/api`: `vercel.json` rewrites it to the Render service, so no CORS configuration is needed and preview deployments work too.

1. **Neon:** create a project (region close to Render's, e.g. AWS Singapore) and copy the **direct** connection string (not the `-pooler` host), e.g. `postgresql://user:pass@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
2. **Render:** *New → Blueprint*, select this repository; `render.yaml` creates `freightflow-api` and `freightflow-queue`. Enter `DATABASE_URL` (step 1), `FRONTEND_URL` (your Vercel origin) and optionally `OPENAI_API_KEY`. Each start runs `alembic upgrade head` and the checkpoint setup before serving (`scripts/render_start.sh`).
3. **Check:** `curl https://freightflow-api.onrender.com/health/db`. If Render assigned a different hostname, put it in the `vercel.json` rewrite destination.
4. **Vercel:** leave `VITE_API_BASE` unset (it defaults to `/api`); set `VITE_SHOW_DEV_ACCOUNTS=true` to show the `demo` / `demo` hint. Push to redeploy, then sign in with `demo` / `demo`.

Free-tier limits: the Render service sleeps after 15 idle minutes, and the next request waits while it starts: about 75 seconds in a local 0.1 CPU simulation (Vercel waits up to 120 seconds for the proxied response). The worker starts after the API, so bills sent right after a wake wait a little longer, and with 0.1 CPU the demo portfolio takes a few minutes to audit. Free Key Value keeps the queue only in memory, so a restart loses queued messages. The API recovers them from PostgreSQL: about once a minute it republishes bills left `pending` for 5 minutes, and audits or reviewer resumes stuck in `processing` for 15 minutes (`QUEUE_RECOVERY_*` settings in `app/config.py`), and records `queue_message_recovered` in the audit trail. The graph backend is the in-memory projection; set `GRAPH_BACKEND=neo4j` and `NEO4J_*` to use Neo4j AuraDB. For an always-on deployment, move to paid instances and run the worker as a separate background worker with the Compose `worker` command.

## Migrations and durable state

Application schema changes are owned only by Alembic:

```bash
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic upgrade head
```

The migration chain includes the core baseline, tenant/workflow columns, idempotency, company/partner/auth models, worker observability columns, the `failed` status with reviewer attribution, sessions, exact `NUMERIC` money and dispute resolution, per-workspace composite keys (`0007`; its downgrade refuses to run once two workspaces share an ID), and email sign-in, the four roles and SSO (`0008`; it refuses to run while two accounts share an email and maps former reviewers to managers).

LangGraph separately owns `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, and `checkpoint_migrations` through `AsyncPostgresSaver.setup()`. The one-shot `migrate` service initializes them before prefork workers start. Runtime `Base.metadata.create_all()` is intentionally not used.

## Development workflow

### Recommended: all services in Docker

Use the quick-start stack and rebuild only changed services:

```bash
docker compose up --build -d api worker frontend
docker compose logs -f api worker
```

PostgreSQL and Redis are intentionally not published to host ports by the default Compose file. This reduces accidental exposure.

### Frontend hot reload

Run the backend stack in Docker, then start Vite:

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. Vite proxies `/api` to `http://localhost:8000`.

### Host-run backend

Create a Python 3.12 environment:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --no-deps -r requirements.lock
pip install -r requirements-dev.txt   # tests
```

`requirements.txt` lists the top-level dependencies; `requirements.lock` pins the complete resolved set that images and CI install. After changing `requirements.txt`, regenerate the lock with the command at the top of `requirements.lock`.

Provide reachable PostgreSQL, Redis, and Neo4j endpoints, then run:

```bash
alembic upgrade head
python scripts/checkpoint_setup.py
python scripts/seed_loader.py

uvicorn app.main:app --reload --port 8000
celery -A app.worker.celery_app:celery_app worker --loglevel=INFO
```

Run API and worker in separate terminals. The default Compose databases are internal-only; use an explicit Compose override or external development services if host processes need them.

## Tests and verification

### Fast local checks

```bash
.venv/bin/pytest -q    # after pip install -r requirements-dev.txt

cd frontend
npm ci
npm run build
```

Integration tests skip unless `TEST_DATABASE_URL` points to a migrated PostgreSQL database:

```bash
TEST_DATABASE_URL='postgresql+asyncpg://USER:PASS@HOST:5432/TEST_DB' \
  .venv/bin/pytest -m integration -q
```

Use a dedicated test database. The suite creates tenant-scoped records and checkpoint tables and cleans its bill/audit rows.

Additional release checks:

```bash
alembic check
docker compose config --quiet
git diff --check
```

The integration suite verifies migrated columns, service persistence, a real `AsyncPostgresSaver` checkpoint round trip, atomic worker claims, ingestion-order context, locked reviews, once-only audit events, and the accounts, permissions, record and dispute APIs over HTTP.

GitHub Actions (`.github/workflows/ci.yml`) runs the whole suite against PostgreSQL with `alembic check`, builds the frontend, and builds both images on every push to `main` and every pull request.

## Observability

API and worker events are JSON on stdout and in the rotating `logs/app.log` file. Useful fields include:

- `correlation_id`
- `freight_bill_id`
- `tenant_id`
- `celery_task_id`
- `http_method` and `http_path`
- `logger`, `level`, and `timestamp`

```bash
docker compose logs -f api worker
```

Clients may supply `X-Correlation-ID`; otherwise the API creates and returns one. The same ID is persisted and propagated to Celery.

Runtime log files are local artifacts. The repository ignores both `logs/` and `*.log`; never force-add a generated log file. Use container stdout or an external log service for shared environments.

## Stop, reset, and troubleshoot

```bash
# Stop containers and retain data volumes
docker compose down

# Inspect recent service logs
docker compose logs --tail=200 api worker migrate postgres redis neo4j frontend

# Remove containers and all Compose-managed product data
docker compose down -v
```

`down -v` permanently removes the local PostgreSQL, Redis, and Neo4j volumes. Use `DELETE /admin/demo` when only synthetic records should be cleared.

Common checks:

- API cannot start: inspect `migrate` and PostgreSQL health first.
- Worker remains unhealthy: inspect Redis connectivity and Celery worker name/ping output.
- Graph health fails: verify `NEO4J_PASSWORD` is identical for the app and Neo4j service.
- Model paths fall back: verify `OPENAI_API_KEY`, the model name, quota, outbound network from the worker, and circuit-breaker logs.
- UI API errors after restart: rebuild/restart frontend only if Nginx configuration changed; its upstream dynamically re-resolves Docker DNS.

## Repository map

```text
app/api/                 FastAPI routes
app/agent/               LangGraph nodes, exact rules, LLM adapter, checkpoints
app/services/            Persistence, graph, demo, and admin services
app/worker/              Celery application and task boundary
app/models/              SQLAlchemy models
app/tests/               Unit and PostgreSQL integration tests
.github/workflows/       CI: tests with PostgreSQL, frontend build, images
frontend/src/            React operations UI
migrations/versions/     Ordered Alembic schema history
scripts/                 Seed and checkpoint setup commands
docs/                    Product, design, flows, decisions, edge cases, FAQ
seed_data.json           Baseline reference and example records
docker-compose.yml       Complete local topology
```

## Documentation

- [Documentation index](docs/README.md)
- [Project overview](docs/project-overview.md)
- [High-level design](docs/high-level-design.md)
- [Low-level design](docs/low-level-design.md)
- [Functional and technical flows](docs/flows.md)
- [Important code paths](docs/code-guide.md)
- [Architecture decisions and alternatives](docs/architecture-decisions.md)
- [Edge cases and failure handling](docs/edge-cases.md)
- [Improvement and scaling roadmap](docs/improvements.md)
- [Frequently asked questions](docs/faq.md)
- [Landing-page interactive demo](docs/frontend-only-demo.md)
- [Demo scenario catalogue](docs/demo-scenarios.md)
