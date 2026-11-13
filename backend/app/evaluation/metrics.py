"""Ranking and evaluation metrics.

Binary-relevance ranking metrics (used by retrieval-v1, unchanged)
------------------------------------------------------------------
`relevance` is the ranked list of booleans for one query (True = relevant);
`total_relevant` is how many relevant items exist in the corpus for it.

- Hit@K            = 1 if any of the top K is relevant, else 0
- Recall@K         = |relevant ∩ top K| / total_relevant
- Precision@K      = |relevant ∩ top K| / K
- RR (→ MRR)       = 1 / rank of the first relevant item (0 if none)
- nDCG@K (binary)  = Σ_{i≤K} rel_i / log2(i + 1)  /  Σ_{i≤min(R,K)} 1 / log2(i + 1)

Graded-relevance metrics (retrieval-v2)
---------------------------------------
`grades` is the ranked list of relevance grades (0 = not relevant … 3 = answers
the query) of the retrieved items; `ideal_grades` lists the grades of every
labelled item in the corpus for the query (one entry per relevant chunk).

- nDCG@K (graded)        = DCG@K(grades) / DCG@K(sorted ideal grades), with
                           DCG@K = Σ_{i≤K} (2^g_i − 1) / log2(i + 1)
- Context relevance@K    = Σ_{i≤n} g_i / (G_max · n), n = min(K, |retrieved|);
                           the graded relevance of the context a model would see
                           (0 when nothing is retrieved)
- Evidence coverage@K    = |required evidence items found in top K| / |required items|

Aggregation and reporting
-------------------------
Every reported metric is a `MetricResult`: a numerator, a denominator, the
score (numerator / denominator), its direction, an optional `Threshold`, its
PASS/FAIL status and the dataset version it was measured on. A metric with a
threshold but no data (denominator 0) is `NO_DATA` and fails its gate: a gate
can never pass on an empty measurement.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import fmean
from typing import Any, Literal

MAX_GRADE = 3

# --- binary relevance (retrieval-v1; behaviour unchanged) ---------------------------


def hit_at_k(relevance: Sequence[bool], k: int) -> float:
    return 1.0 if any(relevance[:k]) else 0.0


def recall_at_k(relevance: Sequence[bool], total_relevant: int, k: int) -> float:
    return sum(relevance[:k]) / total_relevant if total_relevant else 0.0


def precision_at_k(relevance: Sequence[bool], k: int) -> float:
    return sum(relevance[:k]) / k if k else 0.0


def reciprocal_rank(relevance: Sequence[bool]) -> float:
    for position, relevant in enumerate(relevance, start=1):
        if relevant:
            return 1.0 / position
    return 0.0


def ndcg_at_k(relevance: Sequence[bool], total_relevant: int, k: int) -> float:
    dcg = sum(1.0 / math.log2(i + 2) for i, rel in enumerate(relevance[:k]) if rel)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(total_relevant, k)))
    return dcg / ideal if ideal else 0.0


def query_metrics(relevance: Sequence[bool], total_relevant: int, k: int) -> dict[str, float]:
    return {
        f"hit@{k}": hit_at_k(relevance, k),
        f"recall@{k}": recall_at_k(relevance, total_relevant, k),
        f"precision@{k}": precision_at_k(relevance, k),
        "mrr": reciprocal_rank(relevance),
        f"ndcg@{k}": ndcg_at_k(relevance, total_relevant, k),
    }


def mean_metrics(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    if not rows:
        return {}
    return {name: round(fmean(row[name] for row in rows), 4) for name in rows[0]}


def sum_metrics(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    """Unrounded per-metric sums (the numerators behind `mean_metrics`)."""
    if not rows:
        return {}
    return {name: math.fsum(row[name] for row in rows) for name in rows[0]}


# --- graded relevance (retrieval-v2) -------------------------------------------------


def gain(grade: float) -> float:
    return float(2**grade - 1)


def dcg_at_k(grades: Sequence[float], k: int) -> float:
    return math.fsum(gain(g) / math.log2(i + 2) for i, g in enumerate(grades[:k]) if g > 0)


def graded_ndcg_at_k(grades: Sequence[float], ideal_grades: Sequence[float], k: int) -> float:
    ideal = dcg_at_k(sorted(ideal_grades, reverse=True), k)
    return dcg_at_k(grades, k) / ideal if ideal else 0.0


def context_relevance_at_k(grades: Sequence[float], k: int, max_grade: int = MAX_GRADE) -> float:
    top = grades[:k]
    return math.fsum(top) / (max_grade * len(top)) if top else 0.0


def evidence_coverage(found: Iterable[str], required: Iterable[str]) -> tuple[int, int]:
    """(# required evidence items found, # required items)."""
    needed = set(required)
    return len(needed & set(found)), len(needed)


# --- reported metrics -------------------------------------------------------------

Direction = Literal["higher", "lower"]
Gate = Literal["mandatory", "advisory"]


@dataclass(frozen=True)
class Threshold:
    """`min` for higher-is-better metrics, `max` for lower-is-better ones.

    `advisory` thresholds are reported (PASS/FAIL) but never fail a run; they
    mark a documented known gap and must say why in `note`.
    """

    op: Literal["min", "max"]
    value: float
    gate: Gate = "mandatory"
    note: str | None = None

    def passes(self, score: float) -> bool:
        return score >= self.value if self.op == "min" else score <= self.value

    def describe(self) -> str:
        sign = "≥" if self.op == "min" else "≤"
        return f"{sign} {self.value:g}" + (" (advisory)" if self.gate == "advisory" else "")

    @classmethod
    def parse(cls, raw: Any) -> Threshold:
        """A bare number means `min`; otherwise {"min"|"max": x, "gate"?, "note"?}."""
        if isinstance(raw, int | float) and not isinstance(raw, bool):
            return cls("min", float(raw))
        if not isinstance(raw, Mapping):
            raise ValueError(f"invalid threshold {raw!r}")
        ops = [op for op in ("min", "max") if op in raw]
        if len(ops) != 1:
            raise ValueError(f"threshold needs exactly one of min/max: {raw!r}")
        gate = raw.get("gate", "mandatory")
        if gate not in ("mandatory", "advisory"):
            raise ValueError(f"invalid gate {gate!r}")
        if gate == "advisory" and not raw.get("note"):
            raise ValueError("an advisory threshold must document why in 'note'")
        op: Literal["min", "max"] = "min" if ops[0] == "min" else "max"
        return cls(op, float(raw[op]), gate, raw.get("note"))

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {self.op: self.value, "gate": self.gate}
        if self.note:
            data["note"] = self.note
        return data


MetricStatus = Literal["PASS", "FAIL", "INFO", "NO_DATA"]


@dataclass(frozen=True)
class MetricResult:
    name: str
    numerator: float
    denominator: int
    dataset_version: str
    config: str = ""  # e.g. the retrieval strategy; "" for suite-level metrics
    direction: Direction = "higher"
    threshold: Threshold | None = None
    description: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.config}/{self.name}" if self.config else self.name

    @property
    def score(self) -> float | None:
        return self.numerator / self.denominator if self.denominator else None

    @property
    def status(self) -> MetricStatus:
        score = self.score
        if self.threshold is None:
            return "INFO" if score is not None else "NO_DATA"
        if score is None:
            return "NO_DATA"
        return "PASS" if self.threshold.passes(round(score, 6)) else "FAIL"

    @property
    def gating_failure(self) -> bool:
        """True when this metric fails a mandatory threshold (incl. NO_DATA)."""
        return (
            self.threshold is not None
            and self.threshold.gate == "mandatory"
            and self.status in ("FAIL", "NO_DATA")
        )

    def with_threshold(self, threshold: Threshold | None) -> MetricResult:
        return MetricResult(
            self.name,
            self.numerator,
            self.denominator,
            self.dataset_version,
            self.config,
            self.direction,
            threshold,
            self.description,
            dict(self.extra),
        )

    def as_dict(self) -> dict[str, Any]:
        score = self.score
        return {
            "name": self.name,
            "config": self.config,
            "numerator": round(self.numerator, 6),
            "denominator": self.denominator,
            "score": None if score is None else round(score, 4),
            "direction": self.direction,
            "threshold": self.threshold.as_dict() if self.threshold else None,
            "status": self.status,
            "dataset_version": self.dataset_version,
            **({"description": self.description} if self.description else {}),
            **({"extra": self.extra} if self.extra else {}),
        }


def ratio(
    name: str,
    numerator: float,
    denominator: int,
    dataset_version: str,
    *,
    config: str = "",
    direction: Direction = "higher",
    description: str = "",
    **extra: Any,
) -> MetricResult:
    return MetricResult(
        name,
        float(numerator),
        int(denominator),
        dataset_version,
        config,
        direction,
        None,
        description,
        dict(extra),
    )


def macro_mean(
    name: str,
    values: Sequence[float],
    dataset_version: str,
    *,
    config: str = "",
    direction: Direction = "higher",
    description: str = "",
) -> MetricResult:
    """Mean of per-case values: numerator = Σ values, denominator = # cases."""
    return ratio(
        name,
        math.fsum(values),
        len(values),
        dataset_version,
        config=config,
        direction=direction,
        description=description,
    )
