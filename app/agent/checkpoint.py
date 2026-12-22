"""Process-local durable LangGraph runtime backed by PostgreSQL checkpoints."""

from __future__ import annotations

import logging

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.agent.agent import build_agent
from app.config import get_settings
from app.db.url import checkpoint_database_url

logger = logging.getLogger(__name__)
settings = get_settings()

_pool: AsyncConnectionPool | None = None
_checkpointer: AsyncPostgresSaver | None = None
_agent = None


async def initialize_agent_runtime():
    """Open the checkpoint pool once per Celery worker process."""
    global _pool, _checkpointer, _agent
    if _agent is not None:
        return _agent

    _pool = AsyncConnectionPool(
        conninfo=checkpoint_database_url(settings.database_url),
        min_size=1,
        max_size=max(1, settings.checkpoint_pool_size),
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    await _pool.open(wait=True)
    _checkpointer = AsyncPostgresSaver(_pool)
    _agent = build_agent(_checkpointer)
    logger.info("Durable LangGraph checkpoint runtime initialized")
    return _agent


async def setup_checkpoint_schema() -> None:
    """Create or upgrade LangGraph-owned tables before workers start."""
    async with AsyncPostgresSaver.from_conn_string(
        checkpoint_database_url(settings.database_url)
    ) as checkpointer:
        await checkpointer.setup()
    logger.info("Durable LangGraph checkpoint schema is ready")


async def get_agent():
    return await initialize_agent_runtime()


async def delete_thread(thread_id: str) -> None:
    """Drop a finished thread's checkpoints (see ``app.services.checkpoint_cleanup``)."""
    if _checkpointer is not None:
        await _checkpointer.adelete_thread(thread_id)


async def close_agent_runtime() -> None:
    global _pool, _checkpointer, _agent
    if _pool is not None:
        await _pool.close()
    _pool = None
    _checkpointer = None
    _agent = None
