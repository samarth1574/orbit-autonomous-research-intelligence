"""Database harness shared by the evaluation suites.

Every suite works in its own dedicated evaluation workspace (a dev identity
that is never used by people) and starts from an empty workspace, so runs do
not depend on each other. Documents enter through the same code a user upload
takes: `create_document` (content sniffing, size/dedupe rules, ingestion job)
followed by the worker's `IngestionHandler` (parse → chunk → embed → persist).
Research tasks are created with `create_task` and run through the real graph.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.principal import Principal, VerifiedIdentity
from app.core.config import Settings
from app.models.documents import Document, Source
from app.models.identity import AuthProvider
from app.models.jobs import Job, JobStatus
from app.models.research import ResearchMode, ResearchTask
from app.providers.base import EmbeddingProvider, LLMProvider, Reranker
from app.rag.retrieval import Retriever
from app.rag.storage import FileStorage
from app.research.runner import run_research
from app.research.runtime import ResearchDeps
from app.services.documents import create_document
from app.services.identity import provision_principal
from app.services.research import create_task
from app.tools.defaults import network_tools
from app.tools.kb import kb_tools
from app.tools.registry import ToolRegistry
from app.workers.handlers import IngestionHandler


async def eval_principal(session: AsyncSession, name: str) -> Principal:
    """A dedicated evaluation identity (`orbit-eval-*`) and its personal workspace."""
    return await provision_principal(
        session,
        VerifiedIdentity(provider=AuthProvider.DEV, external_id=name, display_name=name),
    )


async def reset_workspace(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    """Delete everything an earlier evaluation run left in the workspace.

    Tasks first (evidence, claims, reports … cascade), then jobs, sources
    (evidence referenced them) and documents (chunks cascade).
    """
    await session.execute(delete(ResearchTask).where(ResearchTask.workspace_id == workspace_id))
    await session.execute(delete(Job).where(Job.workspace_id == workspace_id))
    await session.execute(delete(Source).where(Source.workspace_id == workspace_id))
    await session.execute(delete(Document).where(Document.workspace_id == workspace_id))
    await session.commit()


@dataclass(frozen=True)
class Uploaded:
    document_id: uuid.UUID
    filename: str
    media_type: str
    status: str
    error_code: str | None
    chunk_count: int | None
    page_count: int | None


async def upload_document(
    session: AsyncSession,
    principal: Principal,
    *,
    filename: str,
    data: bytes,
    title: str | None,
    storage: FileStorage,
    embedder: EmbeddingProvider,
    settings: Settings,
) -> Uploaded:
    """Upload through `create_document`, then run the queued ingestion job."""
    document = await create_document(
        session, principal.scope, filename=filename, data=data, title=title, storage=storage
    )
    job = await session.scalar(
        select(Job).where(
            Job.workspace_id == principal.workspace_id, Job.document_id == document.id
        )
    )
    if job is None:  # pragma: no cover - create_document always enqueues one
        raise RuntimeError("upload did not enqueue an ingestion job")
    handler = IngestionHandler(settings=settings, storage=storage, embedder=embedder)
    await handler(job, session)
    await session.execute(
        update(Job).where(Job.id == job.id).values(status=JobStatus.SUCCEEDED.value)
    )
    await session.commit()
    refreshed = await session.scalar(
        select(Document).where(
            Document.workspace_id == principal.workspace_id, Document.id == document.id
        )
    )
    assert refreshed is not None  # noqa: S101 - just created in this workspace
    return Uploaded(
        refreshed.id,
        refreshed.original_filename,
        refreshed.media_type,
        refreshed.status,
        refreshed.error_code,
        refreshed.chunk_count,
        refreshed.page_count,
    )


def research_registry(settings: Settings) -> ToolRegistry:
    """The production tool set: knowledge base + network tools (fixtures offline)."""
    return ToolRegistry([*kb_tools(), *network_tools(settings)])


def research_deps(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    embedder: EmbeddingProvider,
    *,
    reranker: Reranker | None = None,
    llm: LLMProvider | None = None,
) -> ResearchDeps:
    return ResearchDeps(
        settings=settings,
        sessionmaker=sessionmaker,
        registry=research_registry(settings),
        retriever=Retriever(embedder, reranker),
        embedder=embedder,
        llm=llm,
    )


async def run_task(
    deps: ResearchDeps,
    principal: Principal,
    *,
    objective: str,
    mode: ResearchMode,
    sources: Mapping[str, bool],
    document_ids: Sequence[uuid.UUID] = (),
    budget_overrides: Mapping[str, Any] | None = None,
) -> ResearchTask:
    """Create a task the way the API does and run it to completion in-process."""
    async with deps.sessionmaker() as session:
        task, _ = await create_task(
            session,
            principal.scope,
            deps.settings,
            objective=objective,
            mode=mode,
            sources=dict(sources),
            document_ids=list(document_ids),
        )
        if budget_overrides:
            task.budgets = {**task.budgets, **budget_overrides}
            await session.commit()
        task_id = task.id
    await run_research(
        deps,
        task_id=task_id,
        workspace_id=principal.workspace_id,
        user_id=principal.user_id,
    )
    async with deps.sessionmaker() as session:
        refreshed = await session.get(ResearchTask, task_id)
        assert refreshed is not None  # noqa: S101 - created above
        return refreshed
