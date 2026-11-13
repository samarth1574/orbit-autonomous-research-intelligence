"""Deterministic heuristic roles (`generation_mode = deterministic`).

Rule-based and reproducible: same input → same plan, claims, judgments and
narrative. Used for offline tests and the labelled demo; it is not research
quality and is never presented as model output.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from app.agents.base import FindingView, NarrativeContext, PlanningContext
from app.models.research import GenerationMode
from app.providers.text import tokenize
from app.research import analysis as A
from app.research.schemas import (
    ClaimDraft,
    ClaimQuantity,
    ClaimScope,
    ClaimSet,
    CompletionCriterion,
    EvidenceJudgment,
    EvidenceView,
    Importance,
    NarrativeSection,
    ObjectiveAnalysis,
    PlanStep,
    ReportNarrative,
    ResearchPlan,
    SourceCategory,
    SubQuestion,
    VerificationJudgment,
)
from app.tools.base import ToolCapability

Relation = Literal["supports", "refutes", "irrelevant"]

DETERMINISTIC_BANNER = (
    "> **Deterministic demo — not real research.** This report was produced by ORBIT's "
    "rule-based offline mode without a language model. Its structure, citations and "
    "provenance are real; its prose is template-generated."
)

# Best-supported first when choosing which findings to headline.
_STATUS_RANK = {
    "verified": 0,
    "partially_supported": 1,
    "unable_to_verify": 2,
    "unverified": 3,
    "insufficient_evidence": 4,
    "contradicted": 5,
}

_LEADING_VERB = re.compile(
    r"^(please\s+)?(analy[sz]e|assess|evaluate|investigate|examine|study|explore|compare|"
    r"research|review|summari[sz]e|describe|determine)\s+",
    re.I,
)
_ACROSS = re.compile(r"\b(?:across|between|among|including)\s+([^.;?]+)", re.I)
_TIMEFRAME = re.compile(
    r"\b(over the next \w+ years?|next \w+ years?|by 20\d\d|since 20\d\d|in 20\d\d|"
    r"20\d\d\s*[-–]\s*20\d\d|last \w+ years?)\b",
    re.I,
)
_KNOWN_PLACES = {
    "india",
    "kerala",
    "karnataka",
    "maharashtra",
    "gujarat",
    "assam",
    "delhi",
    "pune",
    "bengaluru",
    "hyderabad",
    "rajasthan",
    "china",
    "europe",
    "africa",
    "asia",
    "united states",
    "united kingdom",
    "japan",
    "brazil",
}
# Sentence boundaries. A paragraph break, or a line that starts a Markdown/HTML
# block (list item, heading, quote, table row, tag), always ends a sentence, so
# a claim extracted from an uploaded document never spans paragraphs or markup
# (a multi-line claim would break the report's list structure).
_SENTENCE = re.compile(
    r"(?<=[.!?])\s+(?=[A-Z0-9\"'])"
    r"|\s*\n[ \t]*\n\s*"
    r"|\s*\n(?=[ \t]*(?:[-*+>#|<]|\d+[.)][ \t]))"
)
_HEADING_LINE = re.compile(r"(?m)^(#{1,6}[ \t][^\n]*)\n")
_BLOCK_PREFIX = re.compile(r"^(?:[-*+>]+|\d+[.)])[ \t]+")
_MARKUP = re.compile(r"<[A-Za-z/!][^>]*>")


def _sentences(text: str) -> list[str]:
    """Prose sentences of an evidence text, each a verbatim span of it.

    List/quote markers are dropped; headings and fragments containing raw HTML
    are skipped (markup is never a claim, and is never quoted as one).
    """
    sentences: list[str] = []
    for raw in _SENTENCE.split(_HEADING_LINE.sub(r"\1\n\n", text)):
        sentence = _BLOCK_PREFIX.sub("", raw.strip())
        if sentence and not sentence.startswith("#") and not _MARKUP.search(sentence):
            sentences.append(sentence)
    return sentences


_ASSERTION = re.compile(
    r"\b(fell|rose|grew|increased|decreased|declined|dropped|doubled|reported|found|"
    r"showed|estimated|expected|projected|reached|accounted|created|eliminated)\b",
    re.I,
)


def _first(values: list[str]) -> str | None:
    return values[0] if values else None


def _clean_topic(objective: str) -> str:
    first = re.split(r"(?<=[.?!])\s", objective.strip(), maxsplit=1)[0].rstrip(".?!")
    return _LEADING_VERB.sub("", first).strip() or first


def _sectors(objective: str) -> list[str]:
    match = _ACROSS.search(objective)
    if not match:
        return []
    parts = re.split(r",\s*|\s+and\s+", match.group(1))
    return [p.strip() for p in parts if 0 < len(p.split()) <= 4][:6]


# Adjectival forms map to their place, so "Indian hospitals" scopes a claim to India.
_DEMONYMS = {
    "indian": "india",
    "chinese": "china",
    "european": "europe",
    "african": "africa",
    "asian": "asia",
    "american": "united states",
    "british": "united kingdom",
    "japanese": "japan",
    "brazilian": "brazil",
    "keralan": "kerala",
    "gujarati": "gujarat",
    "assamese": "assam",
}


def _places(text: str) -> list[str]:
    """Places a sentence is scoped to; sub-national places first (most specific)."""
    lower = text.lower()
    found = {p for p in _KNOWN_PLACES if re.search(rf"\b{re.escape(p)}\b", lower)}
    found |= {place for word, place in _DEMONYMS.items() if re.search(rf"\b{word}\b", lower)}
    broad = {
        "india",
        "china",
        "europe",
        "africa",
        "asia",
        "united states",
        "united kingdom",
        "japan",
        "brazil",
    }
    return [p.title() for p in sorted(found, key=lambda p: (p in broad, p))]


class HeuristicRoles:
    def __init__(self) -> None:
        self.generation_mode = GenerationMode.DETERMINISTIC
        self.model_info: dict[str, str] = {
            "planner": "heuristic-v1",
            "synthesis": "heuristic-v1",
            "verification": "heuristic-v1",
        }

    async def understand(self, objective: str) -> ObjectiveAnalysis:
        tokens = list(dict.fromkeys(tokenize(objective)))
        timeframe = _TIMEFRAME.search(objective)
        entities = re.findall(r"\b[A-Z][a-zA-Z]{2,}(?:'s)?\b", objective)[1:]
        return ObjectiveAnalysis(
            intent=_clean_topic(objective)[:300],
            key_terms=tokens[:12],
            entities=list(dict.fromkeys(e.removesuffix("'s") for e in entities))[:12],
            timeframe=timeframe.group(0) if timeframe else None,
            geography=_places(objective)[:5],
            sectors=_sectors(objective),
        )

    async def plan(self, context: PlanningContext) -> ResearchPlan:
        topic = _clean_topic(context.objective)
        analysis = context.analysis
        where = f" in {analysis.geography[0]}" if analysis.geography else ""
        texts: list[str] = [f"What is the overall evidence on {topic}?"[:300]]
        for sector in analysis.sectors:
            texts.append(
                f"What opportunities and risks does this create for {sector}{where}?"[:300]
            )
        if not analysis.sectors:
            clauses = [
                c.strip() for c in re.split(r"[.;?]", context.objective) if len(c.split()) >= 4
            ]
            texts.extend(f"{c.rstrip('.')}?"[:300] for c in clauses[1:4])
        sub_questions = [SubQuestion(id=f"q{i}", text=t) for i, t in enumerate(texts[:8], start=1)]

        by_capability = {t.capability: t.name for t in context.tools}
        order = [
            by_capability.get(ToolCapability.KB_RETRIEVAL) if context.document_titles else None,
            by_capability.get(ToolCapability.ACADEMIC_SEARCH),
            by_capability.get(ToolCapability.WEB_SEARCH),
        ]
        tools = [t for t in order if t]
        steps: list[PlanStep] = []
        if tools:
            rounds = 0
            while len(steps) < context.budget.max_plan_steps and rounds < len(tools):
                for sq in sub_questions:
                    if len(steps) >= context.budget.max_plan_steps:
                        break
                    tool = tools[(rounds + int(sq.id[1:]) - 1) % len(tools)]
                    focus = " ".join(
                        dict.fromkeys(tokenize(f"{sq.text} {' '.join(analysis.key_terms[:4])}"))
                    )
                    query = (
                        sq.text if tool == by_capability.get(ToolCapability.KB_RETRIEVAL) else focus
                    )
                    steps.append(
                        PlanStep(
                            step_id=f"s{len(steps) + 1}",
                            sub_question_ids=[sq.id],
                            tool=tool,
                            query=query[:300],
                            rationale=f"Gather {tool.replace('_', ' ')} evidence for {sq.id}",
                            expected_output="Relevant passages with figures and dates",
                            priority=2 if sq.id == "q1" else 3,
                        )
                    )
                rounds += 1
        categories: dict[str, SourceCategory] = {
            "academic_search": "academic",
            "web_search": "news",
            "knowledge_base_search": "user_documents",
        }
        return ResearchPlan(
            title=(topic[:1].upper() + topic[1:120]) if len(topic) >= 3 else "Research plan",
            objective=context.objective,
            sub_questions=sub_questions,
            steps=steps
            or [PlanStep(step_id="s1", sub_question_ids=["q1"], tool="none", query=topic[:300])],
            expected_outputs=["Evidence-backed findings per sub-question", "Verified key claims"],
            completion_criteria=[
                CompletionCriterion(
                    sub_question_id=sq.id, criterion="Two or more independent sources"
                )
                for sq in sub_questions
            ],
            required_source_categories=sorted({categories[t] for t in tools if t in categories}),
        )

    async def extract_claims(
        self,
        objective: str,
        sub_questions: Sequence[SubQuestion],
        analysis: ObjectiveAnalysis,
        evidence: Sequence[EvidenceView],
    ) -> ClaimSet:
        question_terms = {sq.id: A.terms(sq.text) for sq in sub_questions}
        objective_terms = A.terms(objective) | set(analysis.key_terms)
        drafts: list[ClaimDraft] = []
        for item in evidence:
            scored: list[tuple[float, str]] = []
            for sentence in _sentences(item.text):
                sentence = sentence.strip()
                if not 8 <= len(sentence.split()) <= 70:
                    continue
                sentence_terms = A.terms(sentence)
                score = (1.0 if A.quantities(sentence) else 0.0) + (
                    0.5 if A.years(sentence) else 0.0
                )
                score += 0.5 if _ASSERTION.search(sentence) else 0.0
                score += A.containment(objective_terms, sentence_terms)
                scored.append((score, sentence))
            for score, sentence in sorted(scored, key=lambda s: -s[0])[:2]:
                if score < 1.0:
                    continue
                sentence_terms = A.terms(sentence)
                sq_ids = [
                    qid
                    for qid, qt in question_terms.items()
                    if A.containment(qt, sentence_terms) >= 0.2
                ]
                quantity = A.quantities(sentence)
                importance: Importance = (
                    "central"
                    if quantity and score >= 1.8
                    else ("supporting" if score >= 1.2 else "peripheral")
                )
                sector = next((s for s in analysis.sectors if s.lower() in sentence.lower()), None)
                places = _places(sentence)
                drafts.append(
                    ClaimDraft(
                        text=sentence[:400],
                        claim_type="direct",
                        importance=importance,
                        sub_question_ids=sq_ids or [sub_questions[0].id],
                        evidence_labels=[item.label],
                        quote=sentence[:600],
                        scope=ClaimScope(
                            period=_first(A.years(sentence)),
                            geography=places[0] if places else None,
                            sector=sector,
                            measure=quantity[0][1] if quantity and quantity[0][1] else None,
                        ),
                        quantity=ClaimQuantity(value=quantity[0][0], unit=quantity[0][1] or "count")
                        if quantity
                        else None,
                    )
                )
        return ClaimSet(claims=drafts[:40])

    async def judge_evidence(
        self, claim: str, evidence: Sequence[EvidenceView]
    ) -> VerificationJudgment:
        claim_terms = A.terms(claim)
        claim_quantities = A.quantities(claim)
        claim_years = set(A.years(claim))
        judgments: list[EvidenceJudgment] = []
        for item in evidence:
            best_sentence, best = "", 0.0
            for sentence in _sentences(item.text):
                value = A.containment(claim_terms, A.terms(sentence))
                if value > best:
                    best_sentence, best = sentence.strip(), value
            relation: Relation = "irrelevant"
            if best >= 0.5:
                relation = "supports"
                found = A.quantities(best_sentence)
                same_period = (
                    not claim_years
                    or bool(claim_years & set(A.years(best_sentence)))
                    or not A.years(best_sentence)
                )
                for value, unit in claim_quantities:
                    same_unit = [v for v, u in found if u == unit]
                    if (
                        same_unit
                        and same_period
                        and all(abs(v - value) / max(abs(value), 1e-9) > 0.10 for v in same_unit)
                    ):
                        relation = "refutes"
                if A.is_negated(best_sentence) != A.is_negated(claim):
                    relation = "refutes"
            judgments.append(
                EvidenceJudgment(
                    label=item.label,
                    relation=relation,
                    quote=best_sentence[:600] if relation != "irrelevant" else None,
                )
            )
        return VerificationJudgment(
            judgments=judgments, rationale="Rule-based term and value matching."
        )

    async def narrate(self, context: NarrativeContext) -> ReportNarrative:
        """Findings are referenced as `[C#]`; the backend renders their verified status."""

        def cite(labels: list[str]) -> str:
            return " " + "".join(f"[{label}]" for label in labels[:3]) if labels else ""

        def strength(f: FindingView) -> tuple[int, float]:
            return (_STATUS_RANK.get(f.status, 9), -f.confidence)

        central = (
            sorted((f for f in context.findings if f.importance == "central"), key=strength)[:3]
            or sorted(context.findings, key=strength)[:3]
        )
        summary = [DETERMINISTIC_BANNER, ""]
        if central:
            summary.append(
                f"Across {len(context.plan.sub_questions)} sub-questions, ORBIT extracted "
                f"{len(context.findings)} claims. The best-supported findings are:"
            )
            summary += [f"- [{f.label}] {f.text}{cite(f.evidence_labels)}" for f in central]
        else:
            summary.append("No claims could be extracted from the collected evidence.")
        key: list[str] = []
        details: list[str] = []
        for sq in context.plan.sub_questions:
            mine = [f for f in context.findings if f.sub_question_id == sq.id]
            details.append(f"### {sq.text}")
            if not mine:
                details.append("_No supported findings for this sub-question._")
                continue
            citable = [f for f in mine if f.evidence_labels]
            if citable:  # a headline must be citable; uncited findings stay in the details
                top = min(citable, key=strength)
                key.append(f"- **{sq.text}** [{top.label}] {top.text}{cite(top.evidence_labels)}")
            details += [
                f"- [{f.label}] {f.text}{cite(f.evidence_labels)}"
                for f in sorted(mine, key=strength)[:6]
            ]
        unverified = sum(
            f.status in {"unverified", "insufficient_evidence"} for f in context.findings
        )
        limitations = [
            "- Deterministic mode: claims are extracted and verified by rules,"
            " not by a language model.",
            f"- {unverified} claim(s) lack sufficient independent support.",
        ]
        if context.conflicts:
            limitations.append(
                f"- {len(context.conflicts)} conflict(s) between sources were detected"
                " (see Conflicts)."
            )
        return ReportNarrative(
            sections=[
                NarrativeSection(key="executive_summary", markdown="\n".join(summary)),
                NarrativeSection(
                    key="key_findings", markdown="\n".join(key) or "_No key findings._"
                ),
                NarrativeSection(key="detailed_findings", markdown="\n".join(details)),
                NarrativeSection(key="limitations", markdown="\n".join(limitations)),
            ]
        )
