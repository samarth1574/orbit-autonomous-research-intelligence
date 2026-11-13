"""Deterministic research analytics: quantities, conflicts, verification, coverage, budgets."""

from __future__ import annotations

import pytest

from app.models.research import ResearchMode
from app.research import analysis as A
from app.research.budgets import HARD_CAPS, MODE_BUDGETS, Budget


def test_quantities_ignore_bare_years_and_normalize_units() -> None:
    assert A.quantities("In 2025 routine roles fell by 18 percent across 140 plants.") == [
        (18.0, "%"),
        (140.0, ""),
    ]
    assert A.years("Between 2022 and 2025") == ["2022", "2025"]


def _claim(
    cid: str,
    text: str,
    *,
    period: str | None = None,
    geography: str | None = None,
    sector: str | None = None,
    quantity: tuple[float, str] | None = None,
) -> A.ClaimForConflict:
    return A.ClaimForConflict(cid, text, frozenset({"q1"}), period, geography, sector, quantity)


def test_different_periods_are_temporal_not_genuine() -> None:
    findings = A.detect_conflicts(
        [
            _claim(
                "a",
                "Manufacturing automation cut assembly jobs by 18 percent",
                period="2024",
                quantity=(18.0, "%"),
            ),
            _claim(
                "b",
                "Manufacturing automation cut assembly jobs by 30 percent",
                period="2026",
                quantity=(30.0, "%"),
            ),
        ]
    )
    assert [(f.conflict_type, f.resolution) for f in findings] == [
        ("temporal", "not_a_true_conflict")
    ]


def test_different_scopes_are_not_true_conflicts() -> None:
    findings = A.detect_conflicts(
        [
            _claim(
                "a",
                "AI adoption cut hiring of engineers by 25 percent",
                geography="India",
                quantity=(25.0, "%"),
            ),
            _claim(
                "b",
                "AI adoption cut hiring of engineers by 10 percent",
                geography="Europe",
                quantity=(10.0, "%"),
            ),
        ]
    )
    assert findings[0].conflict_type == "scope"


def test_same_scope_and_period_with_incompatible_values_is_genuine() -> None:
    findings = A.detect_conflicts(
        [
            _claim(
                "a",
                "IT services hiring of graduates fell 25 percent in 2024",
                period="2024",
                quantity=(25.0, "%"),
            ),
            _claim(
                "b",
                "IT services hiring of graduates fell 8 percent in 2024",
                period="2024",
                quantity=(8.0, "%"),
            ),
        ]
    )
    assert (findings[0].conflict_type, findings[0].resolution, findings[0].severity) == (
        "genuine",
        "unresolved",
        "high",
    )


def test_values_within_tolerance_are_not_conflicts() -> None:
    assert (
        A.detect_conflicts(
            [
                _claim(
                    "a",
                    "Wait times fell by 32 percent in emergency departments",
                    quantity=(32.0, "%"),
                ),
                _claim(
                    "b",
                    "Wait times fell by 33 percent in emergency departments",
                    quantity=(33.0, "%"),
                ),
            ]
        )
        == []
    )


def _judged(relation: str, publisher: str, quality: float = 0.85) -> A.JudgedEvidence:
    return A.JudgedEvidence(relation, publisher, publisher, quality)


@pytest.mark.parametrize(
    ("judged", "claim_type", "conflict", "expected"),
    [
        ([_judged("supports", "A"), _judged("supports", "B")], "derived", False, "verified"),
        ([_judged("supports", "A", 0.9)], "direct", False, "verified"),  # one primary source
        ([_judged("supports", "A", 0.6)], "direct", False, "partially_supported"),
        (
            [_judged("supports", "A", 0.6), _judged("supports", "A", 0.6)],
            "derived",
            False,
            "partially_supported",
        ),
        ([_judged("supports", "A"), _judged("refutes", "B")], "direct", False, "contradicted"),
        (
            [_judged("supports", "A"), _judged("supports", "B")],
            "direct",
            True,
            "partially_supported",
        ),
        ([_judged("irrelevant", "A")], "direct", False, "insufficient_evidence"),
        ([], "direct", False, "insufficient_evidence"),
    ],
)
def test_verification_rules_need_independence_and_quality(
    judged: list[A.JudgedEvidence], claim_type: str, conflict: bool, expected: str
) -> None:
    assert (
        A.verification_status(judged, claim_type=claim_type, in_genuine_conflict=conflict)
        == expected
    )


def test_confidence_is_decomposed_and_bounded() -> None:
    result = A.confidence(
        [_judged("supports", "A"), _judged("supports", "B")],
        "verified",
        unresolved_conflicts=0,
        recency=1.0,
    )
    assert set(result) == {*A.CONFIDENCE_WEIGHTS, "overall"}
    assert all(0.0 <= v <= 1.0 for v in result.values())
    worse = A.confidence(
        [_judged("supports", "A")], "partially_supported", unresolved_conflicts=2, recency=0.7
    )
    assert worse["overall"] < result["overall"]


def test_coverage_and_gaps_drive_followups() -> None:
    evidence = [
        A.EvidenceFacts("E1", frozenset({"q1"}), "Pub A", "academic"),
        A.EvidenceFacts("E2", frozenset({"q1"}), "Pub B", "news"),
    ]
    claims = [A.ClaimFacts("c1", frozenset({"q1"}), "central", True, 1)]
    coverage = A.coverage_report(
        ["q1", "q2"], evidence, claims, ["academic", "news"], evidence_target=4
    )
    assert coverage["q2"]["score"] == 0.0
    assert 0 < coverage["q1"]["score"] < 1
    gaps = A.find_gaps(
        {"q1": "Wages in factories", "q2": "Hospital staffing"}, coverage, claims, 0.7
    )
    assert gaps[0].gap_type == "unanswered_subquestion"
    assert gaps[0].sub_question_id == "q2"
    # A gap whose query was already run is infeasible (priority 0).
    seen = A.find_gaps(
        {"q2": "Hospital staffing"}, coverage, claims, 0.7, seen_queries=["Hospital staffing"]
    )
    assert seen[0].priority == 0.0


def test_mode_budgets_never_exceed_hard_caps_and_grow_with_depth() -> None:
    quick, standard, deep = (MODE_BUDGETS[m] for m in ResearchMode)
    assert (
        quick.max_tool_calls
        < standard.max_tool_calls
        < deep.max_tool_calls
        <= HARD_CAPS.max_tool_calls
    )
    assert deep.conflict_followups
    assert not quick.conflict_followups
    assert Budget.from_dict(standard.as_dict()) == standard


def test_qualifier_numbers_are_not_the_claimed_quantity() -> None:
    from app.research.analysis import quantities

    text = (
        "Among firms with 20 or more employees, automation displaced 48,000 jobs in 2024;"
        " plants of 500+ staff saw the most change."
    )
    assert quantities(text) == [(48000.0, "jobs")]


def test_demonyms_scope_claims_to_their_place_most_specific_first() -> None:
    from app.agents.heuristic import _places

    assert _places("Nationally, Indian hospitals created 38,000 roles in 2024.") == ["India"]
    assert _places("Hospitals in Karnataka's capital Bengaluru, India, hired 9,500.") == [
        "Bengaluru",
        "Karnataka",
        "India",
    ]
