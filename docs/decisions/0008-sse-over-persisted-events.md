# 0008 — SSE served from persisted research events

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

Users watch long research tasks live and must be able to close the browser,
reconnect, or come back later without losing progress or triggering duplicate
work. The brief requires SSE with typed event names, event IDs, timestamps,
reconnect support, safe error events, heartbeats, no duplicate execution on
reconnect, no secret leakage and clear cancellation semantics.

## Decision

- The worker writes every progress event to the `research_events` table in
  the same transaction as the state change it describes. The table is the
  single source of truth for the stream.
- **Event identity:** each event carries a per-task sequence number
  (`research_events.seq`), assigned by incrementing `research_tasks.event_seq`
  inside the event's transaction; the SSE `id:` field is that value. A
  global `BIGSERIAL` was rejected as the stream position because concurrent
  writers can commit IDs out of order, letting a resuming client skip an
  event.
- **Stream endpoint:** `GET /api/research/{task_id}/stream` (authenticated and
  workspace-scoped) sends events with `id`, typed `event:` name and a JSON
  `data:` payload containing a UTC timestamp.
- **Replay:** on connect, the server reads the `Last-Event-ID` header (or an
  equivalent query parameter for clients that cannot set headers) and replays
  all of that task's events with a greater ID, then continues live.
- **Wake-ups:** the worker issues `NOTIFY` after committing events; the API
  `LISTEN`s and re-queries the table. `NOTIFY` carries no data the client
  relies on. A short polling interval is the fallback if a notification is
  missed.
- **Heartbeats:** an SSE comment line is sent periodically so proxies keep
  the connection open.
- **Termination:** terminal events (`task.completed`, `task.failed`,
  `task.cancelled`) end the stream; a client connecting after completion
  receives the replay and the terminal event, then the stream closes.
- **Disconnects never cancel a task.** Cancellation is only
  `POST /api/research/{task_id}/cancel`.
- Event payloads are built from allowlisted fields and pass through
  redaction; errors are sent as `task.failed` / error events with safe codes,
  never raw exception text.

## Consequences

Positive:

- Reconnects and late joins are correct by construction — the stream is a
  query over durable rows, not an in-memory channel.
- The stream endpoint only reads; it cannot start or repeat execution.
- The same rows power the timeline view after the task finishes.

Negative:

- Every event is a database write; event granularity must stay moderate
  (node-level and meaningful sub-steps, not token streaming).
- Each open stream holds a connection and a `LISTEN` session; connection
  pool sizing must account for concurrent viewers.
- SSE is one-way; client actions (cancel) use normal REST calls.

## Alternatives considered

- **WebSockets:** bidirectional, but more infrastructure for a one-way feed,
  and reconnect/replay semantics would still need persisted events.
- **In-memory pub/sub inside the API:** loses events on restart and breaks
  with more than one API instance. Rejected.
- **Client polling only:** simple and robust, but higher latency and more
  load; kept implicitly as the fallback behaviour of the stream itself.
