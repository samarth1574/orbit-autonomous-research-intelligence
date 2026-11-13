"""`academic_search`: Semantic Scholar Graph API + arXiv API, merged and deduplicated.

Both APIs are called only at their fixed hosts and through the SSRF-guarded
client (host allowlist per call, redirects re-validated, size-capped bodies).
Results are interleaved by rank (Semantic Scholar first) and deduplicated by
DOI, arXiv ID or normalized title; duplicates are merged field by field.
If one source fails the other's results are still returned; if both fail the
more specific error is raised (`rate_limited` wins).

arXiv Atom feeds are parsed with `xml.etree` only after rejecting any
DOCTYPE/ENTITY declaration (a feed never needs one), so entity-expansion
attacks cannot reach the parser; the body is already capped at 2 MB.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.config import Settings
from app.tools.base import (
    ToolCapability,
    ToolContext,
    ToolError,
    ToolInput,
    ToolItem,
    ToolSpec,
)
from app.tools.fixtures import FixtureCorpus, default_corpus
from app.tools.http import (
    FEED_CONTENT_TYPES,
    JSON_CONTENT_TYPES,
    GuardedAsyncClient,
    Resolver,
    api_policy,
    guarded_client,
    guarded_get,
)
from app.tools.text import clean_text, query_terms, truncate
from app.tools.urls import normalize_arxiv_id, normalize_doi

logger = logging.getLogger("orbit.tools")

ARXIV_HOST = "export.arxiv.org"
ARXIV_URL = f"https://{ARXIV_HOST}/api/query"
S2_HOST = "api.semanticscholar.org"
S2_URL = f"https://{S2_HOST}/graph/v1/paper/search"
S2_FIELDS = "title,abstract,year,authors,venue,externalIds,url,publicationDate"
MAX_ARXIV_TERMS = 6
MAX_AUTHORS = 50

_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"
_ARXIV_ABS = re.compile(r"arxiv\.org/abs/(?P<id>[^\s?#]+)$")
_TITLE_KEY = re.compile(r"[^a-z0-9]+")
_GENERIC_PUBLISHERS = frozenset({None, "arXiv"})


# --- arXiv -----------------------------------------------------------------------


def arxiv_search_query(query: str) -> str:
    """`all:` terms joined with AND; only word characters reach the API."""
    terms = query_terms(query, expand=False)[:MAX_ARXIV_TERMS]
    if not terms:
        raise ToolError("invalid_query")
    return " AND ".join(f"all:{term}" for term in terms)


def _text(element: ET.Element | None) -> str:
    return clean_text(element.text or "") if element is not None else ""


def parse_arxiv_feed(body: bytes) -> list[ToolItem]:
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise ToolError("upstream_invalid_response")
    try:
        # Safe here: DTDs/entities were rejected above, the body is size-capped,
        # and ElementTree never fetches external resources.
        root = ET.fromstring(body)  # noqa: S314
    except ET.ParseError:
        raise ToolError("upstream_invalid_response") from None
    items: list[ToolItem] = []
    for entry in root.iter(f"{_ATOM}entry"):
        entry_id = _text(entry.find(f"{_ATOM}id"))
        match = _ARXIV_ABS.search(entry_id)
        title = _text(entry.find(f"{_ATOM}title"))
        if match is None or not title:
            continue  # includes arXiv's error entries (`/api/errors#...`)
        arxiv_id = normalize_arxiv_id(match.group("id"))
        summary = _text(entry.find(f"{_ATOM}summary"))
        authors = [
            name
            for author in entry.iter(f"{_ATOM}author")
            if (name := _text(author.find(f"{_ATOM}name")))
        ][:MAX_AUTHORS]
        external_ids = {"arxiv_id": arxiv_id}
        doi = _text(entry.find(f"{_ARXIV}doi"))
        if doi:
            external_ids["doi"] = normalize_doi(doi)
        published = _parse_date(_text(entry.find(f"{_ATOM}published")))
        items.append(
            ToolItem(
                title=title[:500],
                snippet=truncate(summary or title),
                source_kind="academic_paper",
                evidence_type="abstract" if summary else "metadata",
                url=f"https://arxiv.org/abs/{arxiv_id}",
                publisher="arXiv",
                authors=authors,
                published_at=published,
                external_ids=external_ids,
            )
        )
    return items


# --- Semantic Scholar --------------------------------------------------------------


class _S2Author(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None


class _S2Paper(BaseModel):
    model_config = ConfigDict(extra="ignore")
    paperId: str | None = None
    title: str | None = None
    abstract: str | None = None
    year: int | None = None
    venue: str | None = None
    url: str | None = None
    publicationDate: str | None = None
    externalIds: dict[str, Any] | None = None
    authors: list[_S2Author] | None = None


class _S2Response(BaseModel):
    model_config = ConfigDict(extra="ignore")
    data: list[_S2Paper] | None = None


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_semantic_scholar(payload: Any) -> list[ToolItem]:
    try:
        response = _S2Response.model_validate(payload)
    except ValidationError:
        raise ToolError("upstream_invalid_response") from None
    items: list[ToolItem] = []
    for paper in response.data or []:
        title = clean_text(paper.title or "")
        if not title:
            continue
        abstract = clean_text(paper.abstract or "")
        ids = paper.externalIds or {}
        external_ids: dict[str, str] = {}
        if paper.paperId:
            external_ids["semantic_scholar_id"] = paper.paperId
        if isinstance(ids.get("DOI"), str) and ids["DOI"]:
            external_ids["doi"] = normalize_doi(ids["DOI"])
        if isinstance(ids.get("ArXiv"), str) and ids["ArXiv"]:
            external_ids["arxiv_id"] = normalize_arxiv_id(ids["ArXiv"])
        published = _parse_date(paper.publicationDate)
        locator: dict[str, Any] = {}
        if published is None and paper.year and 1000 <= paper.year <= 9999:
            published = date(paper.year, 1, 1)
            locator["date_precision"] = "year"  # only the year is known
        venue = clean_text(paper.venue or "")
        url = paper.url if paper.url and paper.url.startswith("https://") else None
        if url is None and paper.paperId:
            url = f"https://www.semanticscholar.org/paper/{paper.paperId}"
        items.append(
            ToolItem(
                title=title[:500],
                snippet=truncate(abstract or title),
                source_kind="academic_paper",
                evidence_type="abstract" if abstract else "metadata",
                url=url,
                publisher=(venue or ("arXiv" if "arxiv_id" in external_ids else ""))[:300] or None,
                authors=[
                    clean_text(a.name)[:200]
                    for a in (paper.authors or [])
                    if a.name and a.name.strip()
                ][:MAX_AUTHORS],
                published_at=published,
                external_ids=external_ids,
                locator=locator,
            )
        )
    return items


# --- Merge -------------------------------------------------------------------------


def _keys(item: ToolItem) -> list[str]:
    keys: list[str] = []
    if doi := item.external_ids.get("doi"):
        keys.append(f"doi:{doi}")
    if arxiv_id := item.external_ids.get("arxiv_id"):
        keys.append(f"arxiv:{arxiv_id}")
    title = _TITLE_KEY.sub(" ", unicodedata.normalize("NFKC", item.title).lower()).strip()
    if len(title) >= 20:
        keys.append(f"title:{title}")
    return keys


def _precise(item: ToolItem) -> bool:
    return item.published_at is not None and item.locator.get("date_precision") != "year"


def _merge(primary: ToolItem, other: ToolItem) -> ToolItem:
    """Fill gaps in `primary` from a duplicate; `primary` wins on conflicts."""
    update: dict[str, Any] = {"external_ids": other.external_ids | primary.external_ids}
    if primary.evidence_type != "abstract" and other.evidence_type == "abstract":
        update |= {"snippet": other.snippet, "evidence_type": "abstract"}
    if not primary.authors and other.authors:
        update["authors"] = other.authors
    if other.published_at is not None and (
        primary.published_at is None or (_precise(other) and not _precise(primary))
    ):
        locator = {k: v for k, v in primary.locator.items() if k != "date_precision"}
        if not _precise(other):
            locator["date_precision"] = "year"
        update |= {"published_at": other.published_at, "locator": locator}
    if (
        other.publisher is not None
        and primary.publisher in _GENERIC_PUBLISHERS
        and (primary.publisher is None or other.publisher not in _GENERIC_PUBLISHERS)
    ):
        update["publisher"] = other.publisher  # a real venue beats "arXiv" / nothing
    return primary.model_copy(update=update)


def merge_results(*sources: Sequence[ToolItem]) -> list[ToolItem]:
    """Round-robin by rank across sources; duplicates merge into the first occurrence."""
    merged: list[ToolItem] = []
    index: dict[str, int] = {}
    depth = max((len(s) for s in sources), default=0)
    for rank in range(depth):
        for source in sources:
            if rank >= len(source):
                continue
            item = source[rank]
            keys = _keys(item)
            position = next((index[k] for k in keys if k in index), None)
            if position is None:
                position = len(merged)
                merged.append(item)
            else:
                merged[position] = _merge(merged[position], item)
            for key in _keys(merged[position]):
                index.setdefault(key, position)
    return merged


# --- Tool --------------------------------------------------------------------------


class AcademicSearchTool:
    spec = ToolSpec(
        name="academic_search",
        version="1.0",
        description=(
            "Search scholarly papers (Semantic Scholar and arXiv) by keywords; returns "
            "titles, abstracts, authors, venues, dates and DOI/arXiv identifiers."
        ),
        capability=ToolCapability.ACADEMIC_SEARCH,
        network_access=True,
        timeout_seconds=20.0,
        max_results=10,
    )

    def __init__(
        self, *, resolver: Resolver | None = None, corpus: FixtureCorpus | None = None
    ) -> None:
        self._resolver = resolver
        self._corpus = corpus

    def available(self, settings: Settings, *, deterministic: bool) -> bool:
        return settings.academic_search_enabled

    async def run(self, call: ToolInput, context: ToolContext) -> list[ToolItem]:
        if context.deterministic:
            corpus = self._corpus or default_corpus()
            return corpus.search(
                call.query, source_kinds=("academic_paper",), limit=call.max_results
            )
        async with guarded_client(context.http, resolver=self._resolver) as client:
            results = await asyncio.gather(
                self._semantic_scholar(client, call, context.settings),
                self._arxiv(client, call),
                return_exceptions=True,
            )
        lists: list[list[ToolItem]] = []
        errors: list[ToolError] = []
        for result in results:
            if isinstance(result, list):
                lists.append(result)
            elif isinstance(result, ToolError):
                errors.append(result)
            elif isinstance(result, Exception):
                logger.warning(
                    "academic source failed", extra={"error_type": type(result).__name__}
                )
                errors.append(ToolError("tool_failed"))
            else:
                raise result  # cancellation and other BaseExceptions propagate
        if not lists:
            raise next((e for e in errors if e.code == "rate_limited"), errors[0])
        return merge_results(*lists)[: call.max_results]

    async def _semantic_scholar(
        self, client: GuardedAsyncClient, call: ToolInput, settings: Settings
    ) -> list[ToolItem]:
        headers = {"Accept": "application/json"}
        if settings.semantic_scholar_api_key is not None:
            headers["x-api-key"] = settings.semantic_scholar_api_key.get_secret_value()
        result = await guarded_get(
            client,
            S2_URL,
            policy=api_policy(S2_HOST, JSON_CONTENT_TYPES),
            params={"query": call.query, "limit": str(call.max_results), "fields": S2_FIELDS},
            headers=headers,
        )
        try:
            payload = json.loads(result.content)
        except ValueError:
            raise ToolError("upstream_invalid_response") from None
        return parse_semantic_scholar(payload)

    async def _arxiv(self, client: GuardedAsyncClient, call: ToolInput) -> list[ToolItem]:
        result = await guarded_get(
            client,
            ARXIV_URL,
            policy=api_policy(ARXIV_HOST, FEED_CONTENT_TYPES),
            params={
                "search_query": arxiv_search_query(call.query),
                "start": "0",
                "max_results": str(call.max_results),
                "sortBy": "relevance",
                "sortOrder": "descending",
            },
            headers={"Accept": "application/atom+xml"},
        )
        return parse_arxiv_feed(result.content)
