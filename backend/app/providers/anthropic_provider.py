"""Anthropic (Claude) adapter built on the official `anthropic` SDK (Messages API).

Request policy
--------------
- One non-streaming `messages.create` call per attempt, with the client
  timeout set from `LLM_TIMEOUT_SECONDS` and SDK-internal retries disabled
  (`max_retries=0`): `app.providers.retry` is the only retry policy.
- The call goes through `client.beta.messages` so that the server-side
  refusal fallback can be enabled: for the models in
  `REFUSAL_FALLBACK_MODELS` the request carries beta
  `server-side-fallback-2026-07-01` with `fallbacks="default"`, which re-runs
  a safety-classifier decline on the model Anthropic recommends for that
  refusal category inside the same call. Benign research topics can trip
  those classifiers, so this is on by default (`refusal_fallback=False`
  turns it off). For other models the same endpoint is called without betas,
  which is the plain Messages API. `CompletionResult.model` /
  `StructuredResult.model` report the model that actually answered.
- `temperature` is accepted for interface compatibility and **ignored**:
  `anthropic>=2` sends API version 2026-10-21, which rejects `temperature`,
  `top_p` and `top_k` on every model. Response depth is steered with
  `output_config.effort` instead ("high" by default, sent only to models that
  accept the parameter).
- `thinking` is not sent. Claude Opus 5.5 always runs adaptive thinking (it
  cannot be disabled) and thinking tokens count against `max_tokens`, so
  callers should budget generously (about 16k tokens is the recommended
  non-streaming default).

Structured output
-----------------
`complete_structured` uses Anthropic's JSON outputs: `output_config.format =
{"type": "json_schema", "schema": anthropic.transform_schema(schema)}`. That is
exactly the request `client.messages.parse()` builds (the SDK helper strips
constraints the API does not support), but validation happens here with
pydantic instead of inside `parse()`, because `parse()` raises on invalid
output without returning the response, and the bounded repair turn needs the
failed text and its token usage. See `app.providers.structured`.

Refusals (`stop_reason == "refusal"`, after any fallback) raise
`ProviderResponseError` and are never "repaired".
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal, Protocol

import httpx2
from anthropic import AsyncAnthropic, omit, transform_schema
from anthropic.types.anthropic_beta_param import AnthropicBetaParam
from anthropic.types.beta import (
    BetaAssistantMessageParam,
    BetaMessage,
    BetaMessageParam,
    BetaOutputConfigParam,
    BetaTextBlock,
    BetaUsage,
    BetaUserMessageParam,
)
from pydantic import BaseModel

from app.providers.base import (
    Capabilities,
    CompletionResult,
    Message,
    ProviderNotConfiguredError,
    ProviderResponseError,
    StructuredResult,
    Usage,
)
from app.providers.retry import (
    SDK_EXCEPTIONS,
    RetryPolicy,
    call_with_retries,
    map_provider_exception,
    safe_code,
)
from app.providers.structured import RawAttempt, generate_structured, with_json_instruction

DEFAULT_BASE_URL = "https://api.anthropic.com"

Effort = Literal["low", "medium", "high", "xhigh", "max"]
DEFAULT_EFFORT: Effort = "high"

# Model families that accept `output_config.effort`. Older models (Sonnet 4.5,
# Haiku 4.5, ...) reject it, so it is simply not sent to them.
_EFFORT_MODEL_PREFIXES = (
    "claude-fable-5",
    "claude-mythos-5",
    "claude-opus-5",
    "claude-sonnet-5",
    "claude-haiku-5",
    "claude-opus-4-8",
    "claude-opus-4-7",
    "claude-opus-4-6",
    "claude-sonnet-4-6",
)

# Models for which the server-side refusal fallback is recommended and accepted.
REFUSAL_FALLBACK_MODELS = frozenset(
    {
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
    }
)
REFUSAL_FALLBACK_BETA: AnthropicBetaParam = "server-side-fallback-2026-07-01"

_TRUNCATING_STOP_REASONS = frozenset({"max_tokens", "model_context_window_exceeded"})


def supports_effort(model: str) -> bool:
    return model.startswith(_EFFORT_MODEL_PREFIXES)


class _TokenCounts(Protocol):
    @property
    def input_tokens(self) -> int: ...
    @property
    def output_tokens(self) -> int: ...
    @property
    def cache_creation_input_tokens(self) -> int | None: ...
    @property
    def cache_read_input_tokens(self) -> int | None: ...


def _usage_of(counts: _TokenCounts) -> Usage:
    # Input includes prompt-cache writes and reads so the total reflects every
    # input token the model processed.
    input_tokens = (
        counts.input_tokens
        + (counts.cache_creation_input_tokens or 0)
        + (counts.cache_read_input_tokens or 0)
    )
    return Usage(input_tokens=input_tokens, output_tokens=counts.output_tokens)


def usage_from_response(usage: BetaUsage) -> Usage:
    """Total usage of a response.

    With fallbacks, top-level `usage` covers only the attempt that produced the
    returned message; `usage.iterations` is the per-attempt record, so it is
    summed when present.
    """
    if usage.iterations:
        total = Usage()
        for iteration in usage.iterations:
            total = total + _usage_of(iteration)
        return total
    return _usage_of(usage)


def _to_params(messages: Sequence[Message]) -> list[BetaMessageParam]:
    params: list[BetaMessageParam] = []
    for message in messages:
        if message.role == "user":
            params.append(BetaUserMessageParam(role="user", content=message.content))
        else:
            params.append(BetaAssistantMessageParam(role="assistant", content=message.content))
    return params


class AnthropicProvider:
    """`LLMProvider` for Claude models. Construct via `registry.build_llm_provider`."""

    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        retry_policy: RetryPolicy | None = None,
        effort: Effort | None = DEFAULT_EFFORT,
        refusal_fallback: bool = True,
        native_structured_output: bool = True,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise ProviderNotConfiguredError("anthropic: an API key is required")
        # base_url is always explicit so ambient ANTHROPIC_* variables cannot
        # redirect traffic; credentials are explicit so the SDK never falls back
        # to environment variables or on-disk profiles.
        self._client = AsyncAnthropic(
            api_key=api_key,
            base_url=base_url or DEFAULT_BASE_URL,
            timeout=timeout_seconds,
            max_retries=0,
            http_client=http_client,
        )
        self._retry = retry_policy or RetryPolicy()
        self._effort = effort
        self._refusal_fallback = refusal_fallback
        self._native_structured_output = native_structured_output
        self.capabilities = Capabilities(structured_output=native_structured_output)

    async def aclose(self) -> None:
        await self._client.close()

    async def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        model: str,
        max_tokens: int,
        temperature: float = 0.0,  # ignored; see module docstring
    ) -> CompletionResult:
        attempt = await self._attempt(
            system=system, messages=messages, model=model, max_tokens=max_tokens, json_schema=None
        )
        if not attempt.text.strip():
            if attempt.truncated:
                raise ProviderResponseError(
                    f"{self.name}: the output token budget was exhausted before any text "
                    "was produced (raise max_tokens)"
                )
            raise ProviderResponseError(f"{self.name}: the model returned no text")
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
        temperature: float = 0.0,  # ignored; see module docstring
    ) -> StructuredResult[ModelT]:
        if self._native_structured_output:
            json_schema: dict[str, Any] | None = transform_schema(schema)
            prompt = system
        else:
            json_schema = None
            prompt = with_json_instruction(system, schema)

        async def attempt(conversation: Sequence[Message]) -> RawAttempt:
            return await self._attempt(
                system=prompt,
                messages=conversation,
                model=model,
                max_tokens=max_tokens,
                json_schema=json_schema,
            )

        return await generate_structured(
            provider=self.name, schema=schema, messages=messages, attempt=attempt
        )

    async def _attempt(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        model: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> RawAttempt:
        params = _to_params(messages)
        output_config: BetaOutputConfigParam = {}
        if self._effort is not None and supports_effort(model):
            output_config["effort"] = self._effort
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        use_fallback = self._refusal_fallback and model in REFUSAL_FALLBACK_MODELS

        async def send() -> BetaMessage:
            try:
                return await self._client.beta.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    messages=params,
                    system=system if system else omit,
                    output_config=output_config if output_config else omit,
                    betas=[REFUSAL_FALLBACK_BETA] if use_fallback else omit,
                    fallbacks="default" if use_fallback else omit,
                )
            except SDK_EXCEPTIONS as exc:
                mapped = map_provider_exception(self.name, exc)
                if mapped is None:
                    raise
                raise mapped from None

        response = await call_with_retries(
            send, self._retry, description=f"{self.name} messages.create"
        )
        return self._to_attempt(response)

    def _to_attempt(self, response: BetaMessage) -> RawAttempt:
        if response.stop_reason == "refusal":
            category = safe_code(response.stop_details.category if response.stop_details else None)
            detail = f" (category: {category})" if category else ""
            raise ProviderResponseError(
                f"{self.name}: model {safe_code(response.model) or '<unknown>'} declined the "
                f"request{detail}"
            )
        text = "".join(block.text for block in response.content if isinstance(block, BetaTextBlock))
        return RawAttempt(
            text=text,
            model=response.model,
            usage=usage_from_response(response.usage),
            truncated=response.stop_reason in _TRUNCATING_STOP_REASONS,
        )
