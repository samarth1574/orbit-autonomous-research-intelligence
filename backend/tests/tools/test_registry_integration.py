"""The network tools through `ToolRegistry.execute` (the single validated path)."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Callable

import httpx
import pytest

from app.auth.principal import WorkspaceScope
from app.core.config import Settings
from app.tools.base import (
    Tool,
    ToolCapability,
    ToolContext,
    ToolInput,
    ToolItem,
    ToolSpec,
    ToolStatus,
)
from app.tools.defaults import network_tools
from app.tools.registry import ToolRegistry
from app.tools.url_extract import UrlExtractTool
from tests.tools.helpers import FakeResolver, make_context, mock_client


def test_network_tools_satisfy_the_protocol(settings: Settings) -> None:
    tools = network_tools(settings)
    assert [t.spec.name for t in tools] == ["url_extract", "academic_search", "web_search"]
    for tool in tools:
        assert isinstance(tool, Tool)
        assert tool.spec.network_access
        assert tool.spec.timeout_seconds <= 20
    assert {t.spec.capability for t in tools} == {
        ToolCapability.URL_FETCH,
        ToolCapability.ACADEMIC_SEARCH,
        ToolCapability.WEB_SEARCH,
    }


def test_availability_by_mode(make_settings: Callable[..., Settings]) -> None:
    registry = ToolRegistry(network_tools(make_settings()))

    def names(settings: Settings, deterministic: bool) -> list[str]:
        return [s.name for s in registry.available(settings, deterministic=deterministic)]

    assert names(make_settings(), True) == ["academic_search", "url_extract", "web_search"]
    assert names(make_settings(), False) == ["academic_search", "url_extract"]
    brave = make_settings(web_search_provider="brave", web_search_api_key="k")
    assert names(brave, False) == ["academic_search", "url_extract", "web_search"]
    no_academic = make_settings(academic_search_enabled=False)
    assert names(no_academic, True) == ["url_extract", "web_search"]


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"query": ""},
        {"query": "x" * 301},
        {"query": "ai", "max_results": 0},
        {"query": "ai", "max_results": 21},
        {"query": ["not", "a", "string"]},
    ],
)
async def test_invalid_input_is_blocked(
    settings: Settings, scope: WorkspaceScope, raw: dict[str, object]
) -> None:
    registry = ToolRegistry(network_tools(settings))
    outcome = await registry.execute(
        "web_search", raw, make_context(settings, scope, deterministic=True)
    )
    assert outcome.status is ToolStatus.BLOCKED
    assert outcome.error_code == "invalid_tool_input"
    assert outcome.items == []


async def test_deterministic_search_through_registry(
    settings: Settings, scope: WorkspaceScope
) -> None:
    registry = ToolRegistry(network_tools(settings))
    context = make_context(settings, scope, deterministic=True)
    raw: dict[str, object] = {"query": "AI employment India IT manufacturing", "max_results": 20}
    first = await registry.execute("academic_search", raw, context)
    second = await registry.execute("academic_search", raw, context)
    assert first.status is ToolStatus.OK
    assert len(first.items) == 8  # every academic fixture matches; spec allows up to 10
    assert [i.rank for i in first.items] == list(range(1, 9))
    assert [i.model_dump() for i in first.items] == [i.model_dump() for i in second.items]
    assert all(i.fixture for i in first.items)


async def test_ssrf_through_registry(
    settings: Settings, scope: WorkspaceScope, resolver: FakeResolver
) -> None:
    registry = ToolRegistry(network_tools(settings, resolver=resolver))
    async with mock_client(lambda request: httpx.Response(200), resolver) as client:
        context = make_context(settings, scope, http=client)
        for url in ("http://169.254.169.254/latest/meta-data/", "http://internal.example.org/"):
            outcome = await registry.execute("url_extract", {"query": url}, context)
            assert outcome.status is ToolStatus.BLOCKED
            assert outcome.error_code == "ssrf_blocked"


async def test_timeout_through_registry(
    settings: Settings, scope: WorkspaceScope, resolver: FakeResolver
) -> None:
    tool = UrlExtractTool(resolver=resolver)
    tool.spec = dataclasses.replace(tool.spec, timeout_seconds=0.05)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    async with mock_client(slow, resolver) as client:
        outcome = await ToolRegistry([tool]).execute(
            "url_extract",
            {"query": "https://public.example.org/slow"},
            make_context(settings, scope, http=client),
        )
    assert outcome.status is ToolStatus.TIMEOUT
    assert outcome.error_code == "timeout"


async def test_upstream_errors_through_registry(
    make_settings: Callable[..., Settings], scope: WorkspaceScope, resolver: FakeResolver
) -> None:
    settings = make_settings(web_search_provider="brave", web_search_api_key="k")
    registry = ToolRegistry(network_tools(settings, resolver=resolver))
    async with mock_client(lambda request: httpx.Response(429), resolver) as client:
        outcome = await registry.execute(
            "web_search", {"query": "ai jobs"}, make_context(settings, scope, http=client)
        )
    assert outcome.status is ToolStatus.ERROR
    assert outcome.error_code == "rate_limited"


async def test_unconfigured_web_search_is_unavailable(
    settings: Settings, scope: WorkspaceScope
) -> None:
    registry = ToolRegistry(network_tools(settings))
    outcome = await registry.execute("web_search", {"query": "ai"}, make_context(settings, scope))
    assert outcome.status is ToolStatus.BLOCKED
    assert outcome.error_code == "tool_unavailable"


class _SloppyTool:
    """Returns one valid item, one that fails ToolItem validation, then raises if asked."""

    spec = ToolSpec(
        name="sloppy",
        version="0",
        description="test double",
        capability=ToolCapability.WEB_SEARCH,
        network_access=False,
    )

    def __init__(self, *, explode: bool = False) -> None:
        self.explode = explode

    def available(self, settings: Settings, *, deterministic: bool) -> bool:
        return True

    async def run(self, call: ToolInput, context: ToolContext) -> list[ToolItem]:
        if self.explode:
            raise RuntimeError("adapter bug")
        good = ToolItem(
            title="Valid",
            snippet="A valid snippet.",
            source_kind="web_page",
            evidence_type="quotation",
            url="https://public.example.org/valid",
        )
        bad = ToolItem.model_construct(
            title="", snippet="", source_kind="web_page", evidence_type="quotation"
        )
        return [bad, good]


async def test_output_validation_drops_invalid_items(
    settings: Settings, scope: WorkspaceScope
) -> None:
    outcome = await ToolRegistry([_SloppyTool()]).execute(
        "sloppy", {"query": "x"}, make_context(settings, scope)
    )
    assert outcome.status is ToolStatus.OK
    assert [(i.title, i.rank) for i in outcome.items] == [("Valid", 2)]
    assert outcome.rejected == [{"rank": 1, "reason": "schema_invalid"}]


async def test_unexpected_exception_is_contained(settings: Settings, scope: WorkspaceScope) -> None:
    outcome = await ToolRegistry([_SloppyTool(explode=True)]).execute(
        "sloppy", {"query": "x"}, make_context(settings, scope)
    )
    assert outcome.status is ToolStatus.ERROR
    assert outcome.error_code == "tool_failed"
