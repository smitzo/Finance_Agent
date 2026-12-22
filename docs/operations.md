# Operations

## Logs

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

## Stop and reset

```bash
# Stop containers and retain data volumes
docker compose down

# Inspect recent service logs
docker compose logs --tail=200 api worker migrate postgres redis neo4j frontend

# Remove containers and all Compose-managed product data
docker compose down -v
```

`down -v` permanently removes the local PostgreSQL, Redis, and Neo4j volumes. To clear only synthetic records from your own workspace, use `DELETE /admin/demo`.

## Troubleshooting

- API cannot start: inspect `migrate` and PostgreSQL health first.
- Worker remains unhealthy: inspect Redis connectivity and Celery worker name/ping output.
- Graph health fails: verify `NEO4J_PASSWORD` is identical for the app and Neo4j service.
- Model paths fall back: verify `OPENAI_API_KEY`, the model name, quota, outbound network from the worker, and circuit-breaker logs.
- UI API errors after restart: rebuild/restart frontend only if Nginx configuration changed; its upstream dynamically re-resolves Docker DNS.
