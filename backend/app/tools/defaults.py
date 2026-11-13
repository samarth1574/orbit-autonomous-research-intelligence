"""Factory for the network research tools (url_extract, academic_search, web_search).

Each tool picks its adapter at call time: fixtures when
`ToolContext.deterministic` is true, otherwise the live adapter through the
SSRF-guarded client (`ToolContext.http` if it is a `GuardedAsyncClient`, else a
client opened for the call). Availability is decided per call from
`ToolContext.settings`, so `settings` here only documents the configuration
the registry is built for. Knowledge-base tools are registered separately.
"""

from __future__ import annotations

from app.core.config import Settings
from app.tools.academic import AcademicSearchTool
from app.tools.base import Tool
from app.tools.fixtures import FixtureCorpus
from app.tools.http import Resolver
from app.tools.url_extract import UrlExtractTool
from app.tools.web import WebSearchTool


def network_tools(
    settings: Settings,
    *,
    resolver: Resolver | None = None,
    corpus: FixtureCorpus | None = None,
) -> list[Tool]:
    """The network tools; `resolver`/`corpus` override DNS and fixtures (tests)."""
    del settings  # availability is evaluated per call from ToolContext.settings
    return [
        UrlExtractTool(resolver=resolver, corpus=corpus),
        AcademicSearchTool(resolver=resolver, corpus=corpus),
        WebSearchTool(resolver=resolver, corpus=corpus),
    ]
