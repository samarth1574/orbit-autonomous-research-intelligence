"""OpenAI and OpenAI-compatible adapters built on the official `openai` SDK.

Both use the Chat Completions API, the surface OpenAI-compatible servers
(vLLM, NVIDIA NIM, ...) implement. SDK-internal retries are disabled
(`max_retries=0`); `app.providers.retry` is the only retry policy.

`OpenAIProvider` (api.openai.com)
    Structured output uses the SDK's strict JSON-schema mode:
    `response_format = openai.lib._parsing.type_to_response_format_param(schema)`,
    the exact `{"type": "json_schema", "json_schema": {..., "strict": true}}`
    payload `chat.completions.parse()` sends (built with the SDK's strict-schema
    transformer). The response is validated here with pydantic rather than by
    `parse()`, because `parse()` raises on invalid output without returning the
    completion, and the single repair turn needs the failed text and usage.
    Token limits are sent as `max_completion_tokens`; `temperature` is omitted
    for reasoning-model families that reject non-default sampling (`o1`, `o3`,
    `o4`, `gpt-5*`).

`OpenAICompatibleProvider` (any base URL)
    Requires `LLM_BASE_URL`. Native JSON-schema `response_format` is used only
    when `supports_json_schema=True` (verify per service first, ADR 0004);
    otherwise the schema is put in the system prompt, the JSON is extracted
    from the reply and validated, with the same single repair attempt. Token
    limits are sent as the widely supported `max_tokens`.

Refusals (`message.refusal`) and content-filter stops raise
`ProviderResponseError`; `finish_reason == "length"` marks output truncated.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import httpx2
from openai import AsyncOpenAI, Omit, omit
from openai.lib._parsing import type_to_response_format_param
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
    completion_create_params,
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
)
from app.providers.structured import RawAttempt, generate_structured, with_json_instruction

OPENAI_BASE_URL = "https://api.openai.com/v1"

_NO_SAMPLING_PREFIXES = ("o1", "o3", "o4", "gpt-5")

ResponseFormat = completion_create_params.ResponseFormat


def openai_accepts_temperature(model: str) -> bool:
    """False for OpenAI reasoning-model families that reject a custom temperature."""
    return not model.startswith(_NO_SAMPLING_PREFIXES)


def _always(_: str) -> bool:
    return True


def _to_params(system: str, messages: Sequence[Message]) -> list[ChatCompletionMessageParam]:
    params: list[ChatCompletionMessageParam] = []
    if system:
        params.append(ChatCompletionSystemMessageParam(role="system", content=system))
    for message in messages:
        if message.role == "user":
            params.append(ChatCompletionUserMessageParam(role="user", content=message.content))
        else:
            params.append(
                ChatCompletionAssistantMessageParam(role="assistant", content=message.content)
            )
    return params


class _ChatCompletionsProvider:
    """Shared Chat Completions implementation; use one of the subclasses."""

    def __init__(
        self,
        *,
        name: str,
        api_key: str,
        base_url: str,
        timeout_seconds: float,
        retry_policy: RetryPolicy | None,
        native_json_schema: bool,
        use_max_completion_tokens: bool,
        accepts_temperature: Callable[[str], bool],
        http_client: httpx2.AsyncClient | None,
    ) -> None:
        if not api_key:
            raise ProviderNotConfiguredError(f"{name}: an API key is required")
        self.name = name
        self.capabilities = Capabilities(structured_output=native_json_schema)
        self._native_json_schema = native_json_schema
        self._use_max_completion_tokens = use_max_completion_tokens
        self._accepts_temperature = accepts_temperature
        self._retry = retry_policy or RetryPolicy()
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_seconds,
            max_retries=0,
            http_client=http_client,
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        model: str,
        max_tokens: int,
        temperature: float = 0.0,
    ) -> CompletionResult:
        attempt = await self._attempt(
            system=system,
            messages=messages,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            response_format=None,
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
        temperature: float = 0.0,
    ) -> StructuredResult[ModelT]:
        response_format: ResponseFormat | None
        if self._native_json_schema:
            built = type_to_response_format_param(schema)
            response_format = None if isinstance(built, Omit) else built
            prompt = system
        else:
            response_format = None
            prompt = with_json_instruction(system, schema)

        async def attempt(conversation: Sequence[Message]) -> RawAttempt:
            return await self._attempt(
                system=prompt,
                messages=conversation,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                response_format=response_format,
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
        temperature: float,
        response_format: ResponseFormat | None,
    ) -> RawAttempt:
        params = _to_params(system, messages)
        send_temperature = self._accepts_temperature(model)

        async def send() -> ChatCompletion:
            try:
                return await self._client.chat.completions.create(
                    model=model,
                    messages=params,
                    max_completion_tokens=max_tokens if self._use_max_completion_tokens else omit,
                    max_tokens=omit if self._use_max_completion_tokens else max_tokens,
                    temperature=temperature if send_temperature else omit,
                    response_format=response_format if response_format is not None else omit,
                )
            except SDK_EXCEPTIONS as exc:
                mapped = map_provider_exception(self.name, exc)
                if mapped is None:
                    raise
                raise mapped from None

        completion = await call_with_retries(
            send, self._retry, description=f"{self.name} chat.completions.create"
        )
        return self._to_attempt(completion, requested_model=model)

    def _to_attempt(self, completion: ChatCompletion, *, requested_model: str) -> RawAttempt:
        if not completion.choices:
            raise ProviderResponseError(f"{self.name}: the response contained no choices")
        choice = completion.choices[0]
        if choice.message.refusal:
            raise ProviderResponseError(f"{self.name}: the model declined the request")
        if choice.finish_reason == "content_filter":
            raise ProviderResponseError(f"{self.name}: the output was blocked by a content filter")
        usage = (
            Usage(
                input_tokens=completion.usage.prompt_tokens,
                output_tokens=completion.usage.completion_tokens,
            )
            if completion.usage is not None
            else Usage()
        )
        return RawAttempt(
            text=choice.message.content or "",
            model=completion.model or requested_model,
            usage=usage,
            truncated=choice.finish_reason == "length",
        )


class OpenAIProvider(_ChatCompletionsProvider):
    """`LLMProvider` for the official OpenAI API."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        retry_policy: RetryPolicy | None = None,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            name="openai",
            api_key=api_key,
            base_url=base_url or OPENAI_BASE_URL,
            timeout_seconds=timeout_seconds,
            retry_policy=retry_policy,
            native_json_schema=True,
            use_max_completion_tokens=True,
            accepts_temperature=openai_accepts_temperature,
            http_client=http_client,
        )


class OpenAICompatibleProvider(_ChatCompletionsProvider):
    """`LLMProvider` for an OpenAI-compatible endpoint at `base_url`."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        supports_json_schema: bool = False,
        timeout_seconds: float = 60.0,
        retry_policy: RetryPolicy | None = None,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        if not base_url:
            raise ProviderNotConfiguredError("openai_compatible: a base URL is required")
        super().__init__(
            name="openai_compatible",
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            retry_policy=retry_policy,
            native_json_schema=supports_json_schema,
            use_max_completion_tokens=False,
            accepts_temperature=_always,
            http_client=http_client,
        )
