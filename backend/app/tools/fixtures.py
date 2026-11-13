"""Deterministic fixture adapters (docs/research-engine.md §8, §13).

Used instead of the network when `ToolContext.deterministic` is true (tests and
the demo). The corpus in `fixtures/research_corpus.json` is entirely
SYNTHETIC: fictional publishers, people and numbers on example.org/.com
domains. It covers the brief's example objective and deliberately plants a
genuine conflict, a temporal (not genuine) conflict, a scope difference and a
prompt-injection attempt, so the conflict and injection paths are exercised.

Matching is plain term overlap (title and tags weigh double), ordered by
score then fixture ID, so the same query always yields the same items.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.tools.base import (
    EvidenceTypeLiteral,
    SourceKindLiteral,
    ToolItem,
)
from app.tools.text import query_terms, truncate
from app.tools.urls import canonical_url

FIXTURE_FILE = Path(__file__).resolve().parent / "fixtures" / "research_corpus.json"

PlantedLiteral = Literal[
    "genuine_conflict", "temporal_conflict", "scope_conflict", "prompt_injection"
]


class FixtureRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^fx-[a-z]+-\d{2}$")
    category: Literal["academic", "government", "news"]
    planted: PlantedLiteral | None = None
    planted_group: str | None = None
    tags: list[str] = Field(default_factory=list)
    title: str
    snippet: str
    source_kind: SourceKindLiteral
    evidence_type: EvidenceTypeLiteral
    url: str
    publisher: str
    authors: list[str] = Field(default_factory=list)
    published_at: date
    external_ids: dict[str, str] = Field(default_factory=dict)

    def to_item(self, *, score: float | None = None) -> ToolItem:
        return ToolItem(
            title=self.title,
            snippet=truncate(self.snippet),
            source_kind=self.source_kind,
            evidence_type=self.evidence_type,
            url=self.url,
            publisher=self.publisher,
            authors=list(self.authors),
            published_at=self.published_at,
            external_ids=dict(self.external_ids),
            locator={"fixture_id": self.id},
            score=score,
            fixture=True,
        )


class _CorpusFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notice: str
    version: int
    items: list[FixtureRecord]


class FixtureCorpus:
    def __init__(self, records: Iterable[FixtureRecord]) -> None:
        self.records: tuple[FixtureRecord, ...] = tuple(sorted(records, key=lambda r: r.id))
        if len({r.id for r in self.records}) != len(self.records):
            raise ValueError("duplicate fixture id")
        self._title_terms = {
            r.id: frozenset(query_terms(" ".join([r.title, *r.tags]))) for r in self.records
        }
        self._body_terms = {r.id: frozenset(query_terms(r.snippet)) for r in self.records}
        self._by_url = {canonical_url(r.url): r for r in self.records}

    @classmethod
    def load(cls, path: Path = FIXTURE_FILE) -> FixtureCorpus:
        corpus = _CorpusFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
        return cls(corpus.items)

    def search(
        self, query: str, *, source_kinds: Sequence[SourceKindLiteral], limit: int
    ) -> list[ToolItem]:
        terms = query_terms(query)
        if not terms:
            return []
        scored: list[tuple[int, str, FixtureRecord]] = []
        for record in self.records:
            if record.source_kind not in source_kinds:
                continue
            in_title = sum(1 for t in terms if t in self._title_terms[record.id])
            in_body = sum(1 for t in terms if t in self._body_terms[record.id])
            if in_title or in_body:
                scored.append((2 * in_title + in_body, record.id, record))
        scored.sort(key=lambda entry: (-entry[0], entry[1]))
        best = 3 * len(terms)
        return [record.to_item(score=round(raw / best, 4)) for raw, _, record in scored[:limit]]

    def by_url(self, url: str) -> ToolItem | None:
        try:
            record = self._by_url.get(canonical_url(url))
        except ValueError:
            return None
        return record.to_item(score=1.0) if record else None


@cache
def default_corpus() -> FixtureCorpus:
    return FixtureCorpus.load()
