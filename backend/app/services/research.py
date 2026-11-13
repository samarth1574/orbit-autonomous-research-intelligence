"""Research task use cases (api-design §4). Every function is workspace-scoped."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import WorkspaceScope
from app.core.config import LLMProviderKind, Settings
from app.core.errors import AppError, ErrorCode
from app.db.base import new_id
from app.models.documents import Document, DocumentStatus
from app.models.jobs import Job, JobKind, JobStatus
from app.models.research import GenerationMode, ResearchMode, ResearchTask, TaskStatus
from app.research.budgets import budget_for
from app.research.events import emit

TASKS_PER_HOUR = 20
ACTIVE_TASK_LIMIT = 3
ACTIVE = (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value, TaskStatus.CANCELLING.value)


def generation_mode_for(settings: Settings) -> GenerationMode:
    return (
        GenerationMode.DETERMINISTIC
        if settings.llm_provider is LLMProviderKind.DETERMINISTIC
        else GenerationMode.LIVE
    )


async def create_task(
    session: AsyncSession,
    scope: WorkspaceScope,
    settings: Settings,
    *,
    objective: str,
    mode: ResearchMode,
    sources: dict[str, bool],
    document_ids: list[uuid.UUID],
    idempotency_key: str | None = None,
) -> tuple[ResearchTask, bool]:
    """Create task + job + `task.created` event atomically. Returns (task, created)."""
    # Serialize task creation per workspace for the rest of this transaction, so two
    # concurrent requests can neither both pass the rate and concurrency limits nor
    # race on the same Idempotency-Key.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"orbit:create-task:{scope.workspace_id}"},
    )
    if idempotency_key:
        existing = await session.scalar(
            select(ResearchTask).where(
                ResearchTask.workspace_id == scope.workspace_id,
                ResearchTask.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return existing, False

    recent = await session.scalar(
        select(func.count())
        .select_from(ResearchTask)
        .where(
            ResearchTask.workspace_id == scope.workspace_id,
            ResearchTask.created_at > datetime.now(UTC) - timedelta(hours=1),
        )
    )
    if (recent or 0) >= TASKS_PER_HOUR:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            429,
            details=[{"field": "", "issue": "task_rate"}],
            headers={"Retry-After": "600"},
        )
    active = await session.scalar(
        select(func.count())
        .select_from(ResearchTask)
        .where(ResearchTask.workspace_id == scope.workspace_id, ResearchTask.status.in_(ACTIVE))
    )
    if (active or 0) >= ACTIVE_TASK_LIMIT:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            429,
            details=[{"field": "", "issue": "concurrent_task_limit"}],
            headers={"Retry-After": "60"},
        )
    if document_ids:
        found = set(
            (
                await session.scalars(
                    select(Document.id).where(
                        Document.workspace_id == scope.workspace_id,
                        Document.id.in_(document_ids),
                        Document.status == DocumentStatus.READY.value,
                    )
                )
            ).all()
        )
        if found != set(document_ids):  # unknown and foreign IDs look the same
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                422,
                details=[{"field": "document_ids", "issue": "unknown_document"}],
            )

    budget = budget_for(mode)
    generation = generation_mode_for(settings)
    task = ResearchTask(
        id=new_id(),
        workspace_id=scope.workspace_id,
        created_by=scope.user_id,
        objective=" ".join(objective.split()),
        mode=mode.value,
        status=TaskStatus.QUEUED.value,
        generation_mode=generation.value,
        budgets=budget.as_dict(),
        usage={},
        options={**sources, "document_ids": [str(d) for d in document_ids]},
        idempotency_key=idempotency_key,
    )
    session.add(task)
    await session.flush()
    session.add(
        Job(
            workspace_id=scope.workspace_id,
            kind=JobKind.RESEARCH_TASK.value,
            task_id=task.id,
            payload={"task_id": str(task.id), "user_id": str(scope.user_id)},
            status=JobStatus.QUEUED.value,
        )
    )
    await emit(
        session,
        workspace_id=scope.workspace_id,
        task_id=task.id,
        type="task.created",
        payload={
            "mode": mode.value,
            "generation_mode": generation.value,
            "budgets": budget.as_dict(),
        },
    )
    await session.commit()
    await session.refresh(task)
    return task, True
