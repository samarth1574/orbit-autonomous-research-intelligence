"""`ScriptedLLMProvider`: a test double for code paths that need an LLM.

It is **not** a runtime provider: deterministic mode uses no LLM at all (see
`base.py`). It exists so later phases can unit-test LLM-backed research roles
without network access.

Behaviour:

- Configured with a queue of script items consumed strictly in order, one per
  model round trip: `str` (raw model text), `dict` / pydantic instance
  (serialised to JSON text), an exception instance or class (raised), or a
  `ScriptedResponse` to also control usage, reported model and truncation.
- `complete_structured` runs the same validate / repair-once / fail protocol
  as the live adapters (`app.providers.structured`), so a script of
  `["not json", {...valid...}]` exercises the repair path and two invalid
  items produce `StructuredOutputError`. The repair round trip consumes the
  next item.
- Every round trip is recorded in `calls` (including the repair conversation).
- Running out of items raises `ScriptExhaustedError`, an `AssertionError`
  subclass, so code under test cannot swallow it as a provider failure.
"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

from app.providers.base import (
    Capabilities,
    CompletionResult,
    Message,
    StructuredResult,
    Usage,
)
from app.providers.structured import RawAttempt, generate_structured

ScriptContent = str | Mapping[str, Any] | BaseModel


@dataclass(frozen=True)
class ScriptedResponse:
    content: ScriptContent
    usage: Usage = field(default_factory=Usage)
    model: str | None = None  # defaults to the requested model
    truncated: bool = False


ScriptItem = ScriptContent | ScriptedResponse | BaseException | type[BaseException]


@dataclass(frozen=True)
class ScriptedCall:
    method: Literal["complete", "complete_structured"]
    system: str
    messages: tuple[Message, ...]
    model: str
    max_tokens: int
    temperature: float
    schema: type[BaseModel] | None = None
    repair: bool = False  # True for the bounded repair round trip


class ScriptExhaustedError(AssertionError):
    """The code under test made more model calls than the script provides."""


def _render(content: ScriptContent) -> str:
    if isinstance(content, BaseModel):
        return content.model_dump_json()
    if isinstance(content, Mapping):
        return json.dumps(dict(content))
    return content


class ScriptedLLMProvider:
    """Queue-driven `LLMProvider` test double; see the module docstring."""

    def __init__(
        self,
        responses: Iterable[ScriptItem] = (),
        *,
        name: str = "scripted",
        capabilities: Capabilities | None = None,
    ) -> None:
        self.name = name
        self.capabilities = capabilities or Capabilities(structured_output=True)
        self._queue: deque[ScriptItem] = deque(responses)
        self.calls: list[ScriptedCall] = []

    def queue(self, *items: ScriptItem) -> None:
        self._queue.extend(items)

    @property
    def remaining(self) -> int:
        return len(self._queue)

    def assert_exhausted(self) -> None:
        if self._queue:
            raise AssertionError(f"{len(self._queue)} scripted response(s) were not consumed")

    def _next(self, call: ScriptedCall) -> RawAttempt:
        self.calls.append(call)
        if not self._queue:
            raise ScriptExhaustedError(
                f"no scripted response left for call #{len(self.calls)} ({call.method})"
            )
        item = self._queue.popleft()
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, type):
            raise item()
        response = item if isinstance(item, ScriptedResponse) else ScriptedResponse(item)
        return RawAttempt(
            text=_render(response.content),
            model=response.model or call.model,
            usage=response.usage,
            truncated=response.truncated,
        )

    async def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        model: str,
        max_tokens: int,
        temperature: float = 0.0,
    ) -> CompletionResult:
        attempt = self._next(
            ScriptedCall(
                method="complete",
                system=system,
                messages=tuple(messages),
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        )
        return CompletionResult(
            text=attempt.text, model=attempt.model, usage=attempt.usage, truncated=attempt.truncated
        )

    async def complete_structured[ModelT: BaseModel](
        self,
        *,
        system: str,
        messages: Sequence[Message],
        schema: type[ModelT],
        model: str,
        max_tokens: int,
        temperature: float = 0.0,
    ) -> StructuredResult[ModelT]:
        round_trips = 0

        async def attempt(conversation: Sequence[Message]) -> RawAttempt:
            nonlocal round_trips
            round_trips += 1
            return self._next(
                ScriptedCall(
                    method="complete_structured",
                    system=system,
                    messages=tuple(conversation),
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    schema=schema,
                    repair=round_trips > 1,
                )
            )

        return await generate_structured(
            provider=self.name, schema=schema, messages=messages, attempt=attempt
        )
