"""Research execution, evidence, claims, verification, reports and provenance
(docs/database-design.md sections 5-7).

Every child row reaches its parent through a composite `(workspace_id, id)`
foreign key, so nothing can reference another workspace's rows. Rows below a
task are deleted with the task (CASCADE).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.db.base import Base, TimestampMixin, check_in, new_id


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskPhase(StrEnum):
    """Where a running task is in the graph (status stays `running` throughout)."""

    PLANNING = "planning"
    RESEARCHING = "researching"
    ANALYSING = "analysing"
    VERIFYING = "verifying"
    SYNTHESIZING = "synthesizing"
    VALIDATING = "validating"
    FINALIZING = "finalizing"


# Allowed status transitions; anything else raises (see ResearchTask._check_status).
# A report blocked by validation ends as `failed` with stop reason `guardrail_failed`.
TASK_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"queued", "running", "cancelling", "cancelled", "failed"}),
    "running": frozenset({"running", "cancelling", "completed", "failed", "cancelled"}),
    "cancelling": frozenset({"cancelling", "cancelled", "completed", "failed"}),
    "completed": frozenset({"completed"}),
    "failed": frozenset({"failed"}),
    "cancelled": frozenset({"cancelled"}),
}


class InvalidTransition(ValueError):
    """A task status change that the lifecycle does not allow."""


TERMINAL_STATUSES = frozenset({TaskStatus.CANCELLED, TaskStatus.COMPLETED, TaskStatus.FAILED})


class ResearchMode(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class GenerationMode(StrEnum):
    LIVE = "live"
    DETERMINISTIC = "deterministic"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    PARTIALLY_SUPPORTED = "partially_supported"
    CONTRADICTED = "contradicted"
    UNVERIFIED = "unverified"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    UNABLE_TO_VERIFY = "unable_to_verify"


def _task_fk(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["workspace_id", "task_id"],
        ["research_tasks.workspace_id", "research_tasks.id"],
        name=f"fk_{table}_task",
        ondelete="CASCADE",
    )


def _ws() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))


class ResearchTask(TimestampMixin, Base):
    __tablename__ = "research_tasks"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint(check_in("status", tuple(s.value for s in TaskStatus)), name="status"),
        CheckConstraint(check_in("mode", tuple(m.value for m in ResearchMode)), name="mode"),
        CheckConstraint(
            check_in("generation_mode", tuple(g.value for g in GenerationMode)),
            name="generation_mode",
        ),
        CheckConstraint("char_length(objective) BETWEEN 10 AND 4000", name="objective_length"),
        CheckConstraint(
            "phase IS NULL OR " + check_in("phase", tuple(p.value for p in TaskPhase)),
            name="phase",
        ),
        Index(
            "uq_research_tasks_idempotency",
            "workspace_id",
            "idempotency_key",
            unique=True,
            postgresql_where=sql_text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "ix_research_tasks_history",
            "workspace_id",
            sql_text("created_at DESC"),
            sql_text("id DESC"),
        ),
        Index("ix_research_tasks_workspace_status", "workspace_id", "status"),
        Index("ix_research_tasks_objective_tsv", "objective_tsv", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    objective: Mapped[str]
    title: Mapped[str | None]
    mode: Mapped[str]
    status: Mapped[str]
    phase: Mapped[str | None]
    generation_mode: Mapped[str]
    budgets: Mapped[dict[str, Any]] = mapped_column(JSONB)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    options: Mapped[dict[str, Any]] = mapped_column(JSONB)
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    stop_reason: Mapped[str | None]
    error_code: Mapped[str | None]
    idempotency_key: Mapped[str | None]
    event_seq: Mapped[int] = mapped_column(Integer, server_default="0")
    cancel_requested_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    objective_tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', objective)", persisted=True)
    )

    @validates("status")
    def _check_status(self, _: str, value: str) -> str:
        previous = self.status
        if previous is not None and value not in TASK_TRANSITIONS.get(previous, frozenset()):
            raise InvalidTransition(f"task status {previous!r} cannot become {value!r}")
        return value


class ResearchStep(Base):
    __tablename__ = "research_steps"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("task_id", "step_key"),
        _task_fk("research_steps"),
        CheckConstraint(check_in("kind", ("planned", "followup")), name="kind"),
        CheckConstraint(
            check_in("status", ("pending", "running", "completed", "skipped", "failed")),
            name="status",
        ),
        Index("ix_research_steps_task", "task_id", "ordinal"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    step_key: Mapped[str]
    plan_version: Mapped[int] = mapped_column(Integer)
    ordinal: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str]
    question: Mapped[str]
    sub_question_ids: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    tool: Mapped[str | None]
    gap_ref: Mapped[str | None]
    status: Mapped[str]
    result_summary: Mapped[str | None]
    calls: Mapped[list[Any]] = mapped_column(JSONB, server_default=sql_text("'[]'::jsonb"))
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]


class ResearchEvent(Base):
    __tablename__ = "research_events"
    __table_args__ = (UniqueConstraint("task_id", "seq"), _task_fk("research_events"))

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("task_id", "content_hash"),
        _task_fk("evidence"),
        ForeignKeyConstraint(
            ["workspace_id", "source_id"],
            ["sources.workspace_id", "sources.id"],
            name="fk_evidence_source",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "step_id"],
            ["research_steps.workspace_id", "research_steps.id"],
            name="fk_evidence_step",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_chunk_id"],
            ["document_chunks.workspace_id", "document_chunks.id"],
            name="fk_evidence_document_chunk",
        ),
        CheckConstraint(
            check_in(
                "evidence_type",
                ("quotation", "abstract", "statistic", "metadata", "document_chunk"),
            ),
            name="evidence_type",
        ),
        Index("ix_evidence_task", "task_id"),
        Index("ix_evidence_workspace_source", "workspace_id", "source_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    source_id: Mapped[uuid.UUID]
    step_id: Mapped[uuid.UUID | None]
    document_chunk_id: Mapped[uuid.UUID | None]
    label: Mapped[str]  # E1, E2, … stable within the task
    evidence_type: Mapped[str]
    content: Mapped[str]
    content_hash: Mapped[str]
    locator: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    retrieval: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    flags: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    retrieved_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Claim(TimestampMixin, Base):
    __tablename__ = "claims"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("task_id", "text_hash"),
        _task_fk("claims"),
        CheckConstraint(check_in("claim_type", ("direct", "derived")), name="claim_type"),
        CheckConstraint(
            check_in("importance", ("central", "supporting", "peripheral")), name="importance"
        ),
        CheckConstraint(
            check_in("verification_status", tuple(v.value for v in VerificationStatus)),
            name="verification_status",
        ),
        Index("ix_claims_task", "task_id", "importance"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    text: Mapped[str]
    text_hash: Mapped[str]
    claim_type: Mapped[str]
    importance: Mapped[str]
    sub_question_ids: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    scope: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    quantity: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    verification_status: Mapped[str] = mapped_column(
        server_default=VerificationStatus.UNVERIFIED.value
    )
    confidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class ClaimEvidenceLink(Base):
    __tablename__ = "claim_evidence_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "claim_id"],
            ["claims.workspace_id", "claims.id"],
            name="fk_claim_evidence_links_claim",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "evidence_id"],
            ["evidence.workspace_id", "evidence.id"],
            name="fk_claim_evidence_links_evidence",
            ondelete="CASCADE",
        ),
        CheckConstraint(check_in("relation", ("supports", "refutes", "context")), name="relation"),
        CheckConstraint(check_in("origin", ("extraction", "verification")), name="origin"),
        Index("ix_claim_evidence_links_evidence", "evidence_id"),
    )

    workspace_id: Mapped[uuid.UUID] = _ws()
    claim_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    evidence_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    relation: Mapped[str]
    strength: Mapped[float | None] = mapped_column(Numeric(4, 3))
    quote: Mapped[str | None]
    rationale: Mapped[str | None]
    origin: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Conflict(TimestampMixin, Base):
    __tablename__ = "conflicts"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        _task_fk("conflicts"),
        CheckConstraint(
            check_in(
                "conflict_type",
                (
                    "lexical",
                    "semantic",
                    "numeric",
                    "temporal",
                    "scope",
                    "methodological",
                    "genuine",
                ),
            ),
            name="conflict_type",
        ),
        CheckConstraint(
            check_in(
                "resolution",
                ("resolved", "partially_resolved", "unresolved", "not_a_true_conflict"),
            ),
            name="resolution",
        ),
        CheckConstraint(check_in("severity", ("low", "medium", "high")), name="severity"),
        Index("ix_conflicts_task", "task_id", "conflict_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    conflict_type: Mapped[str]
    resolution: Mapped[str]
    severity: Mapped[str]
    summary: Mapped[str]
    analysis: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))


class ConflictMember(Base):
    __tablename__ = "conflict_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conflict_id"],
            ["conflicts.workspace_id", "conflicts.id"],
            name="fk_conflict_members_conflict",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "claim_id"],
            ["claims.workspace_id", "claims.id"],
            name="fk_conflict_members_claim",
            ondelete="CASCADE",
        ),
    )

    workspace_id: Mapped[uuid.UUID] = _ws()
    conflict_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    position: Mapped[str | None]


class Verification(Base):
    __tablename__ = "verifications"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        _task_fk("verifications"),
        ForeignKeyConstraint(
            ["workspace_id", "claim_id"],
            ["claims.workspace_id", "claims.id"],
            name="fk_verifications_claim",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            check_in("status", tuple(v.value for v in VerificationStatus)), name="status"
        ),
        CheckConstraint(check_in("method", ("model", "rule", "deterministic")), name="method"),
        Index("ix_verifications_claim", "claim_id", sql_text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    claim_id: Mapped[uuid.UUID]
    status: Mapped[str]
    method: Mapped[str]
    generation_mode: Mapped[str]
    verifier: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    evidence_ids: Mapped[list[Any]] = mapped_column(JSONB, server_default=sql_text("'[]'::jsonb"))
    rationale: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ResearchReport(Base):
    __tablename__ = "research_reports"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("task_id", "version"),
        _task_fk("research_reports"),
        CheckConstraint(check_in("status", ("validated", "rejected")), name="status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str]
    title: Mapped[str]
    sections: Mapped[list[Any]] = mapped_column(JSONB)
    markdown: Mapped[str]
    word_count: Mapped[int] = mapped_column(Integer)
    citation_validated: Mapped[bool] = mapped_column(Boolean, server_default="false")
    guardrails: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reproducibility: Mapped[dict[str, Any]] = mapped_column(JSONB)
    generation_mode: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Citation(Base):
    __tablename__ = "citations"
    __table_args__ = (
        UniqueConstraint("report_id", "label"),
        UniqueConstraint("report_id", "evidence_id"),
        ForeignKeyConstraint(
            ["workspace_id", "report_id"],
            ["research_reports.workspace_id", "research_reports.id"],
            name="fk_citations_report",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "evidence_id"],
            ["evidence.workspace_id", "evidence.id"],
            name="fk_citations_evidence",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "source_id"],
            ["sources.workspace_id", "sources.id"],
            name="fk_citations_source",
        ),
        CheckConstraint(
            check_in("validation_status", ("valid", "broken")), name="validation_status"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    report_id: Mapped[uuid.UUID]
    label: Mapped[int] = mapped_column(Integer)
    evidence_id: Mapped[uuid.UUID]
    source_id: Mapped[uuid.UUID]
    section_keys: Mapped[list[Any]] = mapped_column(JSONB, server_default=sql_text("'[]'::jsonb"))
    validation_status: Mapped[str]
    validated_at: Mapped[datetime | None]


class ProvenanceNode(Base):
    __tablename__ = "provenance_nodes"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("task_id", "kind", "ref_key"),
        _task_fk("provenance_nodes"),
        CheckConstraint(
            check_in(
                "kind",
                (
                    "objective",
                    "plan_step",
                    "source",
                    "evidence",
                    "claim",
                    "verification",
                    "conflict",
                    "citation",
                    "report_section",
                ),
            ),
            name="kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    ref_id: Mapped[uuid.UUID | None]
    ref_key: Mapped[str]  # ref_id as text, or a section key; never NULL so uniqueness holds
    label: Mapped[str]
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )


class ProvenanceEdge(Base):
    __tablename__ = "provenance_edges"
    __table_args__ = (
        UniqueConstraint("from_node_id", "to_node_id", "kind"),
        _task_fk("provenance_edges"),
        ForeignKeyConstraint(
            ["workspace_id", "from_node_id"],
            ["provenance_nodes.workspace_id", "provenance_nodes.id"],
            name="fk_provenance_edges_from",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "to_node_id"],
            ["provenance_nodes.workspace_id", "provenance_nodes.id"],
            name="fk_provenance_edges_to",
            ondelete="CASCADE",
        ),
        Index("ix_provenance_edges_task_to", "task_id", "to_node_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = _ws()
    task_id: Mapped[uuid.UUID]
    from_node_id: Mapped[uuid.UUID]
    to_node_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
