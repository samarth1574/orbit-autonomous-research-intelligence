"""Task lifecycle: phases, status transitions, worker presence and system status."""

# Fixtures are imported from test_research_db.
# ruff: noqa: F811

from __future__ import annotations

import asyncio
import itertools
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.auth.principal import Principal
from app.core.config import Settings
from app.main import create_app
from app.models.jobs import WorkerHeartbeat
from app.models.research import InvalidTransition, ResearchEvent, ResearchTask, TaskPhase
from app.workers.runner import Worker, WorkerConfig
from tests.db.conftest import as_user
from tests.db.test_research_db import _run, corpus, engine, settings  # noqa: F401

pytestmark = pytest.mark.db

ALICE, BOB = as_user("dev-alice"), as_user("dev-bob")


async def test_a_run_moves_through_every_phase_in_order(
    engine: AsyncEngine, settings: Settings, corpus: Principal
) -> None:
    task = await _run(engine, settings, corpus)
    async with AsyncSession(engine) as session:
        events = (
            await session.scalars(
                select(ResearchEvent)
                .where(ResearchEvent.task_id == task.id)
                .order_by(ResearchEvent.seq)
            )
        ).all()
    types = [e.type for e in events]
    phases = [e.payload["phase"] for e in events if e.type == "task.phase"]
    assert types.index("task.started") < types.index("task.phase")
    assert phases[0] == TaskPhase.PLANNING.value
    assert phases[-1] == TaskPhase.FINALIZING.value
    assert set(phases) == {p.value for p in TaskPhase}
    assert all(a != b for a, b in itertools.pairwise(phases))  # changes only


@pytest.mark.parametrize(
    ("start", "target"),
    [
        ("completed", "running"),
        ("failed", "queued"),
        ("cancelled", "completed"),
        ("cancelling", "queued"),
        ("running", "queued"),
    ],
)
def test_invalid_status_transitions_raise(start: str, target: str) -> None:
    task = ResearchTask(status=start)
    with pytest.raises(InvalidTransition):
        task.status = target


@pytest.mark.parametrize(
    ("start", "target"),
    [
        ("queued", "running"),
        ("queued", "cancelled"),
        ("running", "cancelling"),
        ("running", "completed"),
        ("running", "failed"),
        ("cancelling", "cancelled"),
        ("cancelling", "completed"),
    ],
)
def test_valid_status_transitions(start: str, target: str) -> None:
    task = ResearchTask(status=start)
    task.status = target
    assert task.status == target


async def test_worker_presence_appears_while_running_and_clears_on_shutdown(
    engine: AsyncEngine,
) -> None:
    worker = Worker(
        async_sessionmaker(engine, expire_on_commit=False),
        {},
        WorkerConfig(poll_interval_seconds=0.05, presence_interval_seconds=0.05),
        worker_id="test-worker-1",
    )
    running = asyncio.create_task(worker.run_forever())

    async def rows() -> int:
        async with AsyncSession(engine) as session:
            return int(await session.scalar(select(func.count()).select_from(WorkerHeartbeat)) or 0)

    for _ in range(100):
        if await rows() == 1:
            break
        await asyncio.sleep(0.02)
    assert await rows() == 1
    worker.stop()
    await asyncio.wait_for(running, timeout=5)
    assert await rows() == 0


# --- /api/system/status -------------------------------------------------------------

SECRET = "sk-" + "proj-" + "z" * 40


@pytest.fixture
def status_settings(
    make_settings: Callable[..., Settings], migrated_database: str, tmp_path: Path
) -> Settings:
    return make_settings(
        database_url=migrated_database,
        dev_auth_enabled=True,
        storage_dir=tmp_path,
        llm_api_key=SecretStr(SECRET),
        web_search_api_key=SecretStr(SECRET),
    )


@pytest.fixture
def client(status_settings: Settings) -> Iterator[TestClient]:
    app: FastAPI = create_app(status_settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
async def status_engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    created = create_async_engine(migrated_database, poolclass=NullPool)
    yield created
    await created.dispose()


async def test_system_status_reports_components_without_secrets(
    client: TestClient, status_engine: AsyncEngine
) -> None:
    assert client.get("/api/system/status").status_code == 401
    offline = client.get("/api/system/status", headers=ALICE)
    assert offline.status_code == 200
    assert offline.json()["worker"]["status"] == "offline"

    worker = Worker(async_sessionmaker(status_engine, expire_on_commit=False), {})
    await worker.beat()
    response = client.get("/api/system/status", headers=ALICE)
    body = response.json()
    assert body["auth_mode"] == "dev"
    assert body["database"] == "ok"
    assert body["persistence"]["vector_extension"] == "ok"
    assert body["persistence"]["checkpoints"] in ("ok", "missing")
    assert body["worker"]["status"] == "online"
    assert body["worker"]["workers"] == 1
    assert body["research"]["generation_mode"] == "deterministic"
    assert body["guardrails"]["exports_require_validation"] is True
    me = client.get("/api/auth/me", headers=ALICE).json()
    assert body["workspace_id"] == me["workspace"]["id"]
    # Never keys, connection strings or worker identities.
    text = response.text
    assert SECRET not in text
    assert "postgresql" not in text.replace('"engine":"postgresql"', "")
    assert worker.worker_id not in text


async def test_queued_job_counts_are_workspace_scoped(client: TestClient) -> None:
    created = client.post(
        "/api/research",
        headers=ALICE,
        json={
            "objective": "Assess how AI changes employment in Indian IT services firms.",
            "mode": "quick",
            "sources": {"web": False, "academic": False, "documents": True},
        },
    )
    assert created.status_code == 202
    alice = client.get("/api/system/status", headers=ALICE).json()["worker"]
    bob = client.get("/api/system/status", headers=BOB).json()["worker"]
    assert alice["queued_jobs"] == 1
    assert alice["oldest_queued_seconds"] is not None
    assert bob["queued_jobs"] == 0


async def test_worker_survives_a_database_interruption(engine: AsyncEngine) -> None:
    """The loop backs off on database errors and resumes when the database returns."""
    real = async_sessionmaker(engine, expire_on_commit=False)
    calls = {"n": 0}

    class FlakySessions:
        def __call__(self) -> AsyncSession:
            calls["n"] += 1
            if calls["n"] <= 3:
                raise OperationalError("SELECT 1", {}, OSError("connection refused"))
            return real()

    worker = Worker(
        FlakySessions(),  # type: ignore[arg-type]  # a sessionmaker that fails at first
        {},
        WorkerConfig(
            poll_interval_seconds=0.01, presence_interval_seconds=60, max_backoff_seconds=0.05
        ),
        worker_id="flaky-worker",
    )
    running = asyncio.create_task(worker.run_forever())
    for _ in range(200):
        if calls["n"] > 6:
            break
        await asyncio.sleep(0.01)
    assert not running.done()  # still alive after the failures
    worker.stop()
    await asyncio.wait_for(running, timeout=5)
    assert calls["n"] > 6  # it kept polling once the database came back
