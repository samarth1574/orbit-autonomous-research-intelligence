"""OpenAI / OpenAI-compatible adapters against a mocked API (real SDK, no network)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from app.providers.base import (
    LLMProvider,
    Message,
    ProviderAuthError,
    ProviderNotConfiguredError,
    ProviderResponseError,
    ProviderUnavailableError,
    StructuredOutputError,
    Usage,
)
from app.providers.openai_provider import (
    OpenAICompatibleProvider,
    OpenAIProvider,
    openai_accepts_temperature,
)
from app.providers.retry import RetryPolicy
from tests.providers.helpers import (
    BODY_MARKER,
    FAKE_OPENAI_KEY,
    MockAPI,
    RecordingSleep,
    chat_completion,
    openai_error,
)

USER = [Message("user", "Summarise the evidence.")]


class Finding(BaseModel):
    claim: str
    confidence: float


VALID = '{"claim": "Perovskites degrade under humidity.", "confidence": 0.8}'


def openai_provider(mock_api: MockAPI, policy: RetryPolicy) -> OpenAIProvider:
    return OpenAIProvider(
        api_key=FAKE_OPENAI_KEY, retry_policy=policy, http_client=mock_api.client()
    )


def compatible_provider(
    mock_api: MockAPI, policy: RetryPolicy, *, json_schema: bool = False
) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        api_key=FAKE_OPENAI_KEY,
        base_url="https://nim.example.test/v1",
        supports_json_schema=json_schema,
        retry_policy=policy,
        http_client=mock_api.client(),
    )


async def test_complete_builds_chat_request(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(chat_completion("Done.", model="gpt-4.1-2025"))
    result = await openai_provider(mock_api, policy).complete(
        system="You summarise.", messages=USER, model="gpt-4.1", max_tokens=300, temperature=0.2
    )
    assert result.text == "Done."
    assert result.model == "gpt-4.1-2025"
    assert result.usage == Usage(7, 3)
    request = mock_api.requests[0]
    assert str(request.url) == "https://api.openai.com/v1/chat/completions"
    body = mock_api.body()
    assert body["messages"] == [
        {"role": "system", "content": "You summarise."},
        {"role": "user", "content": USER[0].content},
    ]
    assert body["max_completion_tokens"] == 300
    assert "max_tokens" not in body
    assert body["temperature"] == 0.2
    assert "response_format" not in body


async def test_reasoning_models_get_no_temperature(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(chat_completion("ok"))
    await openai_provider(mock_api, policy).complete(
        system="", messages=USER, model="gpt-5.1", max_tokens=300
    )
    body = mock_api.body()
    assert "temperature" not in body
    assert body["messages"][0]["role"] == "user"  # empty system prompt omitted
    assert not openai_accepts_temperature("o3-mini")
    assert openai_accepts_temperature("gpt-4o")


async def test_structured_uses_strict_json_schema(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(chat_completion(VALID))
    result = await openai_provider(mock_api, policy).complete_structured(
        system="s", messages=USER, schema=Finding, model="gpt-4.1", max_tokens=300
    )
    assert result.value.confidence == 0.8
    assert result.repaired is False
    response_format = mock_api.body()["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["name"] == "Finding"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"]["additionalProperties"] is False


async def test_structured_repair_then_success(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(
        chat_completion('{"claim": "x"}', usage={"prompt_tokens": 5, "completion_tokens": 2}),
        chat_completion(VALID, usage={"prompt_tokens": 9, "completion_tokens": 4}),
    )
    result = await openai_provider(mock_api, policy).complete_structured(
        system="s", messages=USER, schema=Finding, model="gpt-4.1", max_tokens=300
    )
    assert result.repaired is True
    assert result.usage == Usage(14, 6)
    roles = [m["role"] for m in mock_api.body(1)["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert "confidence" in mock_api.body(1)["messages"][-1]["content"]


async def test_structured_error_after_failed_repair(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(chat_completion("{}"), chat_completion("[]"))
    with pytest.raises(StructuredOutputError, match="Finding"):
        await openai_provider(mock_api, policy).complete_structured(
            system="s", messages=USER, schema=Finding, model="gpt-4.1", max_tokens=300
        )
    assert len(mock_api.requests) == 2


async def test_refusal_and_content_filter_are_response_errors(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(
        chat_completion(None, refusal=f"I can't {BODY_MARKER}"),
        chat_completion("x", finish_reason="content_filter"),
    )
    provider = openai_provider(mock_api, policy)
    with pytest.raises(ProviderResponseError, match="declined") as raised:
        await provider.complete_structured(
            system="s", messages=USER, schema=Finding, model="gpt-4.1", max_tokens=300
        )
    assert BODY_MARKER not in str(raised.value)
    with pytest.raises(ProviderResponseError, match="content filter"):
        await provider.complete(system="s", messages=USER, model="gpt-4.1", max_tokens=300)


async def test_length_stop_marks_truncation_and_missing_usage_is_zero(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(chat_completion("partial", finish_reason="length", include_usage=False))
    result = await openai_provider(mock_api, policy).complete(
        system="s", messages=USER, model="gpt-4.1", max_tokens=5
    )
    assert result.truncated is True
    assert result.usage == Usage()


async def test_401_429_and_5xx_mapping(
    mock_api: MockAPI, policy: RetryPolicy, sleep: RecordingSleep
) -> None:
    provider = openai_provider(mock_api, policy)

    mock_api.add(openai_error(401, "invalid_api_key"))
    with pytest.raises(ProviderAuthError) as raised:
        await provider.complete(system="s", messages=USER, model="gpt-4.1", max_tokens=5)
    assert "invalid_api_key" in str(raised.value)
    assert FAKE_OPENAI_KEY not in str(raised.value)
    assert BODY_MARKER not in str(raised.value)
    assert len(mock_api.requests) == 1

    mock_api.add(openai_error(429, "rate_limit_exceeded"), chat_completion("ok"))
    assert (
        await provider.complete(system="s", messages=USER, model="gpt-4.1", max_tokens=5)
    ).text == "ok"
    assert len(sleep.delays) == 1

    mock_api.add(*(openai_error(503, "unavailable") for _ in range(4)))
    with pytest.raises(ProviderUnavailableError, match="gave up after 4 attempts"):
        await provider.complete(system="s", messages=USER, model="gpt-4.1", max_tokens=5)
    assert len(mock_api.requests) == 1 + 2 + 4
    assert mock_api.remaining == 0


# --- OpenAI-compatible --------------------------------------------------------------


async def test_compatible_prompt_fallback_instructs_and_extracts_json(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(chat_completion(f"Sure! Here it is:\n```json\n{VALID}\n```"))
    provider = compatible_provider(mock_api, policy)
    assert provider.capabilities.structured_output is False

    result = await provider.complete_structured(
        system="You extract findings.",
        messages=USER,
        schema=Finding,
        model="meta/llama-3.3-70b-instruct",
        max_tokens=300,
        temperature=0.1,
    )

    assert result.value.claim.startswith("Perovskites")
    request = mock_api.requests[0]
    assert str(request.url) == "https://nim.example.test/v1/chat/completions"
    body = mock_api.body()
    assert "response_format" not in body
    assert body["max_tokens"] == 300
    assert "max_completion_tokens" not in body
    assert body["temperature"] == 0.1
    system = body["messages"][0]["content"]
    assert system.startswith("You extract findings.\n\n")
    assert "<json_schema>" in system


async def test_compatible_prompt_fallback_repairs_once(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(chat_completion("I think the claim is true."), chat_completion(VALID))
    result = await compatible_provider(mock_api, policy).complete_structured(
        system="s", messages=USER, schema=Finding, model="m", max_tokens=300
    )
    assert result.repaired is True
    assert mock_api.body(1)["messages"][2] == {
        "role": "assistant",
        "content": "I think the claim is true.",
    }


async def test_compatible_with_verified_json_schema_support(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(chat_completion(VALID))
    provider = compatible_provider(mock_api, policy, json_schema=True)
    assert provider.capabilities.structured_output is True
    await provider.complete_structured(
        system="s", messages=USER, schema=Finding, model="m", max_tokens=300
    )
    body = mock_api.body()
    assert body["response_format"]["type"] == "json_schema"
    assert body["messages"][0]["content"] == "s"


def test_configuration_errors() -> None:
    with pytest.raises(ProviderNotConfiguredError, match="base URL"):
        OpenAICompatibleProvider(api_key=FAKE_OPENAI_KEY, base_url="")
    with pytest.raises(ProviderNotConfiguredError, match="API key"):
        OpenAIProvider(api_key="")


def test_providers_satisfy_protocol(mock_api: MockAPI, policy: RetryPolicy) -> None:
    assert isinstance(openai_provider(mock_api, policy), LLMProvider)
    assert isinstance(compatible_provider(mock_api, policy), LLMProvider)
