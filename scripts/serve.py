"""Migrate, prepare checkpoint tables and serve the API from one interpreter.

Used by scripts/render_start.sh. Running the three steps in one process imports
SQLAlchemy, the models, psycopg and LangGraph once instead of three times,
which roughly halves a cold start on a small CPU allocation. Any failure exits
non-zero before the API listens, so an unmigrated schema is never served.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def require_database_url() -> None:
    """Fail with one clear line instead of a localhost connection traceback.

    Without DATABASE_URL the settings fall back to a local development
    database, which never exists on a hosting platform.
    """
    if os.environ.get("DATABASE_URL", "").strip() or (ROOT / ".env").exists():
        return
    sys.exit(
        "serve: DATABASE_URL is not set. Set it to your PostgreSQL connection string "
        "(on Render: the service's Environment page), then redeploy."
    )


def main() -> None:
    require_database_url()

    from alembic import command
    from alembic.config import Config

    os.chdir(ROOT)
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")

    from app.agent.checkpoint import setup_checkpoint_schema

    asyncio.run(setup_checkpoint_schema())

    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    main()
