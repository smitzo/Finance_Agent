"""Database URL normalization shared by the async engine and Alembic."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_ASYNC_SCHEME = "postgresql+asyncpg://"
_REWRITTEN_SCHEMES = (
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
    normalized = url.strip()
    for scheme in _REWRITTEN_SCHEMES:
        if normalized.startswith(scheme):
            normalized = _ASYNC_SCHEME + normalized[len(scheme):]
            break
    if not normalized.startswith(_ASYNC_SCHEME):
        return normalized

    parts = urlsplit(normalized)
    query_pairs: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "channel_binding":
            continue
        if key == "sslmode":
            query_pairs.append(("ssl", value))
            continue
        query_pairs.append((key, value))
    query = urlencode(query_pairs, doseq=True)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
