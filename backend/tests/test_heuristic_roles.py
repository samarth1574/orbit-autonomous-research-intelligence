"""Deterministic heuristic roles: claim extraction from uploaded-document text."""

from __future__ import annotations

from app.agents.heuristic import HeuristicRoles, _sentences
from app.research.schemas import EvidenceView, ObjectiveAnalysis, SubQuestion

OBJECTIVE = "How is artificial intelligence changing healthcare employment in India in 2024?"

# Markdown as it arrives from an uploaded document: paragraphs, a list and raw HTML.
DOCUMENT_TEXT = (
    "Telemedicine clinics in Odisha hired 640 AI-assisted triage nurses in 2024, "
    "according to the clinic network.\n\n"
    '<script>window.__x = 1; alert("x")</script>\n\n'
    '<img src="x" onerror="window.__x = 2">\n\n'
    "- District hospitals in Kerala added 1,200 health-data technician posts in 2024 "
    "after deploying AI radiology triage.\n"
    "- Radiologist headcount in Kerala stayed flat between 2022 and 2024 while "
    "reporting times fell by 30 percent.\n"
    "## Staffing outlook\n"
    "Hospital administrators expected demand for 5,000 more AI technicians in India by 2028."
)


CLEAN_SENTENCES = [
    "Telemedicine clinics in Odisha hired 640 AI-assisted triage nurses in 2024, "
    "according to the clinic network.",
    "District hospitals in Kerala added 1,200 health-data technician posts in 2024 "
    "after deploying AI radiology triage.",
    "Radiologist headcount in Kerala stayed flat between 2022 and 2024 while "
    "reporting times fell by 30 percent.",
    "Hospital administrators expected demand for 5,000 more AI technicians in India by 2028.",
]


def test_sentences_split_at_blocks_and_skip_markup() -> None:
    # The first paragraph is not merged with the HTML after it; list markers are
    # dropped; the heading and the HTML fragments are not sentences.
    assert _sentences(DOCUMENT_TEXT) == CLEAN_SENTENCES
    assert all(sentence in DOCUMENT_TEXT for sentence in CLEAN_SENTENCES)


def _evidence(text: str) -> EvidenceView:
    return EvidenceView(
        label="E1",
        source_title="Clinic workforce memo",
        source_kind="document",
        publisher=None,
        published=None,
        text=text,
    )


async def test_claims_never_span_paragraphs_list_items_or_markup() -> None:
    roles = HeuristicRoles()
    analysis = await roles.understand(OBJECTIVE)
    claims = await roles.extract_claims(
        OBJECTIVE,
        [SubQuestion(id="q1", text="How is AI changing healthcare employment in India?")],
        analysis,
        [_evidence(DOCUMENT_TEXT)],
    )
    texts = [claim.text for claim in claims.claims]
    assert texts, "expected at least one claim from the document"
    for text in texts:
        assert "\n" not in text
        assert "<" not in text
        assert not text.startswith(("-", "#"))
    assert set(texts) <= set(CLEAN_SENTENCES)
    for claim in claims.claims:
        assert claim.quote is not None
        assert claim.quote in DOCUMENT_TEXT  # still a verbatim span of the evidence


async def test_plain_prose_is_still_split_into_sentences() -> None:
    roles = HeuristicRoles()
    text = (
        "Hospitals in Kerala created 9,500 AI-related roles in 2024 across district networks. "
        "Bengaluru accounted for 70% of the new roles reported by the association in 2025."
    )
    analysis = ObjectiveAnalysis(intent="healthcare employment", key_terms=["hospitals", "roles"])
    claims = await roles.extract_claims(
        OBJECTIVE,
        [SubQuestion(id="q1", text="Hospital AI roles in India")],
        analysis,
        [_evidence(text)],
    )
    assert sorted(c.text for c in claims.claims) == [
        "Bengaluru accounted for 70% of the new roles reported by the association in 2025.",
        "Hospitals in Kerala created 9,500 AI-related roles in 2024 across district networks.",
    ]
