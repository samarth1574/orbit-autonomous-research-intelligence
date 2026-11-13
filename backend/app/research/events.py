"""Persisted research events (api-design §7, database-design §5).

`seq` is assigned by incrementing `research_tasks.event_seq` inside the same
transaction as the insert; the row lock serializes writers per task, so `seq`
order equals commit order and `Last-Event-ID` replay never skips an event.
A `NOTIFY` wakes SSE streams; the table stays the source of truth.

Payloads carry IDs, counts and short safe text only — never secrets, raw tool
output, provider responses or file paths.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact_value
from app.models.research import ResearchEvent, ResearchTask

CHANNEL = "research_events"
MAX_TEXT = 280


def _safe(payload: dict[str, Any]) -> dict[str, Any]:
    def clip(value: Any) -> Any:
        if isinstance(value, str):
            return value[:MAX_TEXT]
        if isinstance(value, list):
            return [clip(v) for v in value[:200]]
        if isinstance(value, dict):
            return {k: clip(v) for k, v in value.items()}
        return value

    redacted: dict[str, Any] = redact_value(payload)
    return {k: clip(v) for k, v in redacted.items()}


async def emit(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    task_id: uuid.UUID,
    type: str,
    payload: dict[str, Any] | None = None,
) -> int:
    """Append an event in the caller's transaction; returns its sequence number."""
    seq = (
        await session.execute(
            update(ResearchTask)
            .where(ResearchTask.workspace_id == workspace_id, ResearchTask.id == task_id)
            .values(event_seq=ResearchTask.event_seq + 1)
            .returning(ResearchTask.event_seq)
        )
    ).scalar_one()
    session.add(
        ResearchEvent(
            workspace_id=workspace_id,
            task_id=task_id,
            seq=seq,
            type=type,
            payload=_safe(payload or {}),
        )
    )
    await session.execute(
        text("SELECT pg_notify(:channel, :message)"),
        {"channel": CHANNEL, "message": f"{task_id}:{seq}"},
    )
    return int(seq)


async def events_after(
    session: AsyncSession, workspace_id: uuid.UUID, task_id: uuid.UUID, after: int, limit: int = 500
) -> list[ResearchEvent]:
    rows = await session.scalars(
        select(ResearchEvent)
        .where(
            ResearchEvent.workspace_id == workspace_id,
            ResearchEvent.task_id == task_id,
            ResearchEvent.seq > after,
        )
        .order_by(ResearchEvent.seq)
        .limit(limit)
    )
    return list(rows)
