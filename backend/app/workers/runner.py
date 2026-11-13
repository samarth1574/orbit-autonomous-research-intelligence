"""Worker loop: claim → run handler (renewing the lease) → complete / retry / fail.

Handlers are registered per job kind. A handler raises `RetryableJobError`
for transient failures (e.g. an embedding provider outage) and `JobFailed`
for permanent ones; anything else is treated as retryable and logged.
Shutdown is graceful: the current job finishes before the loop exits.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.models.jobs import Job, JobKind, JobStatus, WorkerHeartbeat
from app.workers import queue

logger = logging.getLogger("orbit.worker")


class RetryableJobError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class JobFailed(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class JobCancelled(Exception):
    def __init__(self, code: str = "cancelled") -> None:
        super().__init__(code)
        self.code = code


Handler = Callable[[Job, AsyncSession], Awaitable[None]]


@dataclass
class WorkerConfig:
    poll_interval_seconds: float = 1.0
    lease_seconds: int = queue.DEFAULT_LEASE_SECONDS
    presence_interval_seconds: float = 10.0
    max_backoff_seconds: float = 30.0


class Worker:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        handlers: dict[JobKind, Handler],
        config: WorkerConfig | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._handlers = handlers
        self._config = config or WorkerConfig()
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        self._stop = asyncio.Event()
        self.jobs_processed = 0
        self._current_kind: str | None = None

    def stop(self) -> None:
        self._stop.set()

    async def run_forever(self) -> None:
        logger.info("worker started", extra={"worker_id": self.worker_id})
        presence = asyncio.create_task(self._presence())
        failures = 0
        try:
            while not self._stop.is_set():
                try:
                    ran = await self.run_once()
                    failures = 0
                except (SQLAlchemyError, OSError) as exc:
                    # Database interruption: keep the process alive and back off;
                    # leases make any job that was in flight claimable again.
                    failures += 1
                    ran = False
                    logger.warning(
                        "worker loop error; backing off",
                        extra={"error_type": type(exc).__name__, "consecutive": failures},
                    )
                if not ran:
                    delay = min(
                        self._config.poll_interval_seconds * 2 ** min(failures, 5),
                        self._config.max_backoff_seconds,
                    )
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._stop.wait(), delay)
        finally:
            self._stop.set()
            await presence
        logger.info("worker stopped", extra={"worker_id": self.worker_id})

    async def beat(self) -> None:
        """Upsert this worker's heartbeat row (what `/api/system/status` reads)."""
        async with self._sessionmaker() as session:
            values = {
                "worker_id": self.worker_id,
                "current_job_kind": self._current_kind,
                "jobs_processed": self.jobs_processed,
                "app_version": __version__,
            }
            await session.execute(
                insert(WorkerHeartbeat)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[WorkerHeartbeat.worker_id],
                    set_={**values, "last_seen_at": func.now()},
                )
            )
            await session.commit()

    async def _presence(self) -> None:
        while not self._stop.is_set():
            try:
                await self.beat()
            except (SQLAlchemyError, OSError) as exc:  # database interruption: keep working
                logger.warning("heartbeat failed", extra={"error_type": type(exc).__name__})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self._config.presence_interval_seconds)
        try:
            async with self._sessionmaker() as session:
                await session.execute(
                    delete(WorkerHeartbeat).where(WorkerHeartbeat.worker_id == self.worker_id)
                )
                await session.commit()
        except (SQLAlchemyError, OSError) as exc:
            logger.warning("heartbeat cleanup failed", extra={"error_type": type(exc).__name__})

    async def reap(self) -> int:
        """Fail exhausted jobs abandoned by dead workers and run their failure hooks."""
        async with self._sessionmaker() as session:
            jobs = await queue.reap_exhausted(session)
            for job in jobs:
                handler = self._handlers.get(JobKind(job.kind))
                hook = getattr(handler, "on_final_failure", None)
                if hook is not None:
                    await hook(job, session, "lease_expired")
                logger.warning(
                    "job failed after its worker was lost",
                    extra={"job_id": str(job.id), "kind": job.kind, "attempt": job.attempts},
                )
            return len(jobs)

    async def run_once(self) -> bool:
        """Claim and run at most one job. Returns True if a job was run."""
        await self.reap()
        async with self._sessionmaker() as session:
            job = await queue.claim_next(session, self.worker_id, self._config.lease_seconds)
            if job is None:
                return False
            log = {"job_id": str(job.id), "kind": job.kind, "attempt": job.attempts}
            handler = self._handlers.get(JobKind(job.kind))
            if handler is None:
                await queue.fail(session, job, self.worker_id, "no_handler", retryable=False)
                return True
            lost = asyncio.Event()
            work: asyncio.Future[None] = asyncio.ensure_future(handler(job, session))
            heartbeat = asyncio.create_task(self._heartbeat(job.id, work, lost))
            self._current_kind = job.kind
            try:
                await work
            except asyncio.CancelledError:
                if not lost.is_set():
                    raise
                # Another worker owns the job now; leave every state change to it.
                await session.rollback()
                logger.warning("job abandoned after losing its lease", extra=log)
            except JobCancelled as exc:
                await session.rollback()
                await queue.cancel(session, job.id, self.worker_id, exc.code)
                logger.info("job cancelled", extra=log)
            except JobFailed as exc:
                await session.rollback()
                await self._fail(handler, session, job, exc.code, retryable=False)
                logger.warning("job failed", extra={**log, "error_code": exc.code})
            except RetryableJobError as exc:
                await session.rollback()
                status = await self._fail(handler, session, job, exc.code, retryable=True)
                logger.warning(
                    "job will retry" if status == JobStatus.QUEUED else "job failed",
                    extra={**log, "error_code": exc.code},
                )
            except Exception:
                logger.exception("job crashed", extra=log)
                await session.rollback()
                await self._fail(handler, session, job, "internal_error", retryable=True)
            else:
                if await queue.complete(session, job.id, self.worker_id):
                    logger.info("job succeeded", extra=log)
                else:
                    logger.warning("job finished after its lease was lost", extra=log)
            finally:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat
                self._current_kind = None
                self.jobs_processed += 1
            return True

    async def _fail(
        self, handler: Handler, session: AsyncSession, job: Job, code: str, *, retryable: bool
    ) -> JobStatus:
        status = await queue.fail(session, job, self.worker_id, code, retryable=retryable)
        hook = getattr(handler, "on_final_failure", None)
        if status == JobStatus.FAILED and hook is not None:
            await hook(job, session, code)
        return status

    async def _heartbeat(
        self, job_id: uuid.UUID, work: asyncio.Future[None], lost: asyncio.Event
    ) -> None:
        """Renew the lease while the job runs; stop the job here if the lease is lost.

        A transient database error does not end renewals. If renewal reports that
        this worker no longer holds the lease (it expired and another worker claimed
        the job), the local run is cancelled so that only the new owner executes."""
        interval = max(1.0, self._config.lease_seconds / 3)
        while not work.done():
            await asyncio.sleep(interval)
            try:
                async with self._sessionmaker() as session:
                    held = await queue.renew_lease(
                        session, job_id, self.worker_id, self._config.lease_seconds
                    )
            except (SQLAlchemyError, OSError) as exc:
                logger.warning(
                    "lease renewal failed; retrying",
                    extra={"job_id": str(job_id), "error_type": type(exc).__name__},
                )
                continue
            if not held and not work.done():
                lost.set()
                logger.warning("lease lost; stopping this run", extra={"job_id": str(job_id)})
                work.cancel()
                return
