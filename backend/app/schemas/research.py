"""Research API schemas (docs/api-design.md §2, §4, §6)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.models.research import ResearchMode

TaskStatusLiteral = Literal["queued", "running", "cancelling", "cancelled", "completed", "failed"]


class ResearchSources(BaseModel):
    web: bool = True
    academic: bool = True
    documents: bool = True


class CreateResearchRequest(BaseModel):
    objective: str = Field(min_length=10, max_length=4000)
    mode: ResearchMode = ResearchMode.STANDARD
    sources: ResearchSources = Field(default_factory=ResearchSources)
    document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)

    @field_validator("objective")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 10:
            raise ValueError("too_short")
        return value

    @field_validator("sources")
    @classmethod
    def _one_source(cls, value: ResearchSources) -> ResearchSources:
        if not (value.web or value.academic or value.documents):
            raise ValueError("at_least_one_source")
        return value


class TaskCounts(BaseModel):
    sources: int = 0
    evidence: int = 0
    claims: int = 0
    verified_claims: int = 0
    conflicts: int = 0


class TaskSummary(BaseModel):
    id: uuid.UUID
    title: str | None
    objective: str
    mode: ResearchMode
    status: TaskStatusLiteral
    phase: str | None = None  # planning … finalizing while running (app/models TaskPhase)
    generation_mode: Literal["live", "deterministic"]
    stop_reason: str | None
    counts: TaskCounts
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class TaskLinks(BaseModel):
    self: str
    stream: str
    report: str


class CreateResearchResponse(BaseModel):
    task: TaskSummary
    links: TaskLinks


class TaskPage(BaseModel):
    items: list[TaskSummary]
    next_cursor: str | None


class PlanSubQuestion(BaseModel):
    id: str
    text: str


class PlanView(BaseModel):
    version: int
    title: str
    sub_questions: list[PlanSubQuestion]
    completion_criteria: list[dict[str, str]]
    required_source_categories: list[str] = Field(default_factory=list)


class StepView(BaseModel):
    id: uuid.UUID
    step_key: str
    plan_version: int
    ordinal: int
    kind: Literal["planned", "followup"]
    question: str
    tool: str | None
    status: str
    result_summary: str | None
    sub_question_ids: list[str]
    started_at: datetime | None
    completed_at: datetime | None


class GapView(BaseModel):
    id: str
    gap_type: str
    sub_question_id: str
    description: str
    priority: float
    status: str
    followup_step_id: str | None = None


class SafeError(BaseModel):
    code: str
    message: str


class Termination(BaseModel):
    """Why a run stopped, as a stable code (e.g. TOOL_LIMIT) plus the raw stop reason."""

    code: str
    stop_reason: str
    limit: str | None = None  # the budget key for *_LIMIT codes
    terminal: bool  # False while the task is still running


class TaskDetail(TaskSummary):
    termination: Termination | None = None
    budgets: dict[str, Any]
    budget_usage: dict[str, Any]
    options: dict[str, Any]
    plan: PlanView | None
    steps: list[StepView]
    gaps: list[GapView]
    analysis: dict[str, Any] | None
    last_event_seq: int
    error: SafeError | None


class SourceView(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    url: str | None
    publisher: str | None
    published_at: date | None
    availability: str
    quality: dict[str, Any] | None = None


class EvidenceItem(BaseModel):
    id: uuid.UUID
    label: str
    evidence_type: str
    content: str
    locator: dict[str, Any]
    retrieved_at: datetime
    step_id: uuid.UUID | None
    flags: dict[str, Any]
    source: SourceView


class EvidencePage(BaseModel):
    items: list[EvidenceItem]
    next_cursor: str | None


class ClaimSummary(BaseModel):
    id: uuid.UUID
    text: str
    claim_type: Literal["direct", "derived"]
    importance: Literal["central", "supporting", "peripheral"]
    verification_status: str
    confidence: dict[str, float] | None
    sub_question_ids: list[str]
    evidence_count: int


class ClaimPage(BaseModel):
    items: list[ClaimSummary]
    next_cursor: str | None


class ClaimEvidence(BaseModel):
    relation: str
    strength: float | None
    rationale: str | None
    quote: str | None
    evidence: EvidenceItem


class VerificationView(BaseModel):
    status: str
    method: str
    generation_mode: str
    rationale: str | None
    created_at: datetime


class ConflictRef(BaseModel):
    id: uuid.UUID
    conflict_type: str
    resolution: str
    summary: str


class ClaimDetail(ClaimSummary):
    scope: dict[str, Any]
    quantity: dict[str, Any] | None
    evidence: list[ClaimEvidence]
    verifications: list[VerificationView]
    conflicts: list[ConflictRef]
    citation_labels: list[int]
    provenance_path: list[uuid.UUID]
    report_section_keys: list[str] = Field(default_factory=list)


class ConflictView(BaseModel):
    id: uuid.UUID
    conflict_type: str
    resolution: str
    severity: str
    summary: str
    analysis: dict[str, Any]
    claim_ids: list[uuid.UUID]


class ConflictList(BaseModel):
    items: list[ConflictView]


class ClaimRef(BaseModel):
    """A claim a report section states, with the citations on the same line."""

    label: str
    claim_id: uuid.UUID
    status: str
    line: int
    citations: list[int] = Field(default_factory=list)


class ReportSection(BaseModel):
    key: str
    heading: str
    markdown: str
    citation_labels: list[int]
    claim_refs: list[ClaimRef] = Field(default_factory=list)


class ReportCitation(BaseModel):
    label: int
    evidence_id: uuid.UUID
    claim_id: uuid.UUID | None = None
    section_key: str | None
    section_keys: list[str]
    validation_status: Literal["valid", "broken"]
    source: SourceView


class GuardrailCheck(BaseModel):
    name: str
    status: Literal["passed", "failed", "skipped"]
    detail: str
    stage: str | None = None  # None for reports validated before guardrails v2
    severity: Literal["critical", "warning"] | None = None
    executed: bool = True
    count: int | None = None


class GuardrailFinding(BaseModel):
    check: str
    stage: str
    detail: str
    items: list[Any] = Field(default_factory=list)


class Guardrails(BaseModel):
    """Outcome of the validation pipeline (app/research/validation.py)."""

    passed: bool
    status: Literal["VALID", "WARNING", "BLOCKED"] | None = None
    checks: list[GuardrailCheck]
    violations: list[GuardrailFinding] = Field(default_factory=list)
    warnings: list[GuardrailFinding] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    repaired: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    validator_version: str | None = None


class ReportView(BaseModel):
    id: uuid.UUID
    version: int
    status: Literal["validated", "rejected"]
    title: str
    sections: list[ReportSection]
    citations: list[ReportCitation]
    citation_validated: bool
    guardrails: Guardrails
    reproducibility: dict[str, Any]
    generation_mode: Literal["live", "deterministic"]
    word_count: int
    created_at: datetime


class ProvenanceNodeView(BaseModel):
    id: uuid.UUID
    kind: str
    ref_id: uuid.UUID | None
    ref_key: str
    label: str
    attributes: dict[str, Any]


class ProvenanceEdgeView(BaseModel):
    id: uuid.UUID
    from_: uuid.UUID = Field(serialization_alias="from")
    to: uuid.UUID
    kind: str


class ProvenanceGraph(BaseModel):
    nodes: list[ProvenanceNodeView]
    edges: list[ProvenanceEdgeView]
    truncated: bool


class AnalyticsTotals(BaseModel):
    tasks_created: int
    tasks_completed: int
    sources_collected: int
    claims_verified: int
    conflicts_detected: int


class ActivityPoint(BaseModel):
    date: date
    tasks_created: int
    tasks_completed: int


class AnalyticsOverview(BaseModel):
    window: Literal["7d", "30d", "90d"]
    totals: AnalyticsTotals
    activity: list[ActivityPoint]
    by_mode: dict[str, int]
    by_status: dict[str, int]
    verification: dict[str, int]
    sample_size: int
    low_sample: bool


class EvaluationLatest(BaseModel):
    status: str
    generation_mode: str
    metrics: dict[str, Any]
    thresholds: dict[str, Any]
    dataset_version: str
    code_version: str
    completed_at: datetime | None


class EvaluationSuite(BaseModel):
    suite: str
    latest: EvaluationLatest


class LiveEvaluation(BaseModel):
    status: Literal["passed", "failed", "skipped", "blocked"]
    reason: str


class EvaluationSummary(BaseModel):
    suites: list[EvaluationSuite]
    live: LiveEvaluation


class ModeBudget(BaseModel):
    mode: ResearchMode
    budgets: dict[str, Any]


class ModeList(BaseModel):
    items: list[ModeBudget]
