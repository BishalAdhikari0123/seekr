from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from redis import Redis
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from app.core.environment import load_local_environment

pytestmark = pytest.mark.skipif(
    os.getenv("SEEKR_RUN_LIVE_SMOKE") != "1",
    reason="set SEEKR_RUN_LIVE_SMOKE=1 to run live service smoke tests",
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _database_url() -> str:
    load_local_environment()
    url = os.getenv("SEEKR_LIVE_DATABASE_URL") or os.getenv("DATABASE_URL", "")
    if not url:
        pytest.fail("Set SEEKR_LIVE_DATABASE_URL or DATABASE_URL in .env")
    parsed_url = make_url(url)
    if parsed_url.get_backend_name() != "postgresql":
        pytest.fail("The live database smoke test requires PostgreSQL")
    return url


def test_postgres_has_pgvector_and_current_migration() -> None:
    engine = create_engine(
        _database_url(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
            assert connection.execute(
                text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            ).scalar_one_or_none() == 1
            current_revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
            table_names = set(inspect(connection).get_table_names())

        config = Config(str(BACKEND_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
        expected_revision = ScriptDirectory.from_config(config).get_current_head()

        assert current_revision == expected_revision
        assert {"users", "jobs", "applications"}.issubset(table_names)
    finally:
        engine.dispose()


def test_redis_is_reachable() -> None:
    load_local_environment()
    redis_url = os.getenv(
        "SEEKR_LIVE_REDIS_URL",
        os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0"),
    )
    client = Redis.from_url(
        redis_url,
        socket_connect_timeout=3,
        socket_timeout=3,
    )
    try:
        assert client.ping() is True
    finally:
        client.close()
