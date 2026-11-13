"""`web_search`: Brave adapter parsing, configuration gating, errors, fixtures."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest

from app.auth.principal import WorkspaceScope
from app.core.config import Settings
from app.tools.base import ToolError, ToolInput, ToolItem, ToolStatus
from app.tools.web import WebSearchTool, parse_brave
from tests.tools.helpers import FakeResolver, make_context, mock_client

BRAVE_PAYLOAD: dict[str, Any] = {
    "type": "search",
    "query": {"original": "ai jobs india"},
    "web": {
        "type": "search",
        "results": [
            {
                "title": "AI and <strong>jobs</strong> in India",
                "url": "https://News.Example.com/2025/ai-jobs?utm_source=brave&id=4#comments",
                "description": (
                    "Hiring of <strong>freshers</strong> fell to 62,000 in FY2025 &amp; more."
                ),
                "page_age": "2025-08-19T06:00:00",
                "profile": {"name": "Example News", "url": "https://news.example.com"},
                "meta_url": {"hostname": "news.example.com"},
                "extra_snippets": ["Executives cited AI coding assistants.", "Third", "4", "5"],
            },
            {
                "title": "Duplicate after canonicalization",
                "url": "https://news.example.com/2025/ai-jobs?id=4",
                "description": "Same page with tracking removed.",
            },
            {
                "title": "No profile",
                "url": "https://stats.example.org/bulletin",
                "description": "Employment rose to 5.6 million.",
                "page_age": "not a date",
            },
            {"title": "FTP result", "url": "ftp://files.example.org/x", "description": "x"},
            {"title": "No snippet", "url": "https://empty.example.org/", "description": ""},
            {"title": "No URL", "description": "orphan"},
        ],
    },
}


def test_parse_brave() -> None:
    items = parse_brave(BRAVE_PAYLOAD)
    assert [i.url for i in items] == [
        "https://news.example.com/2025/ai-jobs?id=4",
        "https://stats.example.org/bulletin",
    ]
    first, second = items
    assert first.title == "AI and jobs in India"
    assert first.snippet == (
        "Hiring of freshers fell to 62,000 in FY2025 & more. … "
        "Executives cited AI coding assistants. … Third … 4"
    )
    assert first.publisher == "Example News"
    assert first.published_at == date(2025, 8, 19)
    assert first.source_kind == "web_page"
    assert first.evidence_type == "quotation"
    assert second.publisher == "stats.example.org"  # host when the profile is missing
    assert second.published_at is None


@pytest.mark.parametrize("payload", [{"web": {"results": "x"}}, [], {"web": 3}])
def test_invalid_brave_payload(payload: Any) -> None:
    with pytest.raises(ToolError) as caught:
        parse_brave(payload)
    assert caught.value.code == "upstream_invalid_response"


def test_empty_brave_payload() -> None:
    assert parse_brave({}) == []
    assert parse_brave({"web": {}}) == []


def test_availability(make_settings: Callable[..., Settings]) -> None:
    tool = WebSearchTool()
    assert not tool.available(make_settings(), deterministic=False)
    assert tool.available(make_settings(), deterministic=True)
    keyless = make_settings(web_search_provider="brave")
    assert not tool.available(keyless, deterministic=False)
    other = make_settings(web_search_provider="tavily", web_search_api_key="k")
    assert not tool.available(other, deterministic=False)
    brave = make_settings(web_search_provider=" Brave ", web_search_api_key="k")
    assert tool.available(brave, deterministic=False)


async def _run(
    handler: Callable[[httpx.Request], httpx.Response],
    resolver: FakeResolver,
    settings: Settings,
    scope: WorkspaceScope,
) -> list[ToolItem]:
    async with mock_client(handler, resolver) as client:
        return await WebSearchTool().run(
            ToolInput(query="AI jobs India", max_results=1),
            make_context(settings, scope, http=client),
        )


async def test_live_brave_request(
    resolver: FakeResolver, make_settings: Callable[..., Settings], scope: WorkspaceScope
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=BRAVE_PAYLOAD)

    settings = make_settings(web_search_provider="brave", web_search_api_key="brave-test-key")
    items = await _run(handler, resolver, settings, scope)
    assert len(items) == 1  # cut to max_results
    request = seen[0]
    assert request.method == "GET"
    assert request.url.host == "api.search.brave.com"
    assert request.url.path == "/res/v1/web/search"
    assert request.url.params["q"] == "AI jobs India"
    assert request.url.params["count"] == "1"
    assert request.headers["x-subscription-token"] == "brave-test-key"
    assert "brave-test-key" not in str(request.url)


@pytest.mark.parametrize(
    ("status", "code"),
    [(429, "rate_limited"), (401, "upstream_forbidden"), (422, "upstream_bad_request")],
)
async def test_brave_errors(
    resolver: FakeResolver,
    make_settings: Callable[..., Settings],
    scope: WorkspaceScope,
    status: int,
    code: str,
) -> None:
    settings = make_settings(web_search_provider="brave", web_search_api_key="k")
    with pytest.raises(ToolError) as caught:
        await _run(lambda request: httpx.Response(status), resolver, settings, scope)
    assert caught.value.code == code


async def test_brave_invalid_json(
    resolver: FakeResolver, make_settings: Callable[..., Settings], scope: WorkspaceScope
) -> None:
    settings = make_settings(web_search_provider="brave", web_search_api_key="k")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/json"}, content=b"{")

    with pytest.raises(ToolError) as caught:
        await _run(handler, resolver, settings, scope)
    assert caught.value.code == "upstream_invalid_response"


async def test_unconfigured_live_call_is_blocked(
    resolver: FakeResolver, settings: Settings, scope: WorkspaceScope
) -> None:
    with pytest.raises(ToolError) as caught:
        await _run(lambda request: httpx.Response(200), resolver, settings, scope)
    assert caught.value.code == "tool_not_configured"
    assert caught.value.status is ToolStatus.BLOCKED
    assert resolver.calls == []


async def test_deterministic_mode_uses_web_fixtures(
    resolver: FakeResolver, settings: Settings, scope: WorkspaceScope
) -> None:
    tool = WebSearchTool(resolver=resolver)
    context = make_context(settings, scope, deterministic=True)
    items = await tool.run(ToolInput(query="IT services jobs displaced 2024"), context)
    assert items
    assert all(i.fixture and i.source_kind == "web_page" for i in items)
    assert resolver.calls == []
