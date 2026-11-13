"""Run one research task through the compiled graph."""

from __future__ import annotations

import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.research.graph import RECURSION_LIMIT, build_graph
from app.research.runtime import ResearchDeps, ResearchState


async def run_research(
    deps: ResearchDeps,
    *,
    task_id: uuid.UUID,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    resume: bool = False,
) -> dict[str, Any]:
    """Execute a task, or with `resume=True` continue it from its last checkpoint.

    Resuming (`ainvoke(None, ...)`) re-runs only the node that was in flight when
    the previous worker died; nodes are idempotent on replay through unique
    constraints (evidence content hash, claim text hash, step keys).

    `thread_id = task_id`, so checkpoints are per task (database-design §8).
    """
    compiled = build_graph(deps).compile(checkpointer=checkpointer)
    config: RunnableConfig = {
        "configurable": {"thread_id": str(task_id)},
        "recursion_limit": RECURSION_LIMIT,
    }
    initial: ResearchState = {
        "task_id": str(task_id),
        "workspace_id": str(workspace_id),
        "user_id": str(user_id),
    }
    result: dict[str, Any] = await compiled.ainvoke(None if resume else initial, config)
    return result
