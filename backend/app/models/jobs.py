"""Durable job queue and evaluation runs (database-design §8, ADR 0002)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, check_in, new_id


class JobKind(StrEnum):
    DOCUMENT_INGESTION = "document_ingestion"
    RESEARCH_TASK = "research_task"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(check_in("kind", tuple(k.value for k in JobKind)), name="kind"),
        CheckConstraint(check_in("status", tuple(s.value for s in JobStatus)), name="status"),
        CheckConstraint(
            "(kind = 'document_ingestion' AND document_id IS NOT NULL AND task_id IS NULL)"
            " OR (kind = 'research_task' AND task_id IS NOT NULL AND document_id IS NULL)",
            name="target_matches_kind",
        ),
        Index(
            "uq_jobs_active_document",
            "document_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index(
            "uq_jobs_active_task",
            "task_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index("ix_jobs_status_run_after", "status", "run_after"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    kind: Mapped[str]
    # Targets are plain UUIDs (no FK): a job outliving its target fails safely
    # with `target_missing`, and research tables arrive in a later migration.
    task_id: Mapped[uuid.UUID | None]
    document_id: Mapped[uuid.UUID | None]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(server_default=JobStatus.QUEUED.value)
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, server_default="3")
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    locked_by: Mapped[str | None]
    locked_at: Mapped[datetime | None]
    lease_expires_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None]


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (
        CheckConstraint(check_in("scope", ("system", "workspace")), name="scope"),
        CheckConstraint(
            "(scope = 'system' AND workspace_id IS NULL)"
            " OR (scope = 'workspace' AND workspace_id IS NOT NULL)",
            name="scope_workspace",
        ),
        CheckConstraint(
            check_in("status", ("running", "passed", "failed", "skipped", "blocked")), name="status"
        ),
        Index("ix_evaluation_runs_suite_completed", "suite", text("completed_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    scope: Mapped[str]
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    suite: Mapped[str]
    dataset_version: Mapped[str]
    code_version: Mapped[str]
    generation_mode: Mapped[str]
    status: Mapped[str]
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    thresholds: Mapped[dict[str, Any]] = mapped_column(JSONB)
    provider: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    completed_at: Mapped[datetime | None]


class WorkerHeartbeat(Base):
    """One row per live worker process, refreshed every few seconds.

    System table, not workspace-scoped: the API only exposes aggregates (how many
    workers were seen recently and how long ago), never worker IDs or hostnames."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    current_job_kind: Mapped[str | None] = mapped_column(String(50))
    jobs_processed: Mapped[int] = mapped_column(Integer, server_default="0")
    app_version: Mapped[str] = mapped_column(String(50))
