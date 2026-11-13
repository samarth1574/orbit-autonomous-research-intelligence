"""The role contract shared by heuristic and LLM-backed implementations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.models.research import GenerationMode
from app.research.budgets import Budget
from app.research.schemas import (
    ClaimSet,
    EvidenceView,
    ObjectiveAnalysis,
    ReportNarrative,
    ResearchPlan,
    SubQuestion,
    VerificationJudgment,
)
from app.tools.base import ToolSpec


@dataclass(frozen=True)
class PlanningContext:
    objective: str
    analysis: ObjectiveAnalysis
    tools: Sequence[ToolSpec]
    budget: Budget
    document_titles: Sequence[str] = ()
    revision_reason: str | None = None
    previous: ResearchPlan | None = None


@dataclass(frozen=True)
class FindingView:
    """A claim as the synthesizer sees it: labels and states, never IDs.

    `label` (C1, C2, …) is how narrators reference the claim; the backend maps
    it back to the claim row and renders the verification status itself."""

    label: str
    text: str
    sub_question_id: str | None
    importance: str
    status: str
    claim_type: str
    evidence_labels: list[str]
    confidence: float


@dataclass(frozen=True)
class NarrativeContext:
    objective: str
    plan: ResearchPlan
    findings: Sequence[FindingView]
    conflicts: Sequence[dict[str, Any]] = field(default_factory=list)
    max_words: int = 3000


class ResearchRoles(Protocol):
    generation_mode: GenerationMode
    model_info: dict[str, str]

    async def understand(self, objective: str) -> ObjectiveAnalysis: ...

    async def plan(self, context: PlanningContext) -> ResearchPlan: ...

    async def extract_claims(
        self,
        objective: str,
        sub_questions: Sequence[SubQuestion],
        analysis: ObjectiveAnalysis,
        evidence: Sequence[EvidenceView],
    ) -> ClaimSet: ...

    async def judge_evidence(
        self, claim: str, evidence: Sequence[EvidenceView]
    ) -> VerificationJudgment: ...

    async def narrate(self, context: NarrativeContext) -> ReportNarrative: ...
