"""Tool test fixtures. Nothing here touches the network or needs API keys."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable

import pytest

from app.auth.principal import WorkspaceScope
from app.core.config import Settings
from tests.tools.helpers import FakeResolver

_TOOL_ENV_PREFIXES = ("WEB_SEARCH_", "SEMANTIC_SCHOLAR_", "ACADEMIC_SEARCH_")


@pytest.fixture(autouse=True)
def _no_tool_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's real search keys out of every tool test."""
    for name in list(os.environ):
        if name.upper().startswith(_TOOL_ENV_PREFIXES):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def resolver() -> FakeResolver:
    return FakeResolver()


@pytest.fixture
def scope() -> WorkspaceScope:
    return WorkspaceScope(workspace_id=uuid.uuid4(), user_id=uuid.uuid4())


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()
