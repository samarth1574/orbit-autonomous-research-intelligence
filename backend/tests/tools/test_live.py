"""Live research-tool smoke tests: real DNS and HTTP. Opt-in only.

SKIPPED (never passed) unless `ORBIT_LIVE_TOOLS=1`. The Brave test also needs
`ORBIT_LIVE_BRAVE_API_KEY` (an ORBIT-specific name, so a key exported for other
tools never triggers billed calls).

Run with: `uv run pytest -m live tests/tools/test_live.py`.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import pytest

from app.auth.principal import WorkspaceScope
from app.core.config import Settings
from app.tools.academic import AcademicSearchTool
from app.tools.base import ToolInput
from app.tools.url_extract import UrlExtractTool
from app.tools.web import WebSearchTool
from tests.tools.helpers import make_context

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("ORBIT_LIVE_TOOLS") != "1", reason="set ORBIT_LIVE_TOOLS=1 to run"
    ),
]
BRAVE_KEY = os.environ.get("ORBIT_LIVE_BRAVE_API_KEY", "")


async def test_live_url_extract(settings: Settings, scope: WorkspaceScope) -> None:
    items = await UrlExtractTool().run(
        ToolInput(query="https://example.com/"), make_context(settings, scope)
    )
    assert items
    assert items[0].publisher == "example.com"


async def test_live_academic_search(settings: Settings, scope: WorkspaceScope) -> None:
    items = await AcademicSearchTool().run(
        ToolInput(query="large language models labor market", max_results=3),
        make_context(settings, scope),
    )
    assert items
    assert all(i.source_kind == "academic_paper" for i in items)


@pytest.mark.skipif(not BRAVE_KEY, reason="set ORBIT_LIVE_BRAVE_API_KEY to run")
async def test_live_brave_search(
    make_settings: Callable[..., Settings], scope: WorkspaceScope
) -> None:
    settings = make_settings(web_search_provider="brave", web_search_api_key=BRAVE_KEY)
    items = await WebSearchTool().run(
        ToolInput(query="artificial intelligence employment", max_results=3),
        make_context(settings, scope),
    )
    assert items
