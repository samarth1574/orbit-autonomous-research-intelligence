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

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.jobs import Job, JobKind, JobStatus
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

    def stop(self) -> None:
        self._stop.set()

    async def run_forever(self) -> None:
        logger.info("worker started", extra={"worker_id": self.worker_id})
        while not self._stop.is_set():
            ran = await self.run_once()
            if not ran:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), self._config.poll_interval_seconds)
        logger.info("worker stopped", extra={"worker_id": self.worker_id})

    async def run_once(self) -> bool:
        """Claim and run at most one job. Returns True if a job was run."""
        async with self._sessionmaker() as session:
            job = await queue.claim_next(session, self.worker_id, self._config.lease_seconds)
            if job is None:
                return False
            log = {"job_id": str(job.id), "kind": job.kind, "attempt": job.attempts}
            handler = self._handlers.get(JobKind(job.kind))
            if handler is None:
                await queue.fail(session, job, self.worker_id, "no_handler", retryable=False)
                return True
            heartbeat = asyncio.create_task(self._heartbeat(job.id))
            try:
                await handler(job, session)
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
                await queue.complete(session, job.id, self.worker_id)
                logger.info("job succeeded", extra=log)
            finally:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat
            return True

    async def _fail(
        self, handler: Handler, session: AsyncSession, job: Job, code: str, *, retryable: bool
    ) -> JobStatus:
        status = await queue.fail(session, job, self.worker_id, code, retryable=retryable)
        hook = getattr(handler, "on_final_failure", None)
        if status == JobStatus.FAILED and hook is not None:
            await hook(job, session, code)
        return status

    async def _heartbeat(self, job_id: uuid.UUID) -> None:
        interval = max(1.0, self._config.lease_seconds / 3)
        while True:
            await asyncio.sleep(interval)
            async with self._sessionmaker() as session:
                await queue.renew_lease(session, job_id, self.worker_id, self._config.lease_seconds)
