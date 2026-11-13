"""Live provider smoke tests: real network calls that cost money. Opt-in only.

Each test is SKIPPED (never passed) unless its dedicated variable is set.
ORBIT-specific names are used on purpose, so an `ANTHROPIC_API_KEY` /
`OPENAI_API_KEY` that happens to be exported in a shell never triggers billed
calls:

- `ORBIT_LIVE_ANTHROPIC_API_KEY` (+ optional `ORBIT_LIVE_ANTHROPIC_MODEL`,
  default `claude-opus-5-5`)
- `ORBIT_LIVE_OPENAI_API_KEY` + `ORBIT_LIVE_OPENAI_MODEL` (chat tests) /
  optional `ORBIT_LIVE_OPENAI_EMBEDDING_MODEL` (default `text-embedding-3-small`)

Run with: `uv run pytest -m live tests/providers/test_live.py`.
"""

from __future__ import annotations

import os

import pytest
from pydantic import BaseModel

from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import LLMProvider, Message
from app.providers.embeddings import OpenAIEmbedding
from app.providers.openai_provider import OpenAIProvider
from app.providers.retry import RetryPolicy

pytestmark = pytest.mark.live

ANTHROPIC_KEY = os.environ.get("ORBIT_LIVE_ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ORBIT_LIVE_ANTHROPIC_MODEL", "claude-opus-5-5")
OPENAI_KEY = os.environ.get("ORBIT_LIVE_OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("ORBIT_LIVE_OPENAI_MODEL", "")
OPENAI_EMBEDDING_MODEL = os.environ.get(
    "ORBIT_LIVE_OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"
)

needs_anthropic = pytest.mark.skipif(
    not ANTHROPIC_KEY, reason="set ORBIT_LIVE_ANTHROPIC_API_KEY to run live Anthropic tests"
)
needs_openai_chat = pytest.mark.skipif(
    not (OPENAI_KEY and OPENAI_MODEL),
    reason="set ORBIT_LIVE_OPENAI_API_KEY and ORBIT_LIVE_OPENAI_MODEL to run live OpenAI tests",
)
needs_openai = pytest.mark.skipif(
    not OPENAI_KEY, reason="set ORBIT_LIVE_OPENAI_API_KEY to run live OpenAI embedding tests"
)

POLICY = RetryPolicy(max_retries=2)
QUESTION = [Message("user", "Name the chemical element with atomic number 2.")]


class Element(BaseModel):
    name: str
    symbol: str
    atomic_number: int


async def _check(provider: LLMProvider, model: str) -> None:
    text = await provider.complete(
        system="Answer in one word.", messages=QUESTION, model=model, max_tokens=4000
    )
    assert "helium" in text.text.lower()
    assert text.usage.input_tokens > 0
    assert text.usage.output_tokens > 0

    structured = await provider.complete_structured(
        system="You return facts about chemical elements.",
        messages=QUESTION,
        schema=Element,
        model=model,
        max_tokens=4000,
    )
    assert structured.value.symbol == "He"
    assert structured.value.atomic_number == 2


@needs_anthropic
async def test_anthropic_live() -> None:
    provider = AnthropicProvider(api_key=ANTHROPIC_KEY, timeout_seconds=120, retry_policy=POLICY)
    try:
        await _check(provider, ANTHROPIC_MODEL)
    finally:
        await provider.aclose()


@needs_openai_chat
async def test_openai_live() -> None:
    provider = OpenAIProvider(api_key=OPENAI_KEY, timeout_seconds=120, retry_policy=POLICY)
    try:
        await _check(provider, OPENAI_MODEL)
    finally:
        await provider.aclose()


@needs_openai
async def test_openai_embeddings_live() -> None:
    provider = OpenAIEmbedding(
        api_key=OPENAI_KEY, model=OPENAI_EMBEDDING_MODEL, dimensions=384, retry_policy=POLICY
    )
    try:
        vectors = await provider.embed_documents(["helium", "noble gas"])
        assert [len(v) for v in vectors] == [384, 384]
    finally:
        await provider.aclose()
