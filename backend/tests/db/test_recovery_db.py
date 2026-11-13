"""In-flight recovery: a worker dies mid-graph; the re-delivered job resumes
from the last PostgreSQL checkpoint instead of starting over."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.auth.principal import VerifiedIdentity
from app.core.config import Settings
from app.models.identity import AuthProvider
from app.models.jobs import JobKind
from app.models.research import (
    Claim,
    Evidence,
    ResearchEvent,
    ResearchMode,
    ResearchReport,
    ResearchTask,
)
from app.research import nodes as N
from app.services.identity import provision_principal
from app.services.research import create_task
from app.workers import queue
from app.workers.research_handler import ResearchHandler
from app.workers.runner import Worker
from tests.db.research_support import checkpointer, research_deps

pytestmark = pytest.mark.db


class WorkerCrash(BaseException):
    """Escapes every `except Exception` — like the process being killed."""


@pytest.fixture
async def engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    yield engine
    await engine.dispose()


async def test_worker_crash_mid_run_resumes_from_checkpoint(
    engine: AsyncEngine,
    make_settings: Callable[..., Settings],
    migrated_database: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(database_url=migrated_database, storage_dir=tmp_path)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        principal = await provision_principal(
            session, VerifiedIdentity(AuthProvider.DEV, "dev-alice")
        )
        task, _ = await create_task(
            session,
            principal.scope,
            settings,
            mode=ResearchMode.STANDARD,
            document_ids=[],
            objective=(
                "Assess how AI affects employment in Indian IT services,"
                " manufacturing and healthcare."
            ),
            sources={"documents": False, "academic": True, "web": True},
        )

    original = N.verify_claims
    calls = {"n": 0}

    async def crash_once(deps: Any, state: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise WorkerCrash
        return await original(deps, state)

    monkeypatch.setattr(N, "verify_claims", crash_once)
    async with checkpointer(migrated_database) as saver:
        handler = ResearchHandler(research_deps(engine, settings), saver)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            job = await queue.claim_next(session, "worker-1", lease_seconds=60)
            assert job is not None
            assert job.attempts == 1
            with pytest.raises(WorkerCrash):
                await handler(job, session)  # worker 1 "dies" inside verify_claims

        async with AsyncSession(engine) as session:
            mid = await session.get(ResearchTask, task.id)
            assert mid is not None
            assert mid.status == "running"
            evidence_before = await session.scalar(
                select(func.count()).select_from(Evidence).where(Evidence.task_id == task.id)
            )
            claims_before = await session.scalar(
                select(func.count()).select_from(Claim).where(Claim.task_id == task.id)
            )
            assert evidence_before
            assert claims_before
            # The lease of the dead worker expires.
            await session.execute(
                text("UPDATE jobs SET lease_expires_at = now() - interval '1 second'")
            )
            await session.commit()

        async with AsyncSession(engine, expire_on_commit=False) as session:
            job = await queue.claim_next(session, "worker-2", lease_seconds=60)
            assert job is not None
            assert job.attempts == 2
            await handler(job, session)
            await queue.complete(session, job.id, "worker-2")

    async with AsyncSession(engine) as session:
        done = await session.get(ResearchTask, task.id)
        assert done is not None
        assert done.status == "completed", done.error_code
        # The finished run's checkpoints (raw tool output) are deleted (audit L7).
        remaining = await session.scalar(
            text("SELECT count(*) FROM langgraph.checkpoints WHERE thread_id = :t"),
            {"t": str(task.id)},
        )
        assert remaining == 0
        # Resumed, not restarted: earlier work is reused and not duplicated.
        assert (
            await session.scalar(
                select(func.count()).select_from(Evidence).where(Evidence.task_id == task.id)
            )
            == evidence_before
        )
        assert (
            await session.scalar(
                select(func.count()).select_from(Claim).where(Claim.task_id == task.id)
            )
            == claims_before
        )
        types = (
            await session.scalars(
                select(ResearchEvent.type)
                .where(ResearchEvent.task_id == task.id)
                .order_by(ResearchEvent.seq)
            )
        ).all()
        assert types.count("task.started") == 1
        assert types.count("plan.created") == 1
        seqs = (
            await session.scalars(
                select(ResearchEvent.seq)
                .where(ResearchEvent.task_id == task.id)
                .order_by(ResearchEvent.seq)
            )
        ).all()
        assert seqs == list(range(1, len(seqs) + 1))
        report = await session.scalar(
            select(ResearchReport).where(ResearchReport.task_id == task.id)
        )
        assert report is not None
        assert report.status == "validated"


async def test_a_job_whose_worker_dies_on_its_last_attempt_fails_the_task(
    engine: AsyncEngine,
    make_settings: Callable[..., Settings],
    migrated_database: str,
    tmp_path: Path,
) -> None:
    """A job that keeps killing its worker must not be reclaimed forever."""
    settings = make_settings(database_url=migrated_database, storage_dir=tmp_path)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        principal = await provision_principal(
            session, VerifiedIdentity(AuthProvider.DEV, "dev-alice")
        )
        task, _ = await create_task(
            session,
            principal.scope,
            settings,
            mode=ResearchMode.QUICK,
            document_ids=[],
            objective="Assess how AI affects employment in Indian IT services.",
            sources={"documents": False, "academic": True, "web": False},
        )
        await session.execute(text("UPDATE jobs SET max_attempts = 2"))
        await session.commit()

    async with checkpointer(migrated_database) as saver:
        handler = ResearchHandler(research_deps(engine, settings), saver)
        worker = Worker(
            async_sessionmaker(engine, expire_on_commit=False), {JobKind.RESEARCH_TASK: handler}
        )
        for attempt in (1, 2):  # each worker "dies" holding the lease
            async with AsyncSession(engine, expire_on_commit=False) as session:
                job = await queue.claim_next(session, f"worker-{attempt}", lease_seconds=60)
                assert job is not None
                assert job.attempts == attempt
                await session.execute(
                    text("UPDATE jobs SET lease_expires_at = now() - interval '1 second'")
                )
                await session.commit()

        assert await worker.reap() == 1
        async with AsyncSession(engine, expire_on_commit=False) as session:
            assert await queue.claim_next(session, "worker-3", lease_seconds=60) is None

    async with AsyncSession(engine) as session:
        failed = await session.get(ResearchTask, task.id)
        assert failed is not None
        assert (failed.status, failed.error_code) == ("failed", "worker_lost")
        last = await session.scalar(
            select(ResearchEvent.type)
            .where(ResearchEvent.task_id == task.id)
            .order_by(ResearchEvent.seq.desc())
            .limit(1)
        )
        assert last == "task.failed"
        job_state = (await session.execute(text("SELECT status, last_error_code FROM jobs"))).one()
        assert tuple(job_state) == ("failed", "lease_expired")
