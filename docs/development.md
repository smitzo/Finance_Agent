# Development

## Run everything in Docker

Start the stack as in the [README](../readme.md#quick-start), then rebuild only the services you changed:

```bash
docker compose up --build -d api worker frontend
docker compose logs -f api worker
```

PostgreSQL and Redis are intentionally not published to host ports by the default Compose file. This reduces accidental exposure.

## Frontend hot reload

Run the backend stack in Docker, then start Vite:

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. Vite proxies `/api` to `http://localhost:8000`.

## Host-run backend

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
python scripts/seed_loader.py                     # sample data; add "seed_data.json demo" to load it where the demo sign-in sees it

uvicorn app.main:app --reload --port 8000
celery -A app.worker.celery_app:celery_app worker --loglevel=INFO
```

Run API and worker in separate terminals. The default Compose databases are internal-only; use an explicit Compose override or external development services if host processes need them.

## Tests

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

## Migrations

Application schema changes are owned only by Alembic:

```bash
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic upgrade head
```

Two migrations can refuse to run:

- `0007` (per-workspace composite keys) cannot be downgraded once two workspaces share an ID.
- `0008` (email sign-in, roles and SSO) stops while two accounts share an email. It maps former reviewers to managers.

LangGraph separately owns `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, and `checkpoint_migrations` through `AsyncPostgresSaver.setup()`. The one-shot `migrate` service initializes them before prefork workers start. Runtime `Base.metadata.create_all()` is intentionally not used.
