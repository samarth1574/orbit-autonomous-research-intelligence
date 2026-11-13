# 0002 — Durable execution through a PostgreSQL job queue

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

Research tasks and document ingestion run for seconds to many minutes. The
brief forbids relying on untracked in-memory background tasks, requires that
client disconnects never destroy a running task, and allows Redis only where
justified. PostgreSQL is already the system of record, holds research events
and LangGraph checkpoints, and must be running for anything to work.

## Decision

- A `jobs` table in PostgreSQL is the queue. Each job has `kind`
  (`research.run`, `document.ingest`, …), `payload` (JSONB with IDs only, never
  secrets), `workspace_id`, `status` (`queued`, `running`, `succeeded`,
  `failed`, `cancelled`), `attempts`, `max_attempts`, `run_after`,
  `locked_by`, `lease_expires_at`, `last_error_code` and timestamps.
- **Transactional enqueue:** the API inserts the domain row (for example the
  `research_task`), the job and the first event in one transaction. A task
  can never exist without its job, and vice versa.
- **Claiming:** workers run
  `SELECT … WHERE status = 'queued' AND run_after <= now() ORDER BY run_after
  FOR UPDATE SKIP LOCKED LIMIT 1`, then set `status = 'running'`, `locked_by`
  and a lease (`lease_expires_at`).
- **Leases and heartbeats:** a running worker extends its lease periodically.
  A job whose lease has expired is treated as abandoned and may be reclaimed;
  `attempts` increments on each claim.
- **Retries:** transient failures re-queue with exponential backoff until
  `max_attempts`; then the job and its domain row become `failed` with a safe
  error code. Handlers must be idempotent on re-delivery.
- **Cancellation:** a cancel request sets a flag on the task; the worker
  checks it between graph nodes and finishes the job as `cancelled`.
- **Rate limiting** needs no Redis initially: quota-style limits (task
  creation, concurrent tasks, uploads) are counted in PostgreSQL, and the
  general per-user request limit is an in-process token bucket per API
  instance (best-effort; see [known limitations](../known-limitations.md)).
  Redis is revisited only if a measured need appears, such as exact
  multi-instance request limiting.

## Consequences

Positive:

- One stateful dependency to run, back up and reason about.
- Enqueue is atomic with business writes — no outbox or dual-write problem.
- Workers scale horizontally because `SKIP LOCKED` prevents double claims.

Negative:

- Polling adds small latency and load; mitigated with `LISTEN/NOTIFY`
  wake-ups and a modest poll interval.
- We own retry, lease and dead-job logic, and must test it (Phase 8).
- At very high throughput a dedicated broker would be more efficient; ORBIT's
  workload (tens of concurrent long tasks) is far below that.
- "Resume mid-graph after a crash" is not guaranteed by the queue alone; it
  depends on LangGraph checkpoints and is claimed only once tested.

## Alternatives considered

- **Redis + arq / RQ / Celery:** proven, but adds a second stateful service
  and a dual write between PostgreSQL and the broker. Not justified at this
  scale. Kept as the first option if measurements demand it.
- **FastAPI `BackgroundTasks` or in-process asyncio tasks:** not durable;
  work is lost on restart or deploy. Rejected outright by the brief.
- **Temporal or similar workflow engines:** excellent durability semantics,
  but operationally heavy for a portfolio-scale, single-team system.
