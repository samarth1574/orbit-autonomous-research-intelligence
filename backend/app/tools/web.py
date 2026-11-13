"""`web_search`: Brave Search API adapter (+ fixtures in deterministic mode).

Brave was chosen because its web-search endpoint is a plain GET
(`GET https://api.search.brave.com/res/v1/web/search`, key in the
`X-Subscription-Token` header), which fits the tool contract's "no non-GET
HTTP" rule; Tavily's search endpoint is POST-only. The adapter is used only
when `WEB_SEARCH_PROVIDER=brave` and `WEB_SEARCH_API_KEY` is set; otherwise
the tool is unavailable outside deterministic mode.

Result descriptions are stripped of markup; URLs are canonicalized (lower-cased
host, fragment and tracking parameters removed) and deduplicated.
"""

from __future__ import annotations

import json
from datetime import date
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.config import Settings
from app.tools.base import (
    ToolCapability,
    ToolContext,
    ToolError,
    ToolInput,
    ToolItem,
    ToolSpec,
    ToolStatus,
)
from app.tools.fixtures import FixtureCorpus, default_corpus
from app.tools.http import (
    JSON_CONTENT_TYPES,
    GuardedAsyncClient,
    Resolver,
    api_policy,
    guarded_client,
    guarded_get,
)
from app.tools.text import strip_tags, truncate
from app.tools.urls import canonical_url

BRAVE_PROVIDER = "brave"
BRAVE_HOST = "api.search.brave.com"
BRAVE_URL = f"https://{BRAVE_HOST}/res/v1/web/search"
MAX_EXTRA_SNIPPETS = 3


class _BraveProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None


class _BraveMetaUrl(BaseModel):
    model_config = ConfigDict(extra="ignore")
    hostname: str | None = None


class _BraveResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = None
    url: str | None = None
    description: str | None = None
    page_age: str | None = None
    extra_snippets: list[str] | None = None
    profile: _BraveProfile | None = None
    meta_url: _BraveMetaUrl | None = None


class _BraveWeb(BaseModel):
    model_config = ConfigDict(extra="ignore")
    results: list[_BraveResult] | None = None


class _BraveResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    web: _BraveWeb | None = None


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_brave(payload: object) -> list[ToolItem]:
    try:
        response = _BraveResponse.model_validate(payload)
    except ValidationError:
        raise ToolError("upstream_invalid_response") from None
    items: list[ToolItem] = []
    seen: set[str] = set()
    for result in (response.web.results if response.web else None) or []:
        if not result.url:
            continue
        try:
            url = canonical_url(result.url)
        except ValueError:
            continue  # not an absolute http(s) URL
        if url in seen:
            continue
        parts = [strip_tags(result.description or "")]
        parts += [strip_tags(s) for s in (result.extra_snippets or [])[:MAX_EXTRA_SNIPPETS]]
        snippet = " … ".join(p for p in parts if p)
        title = strip_tags(result.title or "")
        if not snippet or not title:
            continue
        seen.add(url)
        host = urlsplit(url).hostname or ""
        publisher = (
            strip_tags(result.profile.name) if result.profile and result.profile.name else ""
        )
        items.append(
            ToolItem(
                title=title[:500],
                snippet=truncate(snippet),
                source_kind="web_page",
                evidence_type="quotation",
                url=url,
                publisher=(publisher or host)[:300] or None,
                published_at=_parse_date(result.page_age),
            )
        )
    return items


def brave_configured(settings: Settings) -> bool:
    provider = (settings.web_search_provider or "").strip().lower()
    return provider == BRAVE_PROVIDER and settings.web_search_api_key is not None


class WebSearchTool:
    spec = ToolSpec(
        name="web_search",
        version="1.0",
        description=(
            "Search the public web by keywords; returns page titles, URLs, publishers "
            "and result snippets."
        ),
        capability=ToolCapability.WEB_SEARCH,
        network_access=True,
        timeout_seconds=15.0,
        max_results=10,
    )

    def __init__(
        self, *, resolver: Resolver | None = None, corpus: FixtureCorpus | None = None
    ) -> None:
        self._resolver = resolver
        self._corpus = corpus

    def available(self, settings: Settings, *, deterministic: bool) -> bool:
        return deterministic or brave_configured(settings)

    async def run(self, call: ToolInput, context: ToolContext) -> list[ToolItem]:
        if context.deterministic:
            corpus = self._corpus or default_corpus()
            return corpus.search(call.query, source_kinds=("web_page",), limit=call.max_results)
        if not brave_configured(context.settings):
            raise ToolError("tool_not_configured", ToolStatus.BLOCKED)
        async with guarded_client(context.http, resolver=self._resolver) as client:
            return await self._brave(client, call, context.settings)

    async def _brave(
        self, client: GuardedAsyncClient, call: ToolInput, settings: Settings
    ) -> list[ToolItem]:
        key = settings.web_search_api_key
        if key is None:
            raise ToolError("tool_not_configured", ToolStatus.BLOCKED)
        result = await guarded_get(
            client,
            BRAVE_URL,
            policy=api_policy(BRAVE_HOST, JSON_CONTENT_TYPES),
            params={
                "q": call.query,
                "count": str(min(call.max_results, 20)),
                "safesearch": "moderate",
                "text_decorations": "false",
                "result_filter": "web",
            },
            headers={"Accept": "application/json", "X-Subscription-Token": key.get_secret_value()},
        )
        try:
            payload = json.loads(result.content)
        except ValueError:
            raise ToolError("upstream_invalid_response") from None
        return parse_brave(payload)[: call.max_results]
