"""Deterministic research analytics (docs/research-engine.md §9–10).

Pure functions over plain data, so they are unit-testable and give the same
answer for the same input: text features, source quality and categories,
coverage, gaps, conflict classification, verification rules and confidence.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.providers.text import tokenize

# --- text features ----------------------------------------------------------------

_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(%|percent|per cent|minutes|hours|"
    r"dollars|rupees|crore|lakh|million|billion|thousand|firms|workers|jobs|schools|"
    r"hospitals|kilowatt-hour)?",
    re.IGNORECASE,
)
_YEAR = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
_NEGATION = re.compile(r"\b(no|not|never|none|without|neither|nor|fell short|did not)\b", re.I)
_UNIT_ALIASES = {"percent": "%", "per cent": "%"}


def terms(text: str) -> set[str]:
    return set(tokenize(text))


def overlap(a: Iterable[str], b: Iterable[str]) -> float:
    """Jaccard overlap of two term collections."""
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def containment(query_terms: set[str], text_terms: set[str]) -> float:
    return len(query_terms & text_terms) / len(query_terms) if query_terms else 0.0


def years(text: str) -> list[str]:
    return sorted(set(_YEAR.findall(text)))


# A number that only qualifies a population ("firms with 20 or more employees")
# is not the quantity a claim asserts.
_QUALIFIER_AFTER = re.compile(r"\s*(\+|or\s+(more|fewer|less|above|below|over|under)\b)", re.I)


def quantities(text: str) -> list[tuple[float, str]]:
    found: list[tuple[float, str]] = []
    for match in _NUMBER.finditer(text):
        raw, unit = match.group(1), (match.group(2) or "").lower()
        if _YEAR.fullmatch(raw) and not unit:
            continue  # a bare year is a period, not a quantity
        if not unit and _QUALIFIER_AFTER.match(text, match.end()):
            continue
        found.append((float(raw.replace(",", "")), _UNIT_ALIASES.get(unit, unit)))
    return found


def is_negated(text: str) -> bool:
    return bool(_NEGATION.search(text))


# --- sources ---------------------------------------------------------------------

_GOVERNMENT = re.compile(
    r"ministry|government|bureau|statistic|commission|niti|\.gov|council", re.I
)
_INTERGOV = re.compile(r"world bank|oecd|united nations|\bilo\b|\bimf\b|unesco|who\b", re.I)
_NEWS = re.compile(r"times|news|post|herald|express|journal of commerce|daily|tribune|wire", re.I)


def source_category(kind: str, publisher: str | None, url: str | None) -> str:
    label = f"{publisher or ''} {url or ''}"
    if kind == "document":
        return "user_documents"
    if kind == "academic_paper":
        return "academic"
    if _INTERGOV.search(label):
        return "intergovernmental"
    if _GOVERNMENT.search(label):
        return "government"
    if _NEWS.search(label):
        return "news"
    return "industry" if publisher else "reference"


_CATEGORY_QUALITY = {
    "academic": 0.85,
    "government": 0.85,
    "intergovernmental": 0.85,
    "user_documents": 0.7,
    "industry": 0.6,
    "news": 0.55,
    "reference": 0.5,
}


def source_quality(category: str, *, has_identifier: bool, has_date: bool) -> dict[str, float]:
    """Documented heuristic: category prior + small bonuses for stable identifiers
    (DOI/arXiv) and a publication date. Components are returned, not just a score."""
    prior = _CATEGORY_QUALITY.get(category, 0.5)
    score = min(1.0, prior + (0.05 if has_identifier else 0.0) + (0.03 if has_date else 0.0))
    return {
        "category_prior": prior,
        "identifier_bonus": 0.05 if has_identifier else 0.0,
        "date_bonus": 0.03 if has_date else 0.0,
        "score": round(score, 3),
    }


# --- coverage and gaps -------------------------------------------------------------

COVERAGE_WEIGHTS = {"evidence": 0.35, "diversity": 0.25, "categories": 0.20, "claim_support": 0.20}
GAP_PRIORITY_THRESHOLD = 0.35


@dataclass(frozen=True)
class EvidenceFacts:
    label: str
    sub_question_ids: frozenset[str]
    publisher: str
    category: str


@dataclass(frozen=True)
class ClaimFacts:
    id: str
    sub_question_ids: frozenset[str]
    importance: str
    supported: bool
    independent_sources: int


def coverage_report(
    sub_question_ids: Sequence[str],
    evidence: Sequence[EvidenceFacts],
    claims: Sequence[ClaimFacts],
    required_categories: Sequence[str],
    evidence_target: int,
) -> dict[str, dict[str, float]]:
    report: dict[str, dict[str, float]] = {}
    for qid in sub_question_ids:
        items = [e for e in evidence if qid in e.sub_question_ids]
        publishers = Counter(e.publisher for e in items)
        sufficiency = min(len(items) / evidence_target, 1.0) if evidence_target else 0.0
        diversity = 0.0
        if items:
            diversity = len(publishers) / min(evidence_target, len(items))
            if publishers.most_common(1)[0][1] / len(items) > 0.6:
                diversity *= 0.7
            diversity = min(diversity, 1.0)
        categories = {e.category for e in items}
        required = set(required_categories)
        category_share = (
            len(categories & required) / len(required) if required else (1.0 if items else 0.0)
        )
        key_claims = [
            c for c in claims if qid in c.sub_question_ids and c.importance != "peripheral"
        ]
        support = sum(c.supported for c in key_claims) / len(key_claims) if key_claims else 0.0
        score = (
            COVERAGE_WEIGHTS["evidence"] * sufficiency
            + COVERAGE_WEIGHTS["diversity"] * diversity
            + COVERAGE_WEIGHTS["categories"] * category_share
            + COVERAGE_WEIGHTS["claim_support"] * support
        )
        report[qid] = {
            "evidence": round(sufficiency, 3),
            "diversity": round(diversity, 3),
            "categories": round(category_share, 3),
            "claim_support": round(support, 3),
            "score": round(score, 3),
            "evidence_count": float(len(items)),
        }
    return report


@dataclass
class Gap:
    id: str
    gap_type: str
    sub_question_id: str
    description: str
    priority: float
    query: str
    status: str = "open"
    followup_step_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


_IMPORTANCE_WEIGHT = {
    "unanswered_subquestion": 1.0,
    "weak_support": 0.8,
    "diversity_gap": 0.6,
    "unresolved_conflict": 0.9,
}


def find_gaps(
    sub_questions: dict[str, str],
    coverage: dict[str, dict[str, float]],
    claims: Sequence[ClaimFacts],
    threshold: float,
    unresolved_conflict_questions: Iterable[str] = (),
    seen_queries: Iterable[str] = (),
    feasible: bool = True,
) -> list[Gap]:
    """Candidate gaps with priority = importance × (1 − coverage) × feasibility."""
    seen = {normalize_query(q) for q in seen_queries}
    gaps: list[Gap] = []

    def add(gap_type: str, qid: str, description: str, query: str) -> None:
        cov = coverage.get(qid, {}).get("score", 0.0)
        duplicate = normalize_query(query) in seen
        feasibility = 0.0 if (duplicate or not feasible) else 1.0
        priority = round(_IMPORTANCE_WEIGHT[gap_type] * (1 - cov) * feasibility, 3)
        gaps.append(Gap(f"g{len(gaps) + 1}", gap_type, qid, description, priority, query))

    conflict_questions = set(unresolved_conflict_questions)
    for qid, text in sub_questions.items():
        cov = coverage.get(qid, {})
        if cov.get("evidence_count", 0) == 0:
            add("unanswered_subquestion", qid, f"No evidence yet for: {text}", text)
            continue
        if cov.get("score", 0) < threshold:
            if cov.get("diversity", 0) < 0.5:
                add(
                    "diversity_gap",
                    qid,
                    f"Evidence for {qid} comes from too few sources",
                    f"{text} independent sources",
                )
            weak = [
                c
                for c in claims
                if qid in c.sub_question_ids
                and c.importance == "central"
                and c.independent_sources < 2
            ]
            if weak:
                add(
                    "weak_support",
                    qid,
                    f"{len(weak)} central claim(s) rely on one source",
                    f"{text} evidence data",
                )
        if qid in conflict_questions:
            add(
                "unresolved_conflict",
                qid,
                f"Unresolved conflict on {qid}",
                f"{text} latest figures methodology",
            )
    return sorted(gaps, key=lambda g: (-g.priority, g.sub_question_id, g.id))


def normalize_query(query: str) -> str:
    return " ".join(sorted(set(tokenize(query))))


# --- conflicts -------------------------------------------------------------------


@dataclass(frozen=True)
class ClaimForConflict:
    id: str
    text: str
    sub_question_ids: frozenset[str]
    period: str | None
    geography: str | None
    sector: str | None
    quantity: tuple[float, str] | None


@dataclass
class ConflictFinding:
    claim_ids: list[str]
    conflict_type: str
    resolution: str
    severity: str
    summary: str
    analysis: dict[str, Any] = field(default_factory=dict)


def detect_conflicts(claims: Sequence[ClaimForConflict]) -> list[ConflictFinding]:
    """Candidate pairs share a sub-question and key terms; scope and period are
    compared first, so different periods or scopes are never `genuine`."""
    findings: list[ConflictFinding] = []
    for i, a in enumerate(claims):
        for b in claims[i + 1 :]:
            if not (a.sub_question_ids & b.sub_question_ids):
                continue
            shared = overlap(terms(a.text), terms(b.text))
            if shared < 0.25:
                continue
            numeric = (
                a.quantity is not None
                and b.quantity is not None
                and a.quantity[1] == b.quantity[1]
                and _relative_difference(a.quantity[0], b.quantity[0]) > 0.10
            )
            negation = is_negated(a.text) != is_negated(b.text) and shared >= 0.4
            if not (numeric or negation):
                continue
            analysis = {
                "term_overlap": round(shared, 3),
                "periods": [a.period, b.period],
                "geographies": [a.geography, b.geography],
                "sectors": [a.sector, b.sector],
            }
            if a.period and b.period and a.period != b.period:
                kind, resolution, severity = "temporal", "not_a_true_conflict", "low"
                summary = (
                    f"Different reporting periods ({a.period} vs {b.period});"
                    " likely a trend, not a contradiction."
                )
            elif (a.geography and b.geography and a.geography != b.geography) or (
                a.sector and b.sector and a.sector != b.sector
            ):
                kind, resolution, severity = "scope", "not_a_true_conflict", "low"
                summary = "Claims describe different populations or scopes."
            elif numeric and a.quantity is not None and b.quantity is not None:
                kind, resolution, severity = "genuine", "unresolved", "high"
                summary = "Same measure and scope reported with incompatible values."
                analysis["values"] = [a.quantity[0], b.quantity[0]]
                analysis["unit"] = a.quantity[1]
            else:
                kind, resolution, severity = "semantic", "unresolved", "medium"
                summary = "One source asserts what the other denies."
            findings.append(
                ConflictFinding([a.id, b.id], kind, resolution, severity, summary, analysis)
            )
    return findings


def _relative_difference(x: float, y: float) -> float:
    base = max(abs(x), abs(y))
    return abs(x - y) / base if base else 0.0


# --- verification and confidence -------------------------------------------------


@dataclass(frozen=True)
class JudgedEvidence:
    relation: str  # supports | refutes | irrelevant
    source_id: str
    publisher: str
    quality: float


MIN_INDEPENDENT_QUALITY = 0.5


def verification_status(
    judged: Sequence[JudgedEvidence], *, claim_type: str, in_genuine_conflict: bool
) -> str:
    """Rule table from research-engine §10.2. Counts alone never verify a claim."""
    supports = [j for j in judged if j.relation == "supports"]
    refutes = [j for j in judged if j.relation == "refutes"]
    if not supports and not refutes:
        return "insufficient_evidence"
    best_support = max((j.quality for j in supports), default=0.0)
    best_refute = max((j.quality for j in refutes), default=0.0)
    if refutes and best_refute >= best_support - 0.05:
        return "contradicted"
    if in_genuine_conflict:
        return "partially_supported"
    # Independence counts only sources of adequate quality: two low-quality outlets
    # with different names do not verify a claim (counts alone never verify).
    independent = {j.publisher for j in supports if j.quality >= MIN_INDEPENDENT_QUALITY}
    primary = claim_type == "direct" and any(j.quality >= 0.85 for j in supports)
    if len(independent) >= 2 or primary:
        return "verified" if not refutes else "partially_supported"
    return "partially_supported" if supports else "insufficient_evidence"


_VERIFICATION_SCORE = {
    "verified": 1.0,
    "partially_supported": 0.6,
    "contradicted": 0.1,
    "insufficient_evidence": 0.2,
    "unable_to_verify": 0.3,
    "unverified": 0.3,
}
CONFIDENCE_WEIGHTS = {
    "evidence_strength": 0.25,
    "source_quality": 0.2,
    "source_independence": 0.15,
    "consistency": 0.15,
    "recency": 0.1,
    "verification": 0.15,
}


def confidence(
    judged: Sequence[JudgedEvidence], status: str, *, unresolved_conflicts: int, recency: float
) -> dict[str, float]:
    supports = [j for j in judged if j.relation == "supports"]
    refutes = [j for j in judged if j.relation == "refutes"]
    strength = sum(j.quality for j in supports) - sum(j.quality for j in refutes)
    components = {
        "evidence_strength": round(max(0.0, min(1.0, 1 - math.exp(-strength))), 3),
        "source_quality": round(sum(j.quality for j in supports) / len(supports), 3)
        if supports
        else 0.0,
        "source_independence": round(min(len({j.publisher for j in supports}) / 3, 1.0), 3),
        "consistency": round(max(0.0, 1 - 0.4 * unresolved_conflicts), 3),
        "recency": round(recency, 3),
        "verification": _VERIFICATION_SCORE.get(status, 0.3),
    }
    components["overall"] = round(sum(components[k] * w for k, w in CONFIDENCE_WEIGHTS.items()), 3)
    return components
