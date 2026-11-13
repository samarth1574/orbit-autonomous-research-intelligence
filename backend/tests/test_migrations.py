"""Alembic wiring: the environment loads and offline SQL generation runs.

Real upgrade/downgrade tests against PostgreSQL arrive with the first
migration in Phase 3.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]


def _config() -> Config:
    return Config(str(BACKEND / "alembic.ini"))


def test_script_directory_loads_with_no_revisions_yet() -> None:
    assert ScriptDirectory.from_config(_config()).get_heads() == []


def test_offline_sql_generation_runs_without_a_database() -> None:
    command.upgrade(_config(), "head", sql=True)
