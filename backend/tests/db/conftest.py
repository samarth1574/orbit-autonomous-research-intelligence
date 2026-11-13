"""Database test fixtures.

These tests need PostgreSQL + pgvector. Set ORBIT_TEST_DATABASE_URL (a
dedicated, disposable database, e.g. from `scripts/dev-postgres.sh` or the CI
service container). When it is unset, every test here is reported SKIPPED —
never passed.

The schema is rebuilt once per session from the Alembic migrations, and every
test starts with empty tables.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.db.base import Base
from app.main import create_app

TEST_DATABASE_URL = os.environ.get("ORBIT_TEST_DATABASE_URL")
BACKEND = Path(__file__).resolve().parents[2]


def alembic_config(url: str) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = url
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("ORBIT_TEST_DATABASE_URL is not set (PostgreSQL + pgvector required)")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def migrated_database(database_url: str) -> str:
    engine = create_engine(database_url, poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS langgraph CASCADE"))
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    command.upgrade(alembic_config(database_url), "head")
    return database_url


@pytest.fixture(autouse=True)
def _empty_tables(request: pytest.FixtureRequest) -> Iterator[None]:
    yield
    if "migrated_database" not in request.fixturenames:
        return
    url = request.getfixturevalue("migrated_database")
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    if not tables:
        return
    engine = create_engine(url, poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    engine.dispose()


@pytest.fixture
def db_settings(make_settings: Callable[..., Settings], migrated_database: str) -> Settings:
    return make_settings(database_url=migrated_database, dev_auth_enabled=True)


@pytest.fixture
def db_client(db_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(db_settings)) as client:
        yield client


@pytest.fixture
async def db_session(migrated_database: str) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
    await engine.dispose()


def as_user(name: str) -> dict[str, str]:
    """Request headers for a dev identity."""
    return {"X-Dev-User": name}
