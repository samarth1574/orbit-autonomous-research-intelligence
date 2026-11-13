"""Run dependencies, graph state and shared helpers for research nodes."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, TypedDict

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.principal import WorkspaceScope
from app.core.config import Settings
from app.models.research import ResearchTask
from app.providers.base import EmbeddingProvider, LLMProvider
from app.rag.retrieval import Retriever
from app.research.budgets import Budget
from app.tools.registry import ToolRegistry


@dataclass
class ResearchDeps:
    settings: Settings
    sessionmaker: async_sessionmaker[AsyncSession]
    registry: ToolRegistry
    retriever: Retriever
    embedder: EmbeddingProvider
    http: httpx.AsyncClient | None = None
    llm: LLMProvider | None = None  # None → deterministic heuristic roles


class ResearchState(TypedDict, total=False):
    """Small, serializable graph state: IDs and counters; artifacts live in rows."""

    task_id: str
    workspace_id: str
    user_id: str
    plan_version: int
    plan_revisions: int
    followup_rounds: int
    pending_step_ids: list[str]
    raw_items: list[dict[str, Any]]
    round_evidence_ids: list[str]
    new_evidence_last_round: int
    seen_queries: list[str]
    selected_gaps: list[dict[str, Any]]
    revision_reason: str | None
    research_deadline: float
    hard_deadline: float
    stop_reason: str | None
    halt: bool
    phase: str  # TaskPhase of the last node that ran
    error_code: str | None
    conflict_followup_done: bool
    synthesis_attempts: int
    guardrail_failures: list[str]
    report_id: str | None


def ids(state: ResearchState) -> tuple[uuid.UUID, uuid.UUID]:
    return uuid.UUID(state["task_id"]), uuid.UUID(state["workspace_id"])


def scope_of(state: ResearchState) -> WorkspaceScope:
    return WorkspaceScope(uuid.UUID(state["workspace_id"]), uuid.UUID(state["user_id"]))


async def load_task(session: AsyncSession, state: ResearchState) -> ResearchTask:
    task_id, workspace_id = ids(state)
    task = await session.scalar(
        select(ResearchTask).where(
            ResearchTask.workspace_id == workspace_id, ResearchTask.id == task_id
        )
    )
    if task is None:
        raise LookupError("task_missing")
    return task


def budget_of(task: ResearchTask) -> Budget:
    return Budget.from_dict(task.budgets)


def bump_usage(task: ResearchTask, **counters: int) -> None:
    usage = dict(task.usage or {})
    for key, value in counters.items():
        usage[key] = int(usage.get(key, 0)) + value
    task.usage = usage


def usage_of(task: ResearchTask, key: str) -> int:
    return int((task.usage or {}).get(key, 0))


def now() -> float:
    return time.time()
