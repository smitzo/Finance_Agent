import pytest

from app.agent.checkpoint import checkpoint_database_url
from app.db.url import async_database_url

NEON = "postgresql://user:p%40ss@ep-x.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"


def test_neon_url_becomes_asyncpg_with_ssl() -> None:
    assert async_database_url(NEON) == (
        "postgresql+asyncpg://user:p%40ss@ep-x.ap-southeast-1.aws.neon.tech/neondb?ssl=require"
    )


def test_neon_url_round_trips_to_the_checkpoint_dsn() -> None:
    assert checkpoint_database_url(async_database_url(NEON)) == (
        "postgresql://user:p%40ss@ep-x.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    )


@pytest.mark.parametrize(
    "url",
    [
        "postgres://u:p@dpg-x/db",
        "postgresql://u:p@dpg-x/db",
        "postgresql+psycopg2://u:p@dpg-x/db",
        "postgresql+psycopg://u:p@dpg-x/db",
        "  postgresql+asyncpg://u:p@dpg-x/db  ",
    ],
)
def test_postgres_schemes_use_asyncpg(url: str) -> None:
    assert async_database_url(url) == "postgresql+asyncpg://u:p@dpg-x/db"


def test_other_query_parameters_are_kept() -> None:
    assert async_database_url("postgresql://u:p@h/db?application_name=api&sslmode=disable") == (
        "postgresql+asyncpg://u:p@h/db?application_name=api&ssl=disable"
    )


def test_non_postgres_url_is_unchanged() -> None:
    assert async_database_url("sqlite+aiosqlite:///x.db?sslmode=1") == "sqlite+aiosqlite:///x.db?sslmode=1"


def test_repeated_and_empty_options_round_trip() -> None:
    url = "postgresql://u@db/name?opt=&opt=two&sslmode=require#fragment"
    assert checkpoint_database_url(async_database_url(url)) == url
