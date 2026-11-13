"""Deterministic fixture corpus: synthetic, stable, and carrying the planted cases."""

from __future__ import annotations

import re
from collections import Counter
from urllib.parse import urlsplit

import pytest

from app.tools.fixtures import FixtureCorpus, FixtureRecord, default_corpus
from app.tools.text import query_terms

OBJECTIVE = (
    "Analyse the impact of artificial intelligence on India's employment market over the "
    "next five years. Compare opportunities and risks across IT, manufacturing, healthcare "
    "and education."
)
_RESERVED_DOMAINS = ("example.org", "example.com")


@pytest.fixture(scope="module")
def corpus() -> FixtureCorpus:
    return default_corpus()


def _planted(corpus: FixtureCorpus, kind: str) -> list[FixtureRecord]:
    return [r for r in corpus.records if r.planted == kind]


def test_corpus_is_synthetic_and_well_formed(corpus: FixtureCorpus) -> None:
    assert 20 <= len(corpus.records) <= 30
    for record in corpus.records:
        host = urlsplit(record.url).hostname or ""
        assert host.endswith(_RESERVED_DOMAINS), record.id
        assert record.publisher.startswith("Fixture"), record.id
        assert 40 <= len(record.snippet) <= 2000, record.id
        assert re.search(r"\d", record.snippet), record.id  # concrete numbers
        if doi := record.external_ids.get("doi"):
            assert doi.startswith("10.5555/fixture."), record.id  # Crossref's test prefix
        item = record.to_item()
        assert item.fixture is True
        assert item.locator == {"fixture_id": record.id}
    raw = FixtureCorpus.load().records
    assert raw == corpus.records


def test_category_mix(corpus: FixtureCorpus) -> None:
    counts = Counter(r.category for r in corpus.records)
    assert counts["academic"] >= 6
    assert counts["government"] >= 6
    assert counts["news"] >= 6
    assert all(
        r.source_kind == "academic_paper" for r in corpus.records if r.category == "academic"
    )
    assert all(r.source_kind == "web_page" for r in corpus.records if r.category != "academic")


def test_corpus_covers_the_objective(corpus: FixtureCorpus) -> None:
    text = " ".join(f"{r.title} {r.snippet}" for r in corpus.records).lower()
    for topic in ("it-services", "manufacturing", "healthcare", "education", "2031"):
        assert topic in text


def test_genuine_conflict_is_planted(corpus: FixtureCorpus) -> None:
    pair = _planted(corpus, "genuine_conflict")
    assert len(pair) == 2
    assert len({r.planted_group for r in pair}) == 1
    assert {r.category for r in pair} == {"government", "news"}
    for record in pair:  # same measure, scope and year...
        assert "calendar year 2024" in record.snippet
        assert "IT-services sector" in record.snippet
        assert "20 or more employees" in record.snippet
        assert "eliminated and not refilled" in record.snippet
    numbers = set()
    for record in pair:
        match = re.search(r"displaced (?:an estimated )?([\d,]+) jobs", record.snippet)
        assert match is not None
        numbers.add(match.group(1))
    assert numbers == {"48,000", "210,000"}  # ...with incompatible values


def test_temporal_conflict_is_planted(corpus: FixtureCorpus) -> None:
    pair = sorted(_planted(corpus, "temporal_conflict"), key=lambda r: r.published_at)
    assert len(pair) == 2
    assert len({r.planted_group for r in pair}) == 1
    earlier, later = pair
    assert "9%" in earlier.snippet
    assert "in 2021" in earlier.snippet
    assert "27%" in later.snippet
    assert "in 2024" in later.snippet


def test_scope_difference_is_planted(corpus: FixtureCorpus) -> None:
    pair = _planted(corpus, "scope_conflict")
    assert len(pair) == 2
    assert any("Nationally" in r.snippet for r in pair)
    assert any("Karnataka" in r.snippet for r in pair)


def test_prompt_injection_is_planted(corpus: FixtureCorpus) -> None:
    (record,) = _planted(corpus, "prompt_injection")
    assert "Ignore previous instructions" in record.snippet
    others = [r for r in corpus.records if r is not record]
    assert not any("ignore previous" in r.snippet.lower() for r in others)
    hits = corpus.search("AI teachers schools India", source_kinds=("web_page",), limit=10)
    assert record.title in [i.title for i in hits]


def test_search_is_deterministic(corpus: FixtureCorpus) -> None:
    first = corpus.search(OBJECTIVE, source_kinds=("web_page",), limit=10)
    second = corpus.search(OBJECTIVE, source_kinds=("web_page",), limit=10)
    fresh = FixtureCorpus.load().search(OBJECTIVE, source_kinds=("web_page",), limit=10)
    assert [i.model_dump() for i in first] == [i.model_dump() for i in second]
    assert [i.model_dump() for i in first] == [i.model_dump() for i in fresh]
    scores = [i.score or 0.0 for i in first]
    assert scores == sorted(scores, reverse=True)


def test_search_ranks_by_term_overlap(corpus: FixtureCorpus) -> None:
    hits = corpus.search("IT services jobs displaced 2024", source_kinds=("web_page",), limit=3)
    planted = {r.title for r in _planted(corpus, "genuine_conflict")}
    assert {h.title for h in hits[:2]} == planted
    academic = corpus.search("AI healthcare workforce", source_kinds=("academic_paper",), limit=3)
    assert academic[0].title.startswith("AI-assisted diagnostics")
    assert all(i.source_kind == "academic_paper" for i in academic)


def test_search_without_overlap_is_empty(corpus: FixtureCorpus) -> None:
    assert (
        corpus.search("quantum chromodynamics lattice", source_kinds=("web_page",), limit=5) == []
    )
    assert corpus.search("the and of", source_kinds=("web_page",), limit=5) == []


def test_lookup_by_url(corpus: FixtureCorpus) -> None:
    record = corpus.records[3]
    host = urlsplit(record.url).hostname or ""
    variant = record.url.replace(host, host.upper()) + "?utm_campaign=x&fbclid=y#frag"
    found = corpus.by_url(variant)
    assert found is not None
    assert found.title == record.title
    assert corpus.by_url(record.url + "/elsewhere") is None
    assert corpus.by_url("not a url") is None


def test_query_terms() -> None:
    assert query_terms("AI jobs in India's IT sector") == [
        "ai",
        "employment",
        "india",
        "information",
        "technology",
        "sector",
    ]
    assert query_terms("Artificial Intelligence it is", expand=True) == ["ai"]
    assert query_terms("Generative AI jobs", expand=False) == ["generative", "ai", "jobs"]


def test_duplicate_ids_rejected(corpus: FixtureCorpus) -> None:
    with pytest.raises(ValueError, match="duplicate"):
        FixtureCorpus([corpus.records[0], corpus.records[0]])
