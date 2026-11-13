"""Migrations against a real PostgreSQL: round trip and model/migration parity."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import NullPool

import app.models  # noqa: F401  registers every model
from app.db.base import Base
from tests.db.conftest import alembic_config

pytestmark = pytest.mark.db


def test_downgrade_to_base_and_upgrade_again(migrated_database: str) -> None:
    config = alembic_config(migrated_database)
    command.downgrade(config, "base")
    engine = create_engine(migrated_database, poolclass=NullPool)
    with engine.connect() as connection:
        assert set(inspect(connection).get_table_names()) <= {"alembic_version"}
    command.upgrade(config, "head")
    with engine.connect() as connection:
        tables = set(inspect(connection).get_table_names())
    engine.dispose()
    assert {table.name for table in Base.metadata.sorted_tables} <= tables


def test_models_and_migrations_have_no_drift(migrated_database: str) -> None:
    engine = create_engine(migrated_database, poolclass=NullPool)
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "include_schemas": False}
        )
        diff = compare_metadata(context, Base.metadata)
    engine.dispose()
    assert diff == []
