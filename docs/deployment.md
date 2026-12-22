# Deployment

The hosted setup keeps the static frontend on Vercel, runs the API and one Celery worker together in a free Render web service, queues on a free Render Key Value, and stores data in a free Neon PostgreSQL database. The browser keeps calling same-origin `/api`: `vercel.json` rewrites it to the Render service, so no CORS configuration is needed and preview deployments work too.

## Setup

1. **Neon:** create a project (region close to Render's, e.g. AWS Singapore) and copy the **direct** connection string (not the `-pooler` host), e.g. `postgresql://user:pass@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
2. **Render:** *New → Blueprint*, select this repository; `render.yaml` creates `freightflow-api` and `freightflow-queue`. Enter `DATABASE_URL` (step 1), `FRONTEND_URL` (your Vercel origin) and optionally `OPENAI_API_KEY`. Each start runs `alembic upgrade head` and the checkpoint setup before serving (`scripts/render_start.sh`).
3. **Check:** open `https://<your-service>.onrender.com/health/db`, and set that hostname as the rewrite destination in `vercel.json` (Render may add a suffix to the service name).
4. **Vercel:** leave `VITE_API_BASE` unset (it defaults to `/api`); set `VITE_SHOW_DEV_ACCOUNTS=true` to show the `demo` / `demo` hint. Push to redeploy, then sign in with `demo` / `demo`.

## Free-tier limits

- **Sleep:** the Render service sleeps after 15 idle minutes, and the next request waits while it starts: about 75 seconds in a local 0.1 CPU simulation. Vercel waits up to 120 seconds for the proxied response. An external pinger on `/health` keeps the service awake.
- **Slow audits:** the worker starts after the API, so bills sent right after a wake wait a little longer. With 0.1 CPU, the demo portfolio takes a few minutes to audit.
- **Queue in memory:** a Key Value restart loses queued messages, and the API recovers them from PostgreSQL (below).
- **Graph:** the graph backend is the in-memory projection. Set `GRAPH_BACKEND=neo4j` and `NEO4J_*` to use Neo4j AuraDB.

For an always-on deployment, move to paid instances and run the worker as a separate background worker with the Compose `worker` command.

## Queue recovery

On each sweep the API republishes:

- bills left `pending` for 5 minutes;
- audits or reviewer resumes stuck in `processing` for 15 minutes.

Each one is recorded as `queue_message_recovered` in the audit trail. Sweeps run every minute by default, and every 30 minutes on Render so an awake API does not keep Neon's compute running. The `QUEUE_RECOVERY_*` settings are in `app/config.py`. The same loop deletes LangGraph checkpoints that no pending, processing or awaiting-review bill uses, once an hour (`CHECKPOINT_PRUNE_INTERVAL_SECONDS`), so the checkpoint tables do not grow with every audit.
