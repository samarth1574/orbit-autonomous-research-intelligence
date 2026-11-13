"""Job queue operations on the `jobs` table (database-design §8).

- `claim_next` uses `FOR UPDATE SKIP LOCKED`, so any number of workers can
  poll safely; a job whose lease expired (worker crash) is claimed again while
  it has attempts left.
- `reap_exhausted` fails jobs whose lease expired on their last attempt, so a
  job that keeps crashing its worker cannot loop forever.
- Leases are renewed by `renew_lease` while a job runs.
- Retries use exponential backoff; after `max_attempts` the job fails.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import TextClause, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.jobs import Job, JobStatus

DEFAULT_LEASE_SECONDS = 120
_CLAIM = text(
    """
    UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_by = :worker,
           locked_at = now(), lease_expires_at = now() + make_interval(secs => :lease),
           updated_at = now()
    WHERE id = (
        SELECT id FROM jobs
        WHERE (status = 'queued' AND run_after <= now())
           OR (status = 'running' AND lease_expires_at < now() AND attempts < max_attempts)
        ORDER BY run_after, created_at
        FOR UPDATE SKIP LOCKED
        LIMIT 1)
    RETURNING id
    """
)


_REAP = text(
    """
    UPDATE jobs SET status = 'failed', last_error_code = 'lease_expired', locked_by = NULL,
           locked_at = NULL, lease_expires_at = NULL, updated_at = now()
    WHERE id IN (
        SELECT id FROM jobs
        WHERE status = 'running' AND lease_expires_at < now() AND attempts >= max_attempts
        FOR UPDATE SKIP LOCKED)
    RETURNING id
    """
)


async def reap_exhausted(session: AsyncSession) -> list[Job]:
    """Fail jobs whose worker died on their final attempt; returns them for hooks."""
    ids = list((await session.scalars(_REAP)).all())
    await session.commit()
    if not ids:
        return []
    jobs = (await session.scalars(select(Job).where(Job.id.in_(ids)))).all()
    return list(jobs)


def _now_plus(seconds: int) -> TextClause:
    return text("now() + make_interval(secs => :secs)").bindparams(secs=int(seconds))


async def claim_next(
    session: AsyncSession, worker_id: str, lease_seconds: int = DEFAULT_LEASE_SECONDS
) -> Job | None:
    job_id = await session.scalar(_CLAIM, {"worker": worker_id, "lease": lease_seconds})
    await session.commit()
    if job_id is None:
        return None
    return await session.get(Job, job_id, populate_existing=True)


async def renew_lease(
    session: AsyncSession, job_id: uuid.UUID, worker_id: str, lease_seconds: int
) -> bool:
    result = await session.execute(
        update(Job)
        .where(Job.id == job_id, Job.locked_by == worker_id, Job.status == JobStatus.RUNNING.value)
        .values(lease_expires_at=_now_plus(lease_seconds))
    )
    await session.commit()
    return bool(getattr(result, "rowcount", 0))


async def complete(session: AsyncSession, job_id: uuid.UUID, worker_id: str) -> bool:
    """Mark the job succeeded; False if this worker no longer holds it."""
    return await _finish(session, job_id, worker_id, JobStatus.SUCCEEDED, None)


async def cancel(session: AsyncSession, job_id: uuid.UUID, worker_id: str, code: str) -> None:
    await _finish(session, job_id, worker_id, JobStatus.CANCELLED, code)


async def fail(
    session: AsyncSession, job: Job, worker_id: str, error_code: str, *, retryable: bool
) -> JobStatus:
    """Requeue with backoff if retryable and attempts remain, else mark failed."""
    if retryable and job.attempts < job.max_attempts:
        delay = timedelta(seconds=min(300, 5 * 2 ** (job.attempts - 1)))
        await session.execute(
            update(Job)
            .where(
                Job.id == job.id,
                Job.locked_by == worker_id,
                # A job cancelled meanwhile (e.g. its document was deleted) stays cancelled.
                Job.status == JobStatus.RUNNING.value,
            )
            .values(
                status=JobStatus.QUEUED.value,
                run_after=_now_plus(int(delay.total_seconds())),
                locked_by=None,
                locked_at=None,
                lease_expires_at=None,
                last_error_code=error_code,
            )
        )
        await session.commit()
        return JobStatus.QUEUED
    await _finish(session, job.id, worker_id, JobStatus.FAILED, error_code)
    return JobStatus.FAILED


async def _finish(
    session: AsyncSession,
    job_id: uuid.UUID,
    worker_id: str,
    status: JobStatus,
    error_code: str | None,
) -> bool:
    result = await session.execute(
        update(Job)
        .where(
            Job.id == job_id,
            Job.locked_by == worker_id,
            Job.status == JobStatus.RUNNING.value,
        )
        .values(
            status=status.value,
            last_error_code=error_code,
            locked_by=None,
            locked_at=None,
            lease_expires_at=None,
        )
    )
    await session.commit()
    return bool(getattr(result, "rowcount", 0))
