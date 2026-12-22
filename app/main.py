"""
Application entry point. Database schema changes are applied only by Alembic.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from urllib.parse import urlsplit, urlunsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.accounts_routes import router as accounts_router
from app.api.records_routes import router as records_router
from app.api.routes import router as api_router
from app.api.sso_routes import router as sso_router
from app.api.scoring_routes import router as scoring_router
from app.config import get_settings
from app.db.session import AsyncSessionLocal, database_url, engine
from app.observability import configure_logging, correlation_middleware
from app.services.throttle import RateLimitMiddleware
from app.services.graph_service import get_graph_service
from app.worker.recovery import QueueRecovery

settings = get_settings()


_log_file_path = configure_logging()
logger = logging.getLogger(__name__)


def _redact_db_url(url: str) -> str:
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    userinfo, hostinfo = parts.netloc.rsplit("@", 1)
    if ":" not in userinfo:
        return url
    user, _ = userinfo.split(":", 1)
    safe_netloc = f"{user}:***@{hostinfo}"
    return urlunsplit((parts.scheme, safe_netloc, parts.path, parts.query, parts.fragment))

if sys.platform == "win32":
    # Reduces noisy SSL shutdown errors seen with Proactor loop on Python 3.10.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

app = FastAPI(
    title=settings.app_name,
    description="Freight bill processing system with LangGraph agent and human-in-the-loop review",
    version="1.0.0",
)

# Innermost of the middleware below: CORS and correlation headers still wrap a 429.
app.add_middleware(
    RateLimitMiddleware,
    requests_per_minute=settings.api_requests_per_minute,
    writes_per_minute=settings.api_writes_per_minute,
    network_requests_per_minute=settings.api_network_requests_per_minute,
    max_body_bytes=settings.max_request_bytes,
)

_cors_origins = [o.strip() for o in settings.cors_allowed_origins.split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Tenant-ID", "X-Correlation-ID"],
        expose_headers=["X-Correlation-ID"],
    )
app.middleware("http")(correlation_middleware)


app.include_router(api_router)
app.include_router(accounts_router)
app.include_router(records_router)
app.include_router(sso_router)
app.include_router(scoring_router)


@app.on_event("startup")
async def startup() -> None:
    logger.info("Startup: initializing service '%s'", settings.app_name)
    logger.info("Startup: logging to file '%s'", _log_file_path)
    logger.info("Startup: target database=%s", _redact_db_url(database_url))

    # Explicit DB connectivity check for easier local/prod debugging.
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    logger.info("Startup: database connectivity check passed")

    async with AsyncSessionLocal() as db:
        graph_service = get_graph_service()
        await graph_service.build(db, settings.default_tenant_id)
        logger.info("Startup: graph built successfully for tenant=%s", settings.default_tenant_id)
        try:
            from app.services.demo_data_service import purge_expired_auth_rows

            await purge_expired_auth_rows(db)
        except Exception as exc:  # housekeeping must not block startup
            logger.warning("Startup: could not purge expired sessions: %s", exc)

    if QueueRecovery.wanted():
        app.state.queue_recovery = QueueRecovery()
        app.state.queue_recovery.start()
        logger.info("Startup: queue recovery sweeps every %ss", settings.queue_recovery_interval_seconds)


@app.on_event("shutdown")
async def shutdown() -> None:
    recovery = getattr(app.state, "queue_recovery", None)
    if recovery is not None:
        await recovery.stop()
    graph_service = get_graph_service()
    close = getattr(graph_service.backend, "close", None)
    if close:
        await close()
        logger.info("Shutdown: graph backend closed")
    await engine.dispose()
