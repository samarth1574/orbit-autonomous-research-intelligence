"""Server-Sent Events over persisted research events (ADR 0008, api-design §7).

- Replays events with `seq > Last-Event-ID` (or `?after=`), then streams new
  ones. The stream only reads `research_events`, so reconnecting never
  re-executes work, and closing the browser never stops a task.
- A dedicated `LISTEN research_events` connection wakes the stream; it falls
  back to polling every 2 s if LISTEN is unavailable (the table stays the
  source of truth, so a missed notification only delays delivery).
- `heartbeat` events carry no `id:` so they never advance the client's cursor.
- Terminal events (`task.completed`, `task.failed`, `task.cancelled`) end it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import psycopg
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.research import ResearchEvent
from app.research.events import CHANNEL, events_after

logger = logging.getLogger("orbit.sse")

TERMINAL_EVENTS = frozenset({"task.completed", "task.failed", "task.cancelled"})
HEARTBEAT_SECONDS = 15.0
POLL_SECONDS = 2.0


def format_event(event: ResearchEvent) -> str:
    data = {
        "seq": event.seq,
        "task_id": str(event.task_id),
        "type": event.type,
        "created_at": event.created_at.isoformat(),
        "payload": event.payload,
    }
    return (
        f"id: {event.seq}\nevent: {event.type}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
    )


def heartbeat() -> str:
    return f'event: heartbeat\ndata: {{"ts":"{datetime.now(UTC).isoformat()}"}}\n\n'


def _libpq_url(settings: Settings) -> str:
    return (
        settings.sqlalchemy_url().set(drivername="postgresql").render_as_string(hide_password=False)
    )


async def _listener(settings: Settings) -> psycopg.AsyncConnection[tuple[object, ...]] | None:
    try:
        conn = await psycopg.AsyncConnection.connect(
            _libpq_url(settings), autocommit=True, connect_timeout=5
        )
        await conn.execute(f"LISTEN {CHANNEL}")
        return conn
    except psycopg.Error as exc:
        logger.warning("LISTEN unavailable; polling", extra={"error_type": type(exc).__name__})
        return None


async def event_stream(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    workspace_id: uuid.UUID,
    task_id: uuid.UUID,
    after: int,
    task_terminal: bool,
) -> AsyncIterator[str]:
    yield "retry: 3000\n\n"
    cursor = after
    listener = await _listener(settings)
    loop = asyncio.get_running_loop()
    last_beat = loop.time()
    try:
        while True:
            async with sessionmaker() as session:
                events = await events_after(session, workspace_id, task_id, cursor)
            for event in events:
                cursor = event.seq
                yield format_event(event)
                if event.type in TERMINAL_EVENTS:
                    return
            if not events and task_terminal:
                return  # finished task with nothing left to replay
            if loop.time() - last_beat >= HEARTBEAT_SECONDS:
                last_beat = loop.time()
                yield heartbeat()
            await _wait(listener, task_id)
    finally:
        if listener is not None:
            with contextlib.suppress(psycopg.Error):
                await listener.close()


async def _wait(
    listener: psycopg.AsyncConnection[tuple[object, ...]] | None, task_id: uuid.UUID
) -> None:
    if listener is None:
        await asyncio.sleep(POLL_SECONDS)
        return
    prefix = f"{task_id}:"
    try:
        async for notify in listener.notifies(timeout=POLL_SECONDS):
            if notify.payload.startswith(prefix):
                return
    except psycopg.Error:
        await asyncio.sleep(POLL_SECONDS)
