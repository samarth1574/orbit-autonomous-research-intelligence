"""Model provider contracts (ADR 0004).

Research code depends only on these protocols. Provider SDKs are imported only
inside `app/providers/` adapter modules.

Three kinds of provider:

- `LLMProvider`: text and schema-validated structured output.
- `EmbeddingProvider`: dense vectors for retrieval.
- `Reranker`: reorders candidate passages for a query.

Deterministic mode (`LLM_PROVIDER=deterministic`) uses *no* LLM provider: the
role layer (`app/agents/`) switches to heuristic strategies and every artifact
records `generation_mode="deterministic"`. `ScriptedLLMProvider` (a test double
returning canned responses) exists only to test LLM-backed code paths.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class ModelRole(StrEnum):
    PLANNER = "planner"
    SYNTHESIS = "synthesis"
    VERIFICATION = "verification"


@dataclass(frozen=True)
class Capabilities:
    structured_output: bool
    tool_use: bool = False
    max_context_tokens: int | None = None


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens
        )


@dataclass(frozen=True)
class CompletionResult:
    text: str
    model: str
    usage: Usage = field(default_factory=Usage)
    truncated: bool = False  # generation stopped at `max_tokens` (or the context limit)


@dataclass(frozen=True)
class StructuredResult[ModelT: BaseModel]:
    value: ModelT
    model: str
    usage: Usage = field(default_factory=Usage)
    repaired: bool = False  # True if a single bounded repair attempt was needed


@dataclass(frozen=True)
class RerankResult:
    index: int  # position in the input sequence
    score: float


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    capabilities: Capabilities

    async def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        model: str,
        max_tokens: int,
        temperature: float = 0.0,
    ) -> CompletionResult: ...

    async def complete_structured(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        schema: type[T],
        model: str,
        max_tokens: int,
        temperature: float = 0.0,
    ) -> StructuredResult[T]:
        """Return an instance of `schema` validated by pydantic.

        Implementations make at most one repair attempt when the first response
        fails validation, then raise `StructuredOutputError`.
        """
        ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    name: str
    model: str
    dimensions: int

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


@runtime_checkable
class Reranker(Protocol):
    name: str

    async def rerank(
        self, query: str, documents: Sequence[str], top_k: int
    ) -> list[RerankResult]: ...


# --- Errors ------------------------------------------------------------------------
# Messages must be safe to log: never include API keys, request bodies or raw
# provider responses.


class ProviderError(Exception):
    """Base class for provider failures."""

    retryable: bool = False


class ProviderNotConfiguredError(ProviderError):
    """Required configuration (key, model, base URL, optional extra) is missing."""


class ProviderAuthError(ProviderError):
    """Credentials were rejected."""


class ProviderRateLimitError(ProviderError):
    retryable = True


class ProviderUnavailableError(ProviderError):
    """Timeouts, connection failures and 5xx responses."""

    retryable = True


class ProviderResponseError(ProviderError):
    """The provider answered with something unusable (e.g. refusal, empty output)."""


class StructuredOutputError(ProviderError):
    """Output did not validate against the schema even after one repair attempt."""
