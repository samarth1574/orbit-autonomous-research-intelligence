"""Ranking metrics with binary relevance.

`relevance` is the ranked list of booleans for one query (True = relevant);
`total_relevant` is how many relevant items exist in the corpus for it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import fmean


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
