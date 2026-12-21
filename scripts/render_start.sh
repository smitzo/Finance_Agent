#!/usr/bin/env bash
# Start command for a single hosted container (Render free web service):
# migrate and serve the API (scripts/serve.py), then run one Celery worker
# beside it. If either process exits, stop the other and exit non-zero so the
# platform restarts the instance instead of accepting bills that no worker will
# process.
set -euo pipefail

worker=""
api=""
stopping=""
stop() {
  stopping=1
  for pid in $worker $api; do kill -TERM "$pid" 2>/dev/null || true; done
}
trap stop TERM INT

# Migrations and checkpoint setup run first in the same process; it exits
# non-zero before listening if either fails.
python scripts/serve.py &
api=$!

# Start the worker once the API listens (uvicorn binds after its startup
# hook), so a waking instance serves its first request sooner instead of
# splitting a small CPU share between two imports. Bills ingested meanwhile
# wait in the queue.
for _ in $(seq 1 300); do
  (exec 3<>"/dev/tcp/127.0.0.1/${PORT:-8000}") 2>/dev/null && break
  kill -0 "$api" 2>/dev/null || break
  sleep 1
done
if [ -n "$stopping" ]; then
  wait
  exit 143
fi
if ! kill -0 "$api" 2>/dev/null; then
  status=0
  wait "$api" || status=$?
  echo "render_start: the API exited during startup (status $status)" >&2
  exit $(( status == 0 ? 1 : status ))
fi

celery -A app.worker.celery_app:celery_app worker \
  --loglevel="${LOG_LEVEL:-INFO}" --pool=solo --concurrency=1 &
worker=$!

set +e
wait -n "$worker" "$api"
status=$?
stop
wait
if [ "$status" -eq 0 ]; then
  status=1
fi
echo "render_start: a process exited (status $status); stopping the container" >&2
exit "$status"
