"""Database URL normalization shared by the async engine, Alembic and checkpoints."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_ASYNC_SCHEME = "postgresql+asyncpg://"
_POSTGRES_SCHEMES = (
    _ASYNC_SCHEME,
    "postgres://",
    "postgresql://",
    "postgresql+psycopg2://",
    "postgresql+psycopg://",
)


def async_database_url(url: str) -> str:
    """
    Return a SQLAlchemy asyncpg DSN for any Postgres URL.

    Hosting providers (Render, Neon, Heroku) hand out libpq URLs such as
    ``postgresql://...?sslmode=require&channel_binding=require``. asyncpg needs
    the ``+asyncpg`` driver, spells ``sslmode`` as ``ssl`` and does not accept
    ``channel_binding``. Non-Postgres URLs are returned unchanged.
    """
    return _database_url(url, asyncpg=True)


def checkpoint_database_url(url: str) -> str:
    """Convert SQLAlchemy/asyncpg DSNs to the psycopg DSN used by the saver."""
    return _database_url(url, asyncpg=False)


def _database_url(url: str, *, asyncpg: bool) -> str:
    normalized = url.strip()
    target = _ASYNC_SCHEME if asyncpg else "postgresql://"
    for scheme in _POSTGRES_SCHEMES:
        if normalized.startswith(scheme):
            normalized = target + normalized[len(scheme):]
            break
    else:
        if asyncpg:
            return normalized

    parts = urlsplit(normalized)
    old_key, new_key = ("sslmode", "ssl") if asyncpg else ("ssl", "sslmode")
    query = urlencode([
        (new_key if key == old_key else key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != "channel_binding"
    ])
    if not asyncpg and parts.scheme and not parts.netloc and normalized.startswith(f"{parts.scheme}:///"):
        # psycopg needs all three slashes for Unix-socket connections.
        suffix = f"?{query}" if query else ""
        return f"{parts.scheme}://{parts.path}{suffix}"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
