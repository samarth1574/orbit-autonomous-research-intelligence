"""Mode budgets and hard caps (docs/research-engine.md §5).

Budgets are snapshotted onto the task at creation, so later configuration
changes never alter a past run. Requests cannot change them, and no mode may
exceed the hard caps (checked at import time).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

from app.models.research import ResearchMode


@dataclass(frozen=True)
class Budget:
    max_plan_steps: int
    max_plan_revisions: int
    max_tool_calls: int
    max_model_calls: int
    max_followups: int
    max_followup_queries_per_round: int
    max_sources: int
    max_evidence: int
    max_claims_verified: int
    max_runtime_seconds: int
    max_report_words: int
    completion_threshold: float
    evidence_target_per_question: int
    conflict_followups: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Budget:
        return cls(**{f.name: data[f.name] for f in fields(cls)})


HARD_CAPS = Budget(
    max_plan_steps=12,
    max_plan_revisions=3,
    max_tool_calls=80,
    max_model_calls=160,
    max_followups=5,
    max_followup_queries_per_round=8,
    max_sources=60,
    max_evidence=300,
    max_claims_verified=80,
    max_runtime_seconds=1800,
    max_report_words=8000,
    completion_threshold=1.0,
    evidence_target_per_question=20,
    conflict_followups=True,
)

MODE_BUDGETS: dict[ResearchMode, Budget] = {
    ResearchMode.QUICK: Budget(4, 0, 12, 30, 1, 3, 10, 40, 10, 180, 1500, 0.6, 3, False),
    ResearchMode.STANDARD: Budget(6, 1, 30, 70, 2, 4, 25, 120, 25, 600, 3500, 0.7, 4, False),
    ResearchMode.DEEP: Budget(10, 2, 60, 140, 4, 6, 50, 250, 60, 1500, 7000, 0.7, 6, True),
}

# Research stops at 80 % of the runtime budget; wrap-up uses the rest.
RESEARCH_PHASE_FRACTION = 0.8


def _check_caps() -> None:
    for mode, budget in MODE_BUDGETS.items():
        for f in fields(Budget):
            value, cap = getattr(budget, f.name), getattr(HARD_CAPS, f.name)
            if isinstance(value, int | float) and not isinstance(value, bool) and value > cap:
                raise RuntimeError(f"{mode} budget {f.name}={value} exceeds hard cap {cap}")


_check_caps()


def budget_for(mode: ResearchMode) -> Budget:
    return MODE_BUDGETS[mode]
