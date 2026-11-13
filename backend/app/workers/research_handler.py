"""Research job handler: runs the graph with PostgreSQL checkpoints.

- First attempt: fresh run (`thread_id = task_id`).
- Re-delivered job (the previous worker died; its lease expired): if a
  checkpoint exists, resume from it instead of starting over. This in-flight
  recovery is exercised by `tests/db/test_recovery_db.py`.
- When a research job fails permanently, the task is marked `failed` with
  `worker_lost` / `internal_error` and a `task.failed` event, so no task is
  left `running` forever.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.jobs import Job
from app.models.research import ResearchTask, TaskStatus
from app.research.events import emit
from app.research.runner import run_research
from app.research.runtime import ResearchDeps
from app.workers.runner import JobCancelled, JobFailed

logger = logging.getLogger("orbit.worker.research")
TERMINAL = {TaskStatus.COMPLETED.value, TaskStatus.FAILED.value, TaskStatus.CANCELLED.value}


@dataclass
class ResearchHandler:
    deps: ResearchDeps
    checkpointer: BaseCheckpointSaver[Any] | None = None

    async def __call__(self, job: Job, session: AsyncSession) -> None:
        if job.task_id is None:
            raise JobCancelled("target_missing")
        task = await session.get(ResearchTask, job.task_id, populate_existing=True)
        if task is None or task.workspace_id != job.workspace_id:
            raise JobCancelled("target_missing")
        if task.status in TERMINAL:
            return  # e.g. cancelled while queued; nothing to do
        workspace_id, user_id = task.workspace_id, uuid.UUID(job.payload["user_id"])
        await session.commit()

        resume = False
        if self.checkpointer is not None and job.attempts > 1:
            config: Any = {"configurable": {"thread_id": str(job.task_id)}}
            resume = await self.checkpointer.aget_tuple(config) is not None
        logger.info(
            "research run",
            extra={"task_id": str(job.task_id), "attempt": job.attempts, "resume": resume},
        )
        await run_research(
            self.deps,
            task_id=job.task_id,
            workspace_id=workspace_id,
            user_id=user_id,
            checkpointer=self.checkpointer,
            resume=resume,
        )

        refreshed = await session.get(ResearchTask, job.task_id, populate_existing=True)
        if refreshed is None or refreshed.status not in TERMINAL:
            raise JobFailed("research_incomplete")
        await self._forget_checkpoints(job.task_id)

    async def _forget_checkpoints(self, task_id: uuid.UUID) -> None:
        """A finished run is never resumed, so its checkpoints (which hold raw tool
        output, including document text) are deleted rather than kept forever."""
        if self.checkpointer is None:
            return
        try:
            await self.checkpointer.adelete_thread(str(task_id))
        except Exception as exc:  # cleanup only: never fail a finished task over it
            logger.warning(
                "checkpoint cleanup failed",
                extra={"task_id": str(task_id), "error_type": type(exc).__name__},
            )

    async def on_final_failure(self, job: Job, session: AsyncSession, error_code: str) -> None:
        if job.task_id is None:
            return
        task = await session.get(ResearchTask, job.task_id, populate_existing=True)
        if task is None or task.status in TERMINAL:
            return
        task.status = TaskStatus.FAILED.value
        task.error_code = (
            "worker_lost" if error_code in {"internal_error", "lease_expired"} else error_code
        )
        task.stop_reason = task.stop_reason or "worker_lost"
        task.completed_at = datetime.now(UTC)
        await emit(
            session,
            workspace_id=task.workspace_id,
            task_id=task.id,
            type="task.failed",
            payload={"error_code": task.error_code, "message": "Research could not be completed."},
        )
        await session.commit()
        await self._forget_checkpoints(job.task_id)
