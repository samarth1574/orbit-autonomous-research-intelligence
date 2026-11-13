"""Structured contracts between the research graph and its roles.

Planner, claim extractor, conflict analyst, verifier and synthesizer all
produce these Pydantic models — whether from an LLM (schema-validated with one
repair) or from deterministic heuristics. Backend code then validates them
again against the run's state (allowed tools, known evidence labels, …).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SourceCategory = Literal[
    "academic", "government", "intergovernmental", "industry", "news", "reference", "user_documents"
]
Importance = Literal["central", "supporting", "peripheral"]


class ObjectiveAnalysis(BaseModel):
    intent: str = Field(max_length=300)
    key_terms: list[str] = Field(default_factory=list, max_length=20)
    entities: list[str] = Field(default_factory=list, max_length=20)
    timeframe: str | None = Field(default=None, max_length=100)
    geography: list[str] = Field(default_factory=list, max_length=10)
    sectors: list[str] = Field(default_factory=list, max_length=12)
    ambiguities: list[str] = Field(default_factory=list, max_length=5)


class SubQuestion(BaseModel):
    id: str = Field(pattern=r"^q\d{1,2}$")
    text: str = Field(min_length=5, max_length=300)


class PlanStep(BaseModel):
    step_id: str = Field(pattern=r"^s\d{1,3}$")
    sub_question_ids: list[str] = Field(min_length=1, max_length=8)
    tool: str = Field(max_length=50)
    query: str = Field(min_length=2, max_length=300)
    rationale: str = Field(default="", max_length=400)
    expected_output: str = Field(default="", max_length=300)
    priority: int = Field(default=3, ge=1, le=5)


class CompletionCriterion(BaseModel):
    sub_question_id: str
    criterion: str = Field(max_length=300)


class ResearchPlan(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    objective: str = Field(max_length=4000)
    sub_questions: list[SubQuestion] = Field(min_length=1, max_length=8)
    steps: list[PlanStep] = Field(min_length=1, max_length=20)
    expected_outputs: list[str] = Field(default_factory=list, max_length=10)
    completion_criteria: list[CompletionCriterion] = Field(default_factory=list, max_length=16)
    required_source_categories: list[SourceCategory] = Field(default_factory=list)


class EvidenceView(BaseModel):
    """What a role sees of an evidence item: a label, never a database ID."""

    label: str
    source_title: str
    source_kind: str
    publisher: str | None
    published: str | None
    text: str


class ClaimScope(BaseModel):
    period: str | None = None
    geography: str | None = None
    sector: str | None = None
    measure: str | None = None


class ClaimQuantity(BaseModel):
    value: float
    unit: str = Field(max_length=40)


class ClaimDraft(BaseModel):
    text: str = Field(min_length=10, max_length=400)
    claim_type: Literal["direct", "derived"]
    importance: Importance
    sub_question_ids: list[str] = Field(default_factory=list, max_length=8)
    evidence_labels: list[str] = Field(min_length=1, max_length=10)
    quote: str | None = Field(default=None, max_length=600)  # required for direct claims
    scope: ClaimScope = Field(default_factory=ClaimScope)
    quantity: ClaimQuantity | None = None


class ClaimSet(BaseModel):
    claims: list[ClaimDraft] = Field(default_factory=list, max_length=40)


class EvidenceJudgment(BaseModel):
    label: str
    relation: Literal["supports", "refutes", "irrelevant"]
    quote: str | None = Field(default=None, max_length=600)


class VerificationJudgment(BaseModel):
    judgments: list[EvidenceJudgment] = Field(default_factory=list, max_length=20)
    rationale: str = Field(default="", max_length=600)


class ConflictJudgment(BaseModel):
    conflict_type: Literal[
        "lexical", "semantic", "numeric", "temporal", "scope", "methodological", "genuine"
    ]
    resolution: Literal["resolved", "partially_resolved", "unresolved", "not_a_true_conflict"]
    rationale: str = Field(max_length=600)


class NarrativeSection(BaseModel):
    key: Literal["executive_summary", "key_findings", "detailed_findings", "limitations"]
    markdown: str = Field(max_length=40000)


class ReportNarrative(BaseModel):
    sections: list[NarrativeSection] = Field(min_length=1, max_length=4)
