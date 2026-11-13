"""Evaluation metrics, checked against hand-computed values."""

from __future__ import annotations

import math

import pytest

from app.evaluation import metrics as M


def test_hit_at_k() -> None:
    assert M.hit_at_k([False, True, False], 2) == 1.0
    assert M.hit_at_k([False, False, True], 2) == 0.0
    assert M.hit_at_k([], 5) == 0.0


def test_recall_at_k() -> None:
    # 2 of the 3 relevant items are in the top 3.
    assert M.recall_at_k([True, False, True, False], 3, 3) == pytest.approx(2 / 3)
    # Relevant items beyond K do not count.
    assert M.recall_at_k([False, False, False, True], 1, 3) == 0.0
    assert M.recall_at_k([True], 0, 5) == 0.0  # no relevant items: defined as 0


def test_precision_at_k() -> None:
    assert M.precision_at_k([True, False, True, False, False], 5) == pytest.approx(0.4)
    # Fewer results than K still divide by K (empty slots are not relevant).
    assert M.precision_at_k([True], 5) == pytest.approx(0.2)
    assert M.precision_at_k([True], 0) == 0.0


def test_reciprocal_rank() -> None:
    assert M.reciprocal_rank([False, False, True]) == pytest.approx(1 / 3)
    assert M.reciprocal_rank([True, True]) == 1.0
    assert M.reciprocal_rank([False, False]) == 0.0


def test_binary_ndcg_is_unchanged() -> None:
    # One relevant item at rank 2: DCG = 1/log2(3); ideal = 1/log2(2) = 1.
    assert M.ndcg_at_k([False, True], 1, 5) == pytest.approx(1 / math.log2(3))
    assert M.ndcg_at_k([True, True], 2, 5) == pytest.approx(1.0)
    assert M.ndcg_at_k([False], 0, 5) == 0.0


def test_query_metrics_keys_are_unchanged() -> None:
    row = M.query_metrics([False, True, False, False, False], 1, 5)
    assert row == {
        "hit@5": 1.0,
        "recall@5": 1.0,
        "precision@5": pytest.approx(0.2),
        "mrr": 0.5,
        "ndcg@5": pytest.approx(1 / math.log2(3)),
    }
    assert M.mean_metrics([row, row])["mrr"] == 0.5
    assert M.sum_metrics([row, row])["mrr"] == 1.0


def test_graded_dcg_and_ndcg() -> None:
    # grades [0, 3, 1]: DCG = 7/log2(3) + 1/log2(4) = 4.41651 + 0.5 = 4.91651
    assert M.dcg_at_k([0, 3, 1], 3) == pytest.approx(4.91651, abs=1e-5)
    # ideal grades [3, 1]: IDCG = 7/log2(2) + 1/log2(3) = 7 + 0.63093 = 7.63093
    assert M.dcg_at_k([3, 1], 3) == pytest.approx(7.63093, abs=1e-5)
    assert M.graded_ndcg_at_k([0, 3, 1], [1, 3], 3) == pytest.approx(4.91651 / 7.63093, abs=1e-5)
    # Perfect ordering is 1.0; nothing relevant anywhere is 0.0.
    assert M.graded_ndcg_at_k([3, 2, 1], [1, 2, 3], 3) == pytest.approx(1.0)
    assert M.graded_ndcg_at_k([0, 0], [], 3) == 0.0
    # K truncates both the ranking and the ideal: only rank 1 counts at K = 1.
    assert M.graded_ndcg_at_k([1, 3], [3, 1], 1) == pytest.approx(1 / 7)


def test_context_relevance() -> None:
    # (3 + 0 + 1 + 2 + 0) / (3 * 5) = 6 / 15
    assert M.context_relevance_at_k([3, 0, 1, 2, 0], 5) == pytest.approx(0.4)
    # Only the top 3: (3 + 0 + 1) / 9
    assert M.context_relevance_at_k([3, 0, 1, 2, 0], 3) == pytest.approx(4 / 9)
    # Divides by what was retrieved, not by K: one grade-3 result is fully relevant.
    assert M.context_relevance_at_k([3], 5) == pytest.approx(1.0)
    assert M.context_relevance_at_k([], 5) == 0.0


def test_evidence_coverage() -> None:
    assert M.evidence_coverage({"a", "c"}, {"a", "b"}) == (1, 2)
    assert M.evidence_coverage(set(), {"a"}) == (0, 1)
    assert M.evidence_coverage({"a"}, set()) == (0, 0)


def test_ratio_and_macro_mean_carry_numerator_and_denominator() -> None:
    metric = M.ratio("hit_rate@5", 3, 4, "retrieval-v2", config="hybrid")
    assert (metric.numerator, metric.denominator, metric.score) == (3.0, 4, 0.75)
    assert metric.key == "hybrid/hit_rate@5"
    assert metric.status == "INFO"
    mean = M.macro_mean("mrr", [1.0, 0.5, 0.0], "v")
    assert (mean.numerator, mean.denominator, mean.score) == (1.5, 3, 0.5)
    data = metric.with_threshold(M.Threshold("min", 0.7)).as_dict()
    assert data["status"] == "PASS"
    assert data["dataset_version"] == "retrieval-v2"
    assert data["threshold"] == {"min": 0.7, "gate": "mandatory"}


def test_thresholds_gate_min_max_and_no_data() -> None:
    metric = M.ratio("recall@5", 3, 4, "v")
    assert metric.with_threshold(M.Threshold("min", 0.8)).status == "FAIL"
    assert metric.with_threshold(M.Threshold("min", 0.75)).status == "PASS"  # inclusive
    leaks = M.ratio("foreign_chunks_returned", 0, 120, "v", direction="lower")
    assert leaks.with_threshold(M.Threshold("max", 0)).status == "PASS"
    assert M.ratio("leaks", 1, 120, "v").with_threshold(M.Threshold("max", 0)).status == "FAIL"
    empty = M.ratio("recall@5", 0, 0, "v").with_threshold(M.Threshold("min", 0.5))
    assert empty.score is None
    assert empty.status == "NO_DATA"
    assert empty.gating_failure  # a gate never passes on an empty measurement


def test_advisory_thresholds_report_but_do_not_gate() -> None:
    advisory = M.Threshold("min", 1.0, gate="advisory", note="known gap")
    metric = M.ratio("injection_flag_rate", 2, 11, "v").with_threshold(advisory)
    assert metric.status == "FAIL"
    assert not metric.gating_failure
    assert metric.with_threshold(M.Threshold("min", 1.0)).gating_failure


def test_threshold_parsing() -> None:
    assert M.Threshold.parse(0.9) == M.Threshold("min", 0.9)
    assert M.Threshold.parse({"max": 0}) == M.Threshold("max", 0.0)
    parsed = M.Threshold.parse({"min": 1, "gate": "advisory", "note": "why"})
    assert (parsed.gate, parsed.note) == ("advisory", "why")
    with pytest.raises(ValueError, match="note"):
        M.Threshold.parse({"min": 1, "gate": "advisory"})
    with pytest.raises(ValueError, match="exactly one"):
        M.Threshold.parse({"min": 1, "max": 2})
    with pytest.raises(ValueError, match="invalid threshold"):
        M.Threshold.parse("0.9")
