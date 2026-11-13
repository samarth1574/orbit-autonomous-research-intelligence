"""Provider test fixtures. Nothing here touches the network or needs API keys."""

from __future__ import annotations

import os

import pytest

from app.providers.retry import RetryPolicy
from tests.providers.helpers import MockAPI, RecordingSleep

# Settings read the environment; keep a developer's real provider config out.
_PROVIDER_ENV_PREFIXES = (
    "LLM_",
    "EMBEDDING_",
    "RERANKER_",
    "PLANNER_MODEL",
    "SYNTHESIS_MODEL",
    "VERIFICATION_MODEL",
    "STORAGE_DIR",
)


@pytest.fixture(autouse=True)
def _no_provider_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.upper().startswith(_PROVIDER_ENV_PREFIXES):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def sleep() -> RecordingSleep:
    return RecordingSleep()


@pytest.fixture
def policy(sleep: RecordingSleep) -> RetryPolicy:
    """Three retries, no real waiting, maximal (deterministic) jitter."""
    return RetryPolicy(max_retries=3, sleep=sleep, jitter=lambda: 1.0)


@pytest.fixture
def mock_api() -> MockAPI:
    return MockAPI()
