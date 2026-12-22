# FreightFlow AI

FreightFlow AI audits freight bills. It checks each carrier invoice against the contract, the shipment and the proof of delivery, approves the clean ones, disputes the wrong ones, and holds the uncertain ones for a person to decide.

Exact checks such as rates, weights, taxes and totals are plain Python rules. An AI model is used only where the input is ambiguous, such as a misspelled carrier name or two overlapping contracts, and everything still works without one.

## Features

- **Invoice intake:** a form, bulk JSON or CSV, with safe retries.
- **Automatic audit:** duplicates, carrier, contract dates, rates, fuel surcharge, GST, delivered weight and totals.
- **Human review:** uncertain bills pause until a manager approves, disputes or rejects them, and the workflow resumes even after a restart.
- **Disputes:** close them with a credit note, a withdrawal or by upholding them.
- **Records:** carriers, contracts with lane rate cards, shipments and bills of lading.
- **Teams:** separate workspaces, four roles, and password or single sign-on.
- **Analytics and history:** billed, approved, held and recovered value, plus an audit trail that names who did what.

## Quick start

You need Docker with Compose.

```bash
cp .env.example .env
docker compose up --build -d
```

Open <http://localhost:3000> and sign in with `demo` / `demo`. The demo workspace fills itself with 120 synthetic invoices on first sign-in, and the worker audits them in the background. To start empty, choose **Create a workspace** instead.

API docs are at <http://localhost:8000/docs>. To turn on the AI-assisted steps, set `OPENAI_API_KEY` in `.env`.

`docker compose down` stops everything and keeps your data.

## How it works

```mermaid
flowchart LR
    UI[React UI] --> API[FastAPI]
    API -->|save bill| PG[(PostgreSQL)]
    API -->|queue| REDIS[(Redis)]
    REDIS --> WORKER[Celery worker<br/>LangGraph audit]
    WORKER -->|results and checkpoints| PG
    WORKER -->|related evidence| NEO[(Neo4j)]
    WORKER -. ambiguous cases only .-> LLM[OpenAI]
```

1. The API saves the bill and queues it.
2. A worker gathers the evidence and runs the exact checks.
3. The findings produce a confidence score, which leads to one of four outcomes: approve, dispute, reject or hold for review.
4. Held bills wait in PostgreSQL until someone decides, then continue from where they stopped.

The [project overview](docs/project-overview.md) explains the decision rules, and the [high-level design](docs/high-level-design.md) covers the architecture.

## Development

```bash
# Frontend with hot reload, against the Docker backend
cd frontend && npm ci && npm run dev

# Backend tests, from the repository root (needs the Python setup in the development guide)
.venv/bin/pytest -q
```

| Path | Contents |
|---|---|
| `app/` | API, audit agent, worker, models and tests |
| `frontend/` | React app |
| `migrations/` | Alembic database migrations |
| `scripts/` | Setup, seed and start scripts |
| `docs/` | Guides and design documents |

## Documentation

| Guide | Covers |
|---|---|
| [Development](docs/development.md) | Local setup, tests, migrations |
| [Configuration](docs/configuration.md) | Environment variables, single sign-on |
| [API](docs/api.md) | Authentication, roles, limits, endpoints, examples |
| [Deployment](docs/deployment.md) | Hosting on Vercel, Render and Neon |
| [Operations](docs/operations.md) | Logs, reset, troubleshooting |
| [Demo scenarios](docs/demo-scenarios.md) | What the 120 demo invoices cover |

The [documentation index](docs/README.md) lists everything else, including design, architecture decisions and the FAQ.

## License

FreightFlow is open source under the [GNU Affero General Public License v3.0](LICENSE). If you run a modified version as a service, you must offer its source code to that service's users.
