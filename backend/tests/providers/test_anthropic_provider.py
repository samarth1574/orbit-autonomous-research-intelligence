"""AnthropicProvider against a mocked Messages API (real SDK, no network)."""

from __future__ import annotations

import httpx2
import pytest
from pydantic import BaseModel

from app.providers.anthropic_provider import AnthropicProvider, Effort, supports_effort
from app.providers.base import (
    LLMProvider,
    Message,
    ProviderAuthError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderUnavailableError,
    StructuredOutputError,
    Usage,
)
from app.providers.retry import RetryPolicy
from tests.providers.helpers import (
    BODY_MARKER,
    FAKE_ANTHROPIC_KEY,
    MockAPI,
    RecordingSleep,
    anthropic_error,
    anthropic_message,
)

MODEL = "claude-opus-5-5"
USER = [Message("user", "Plan research on perovskite solar cells.")]


class Plan(BaseModel):
    steps: list[str]
    budget: int


VALID_PLAN = '{"steps": ["search literature"], "budget": 4}'


def make_provider(
    mock_api: MockAPI,
    policy: RetryPolicy,
    *,
    base_url: str | None = None,
    effort: Effort | None = "high",
    refusal_fallback: bool = True,
    native_structured_output: bool = True,
) -> AnthropicProvider:
    return AnthropicProvider(
        api_key=FAKE_ANTHROPIC_KEY,
        base_url=base_url,
        retry_policy=policy,
        effort=effort,
        refusal_fallback=refusal_fallback,
        native_structured_output=native_structured_output,
        http_client=mock_api.client(),
    )


async def test_complete_returns_text_and_builds_a_current_api_request(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(
        anthropic_message(
            "Step one.",
            content=[{"type": "thinking", "thinking": "", "signature": "sig"}],
            usage={
                "input_tokens": 10,
                "output_tokens": 20,
                "cache_creation_input_tokens": 3,
                "cache_read_input_tokens": 2,
            },
        )
    )
    provider = make_provider(mock_api, policy)

    result = await provider.complete(
        system="You plan research.", messages=USER, model=MODEL, max_tokens=2000, temperature=0.7
    )

    assert result.text == "Step one."
    assert result.model == MODEL
    assert result.usage == Usage(input_tokens=15, output_tokens=20)
    assert result.truncated is False
    request = mock_api.requests[0]
    assert request.url == "https://api.anthropic.com/v1/messages"
    assert request.headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    body = mock_api.body()
    assert body["model"] == MODEL
    assert body["max_tokens"] == 2000
    assert body["system"] == "You plan research."
    assert body["messages"] == [{"role": "user", "content": USER[0].content}]
    assert body["fallbacks"] == "default"
    assert body["output_config"] == {"effort": "high"}
    # API version 2026-10-21 rejects sampling parameters; thinking stays adaptive.
    assert "temperature" not in body
    assert "thinking" not in body


async def test_ambient_anthropic_environment_cannot_redirect_requests(
    mock_api: MockAPI, policy: RetryPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://attacker.example.test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-" + "e" * 30)
    mock_api.add(anthropic_message("ok"))
    await make_provider(mock_api, policy).complete(
        system="", messages=USER, model=MODEL, max_tokens=100
    )
    request = mock_api.requests[0]
    assert request.url.host == "api.anthropic.com"
    assert FAKE_ANTHROPIC_KEY in request.headers["authorization"]
    assert "system" not in mock_api.body()


async def test_custom_base_url_is_used(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(anthropic_message("ok"))
    provider = make_provider(mock_api, policy, base_url="https://gateway.example.test")
    await provider.complete(system="s", messages=USER, model=MODEL, max_tokens=100)
    assert mock_api.requests[0].url.host == "gateway.example.test"


async def test_models_without_fallback_or_effort_support_get_a_plain_request(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(anthropic_message("ok", model="claude-haiku-4-5"))
    await make_provider(mock_api, policy).complete(
        system="s", messages=USER, model="claude-haiku-4-5", max_tokens=100
    )
    body = mock_api.body()
    assert "fallbacks" not in body
    assert "output_config" not in body
    assert "anthropic-beta" not in mock_api.requests[0].headers


async def test_fallback_and_effort_can_be_disabled(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(anthropic_message("ok"))
    provider = make_provider(mock_api, policy, refusal_fallback=False, effort=None)
    await provider.complete(system="s", messages=USER, model=MODEL, max_tokens=100)
    body = mock_api.body()
    assert "fallbacks" not in body
    assert "output_config" not in body


def test_effort_support_by_model_family() -> None:
    assert supports_effort("claude-opus-5-5")
    assert supports_effort("claude-sonnet-5-5")
    assert supports_effort("claude-haiku-5-5")
    assert supports_effort("claude-opus-4-6")
    assert not supports_effort("claude-haiku-4-5")
    assert not supports_effort("claude-sonnet-4-5")


async def test_usage_sums_fallback_iterations_and_reports_serving_model(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(
        anthropic_message(
            "answer",
            model="claude-opus-4-8",
            content=[
                {"type": "fallback", "from": {"model": MODEL}, "to": {"model": "claude-opus-4-8"}}
            ],
            usage={
                "input_tokens": 40,
                "output_tokens": 9,
                "iterations": [
                    {
                        "type": "message",
                        "model": MODEL,
                        "input_tokens": 40,
                        "output_tokens": 0,
                        "cache_creation_input_tokens": 0,
                        "cache_read_input_tokens": 0,
                    },
                    {
                        "type": "fallback_message",
                        "model": "claude-opus-4-8",
                        "input_tokens": 40,
                        "output_tokens": 9,
                        "cache_creation_input_tokens": 0,
                        "cache_read_input_tokens": 0,
                    },
                ],
            },
        )
    )
    result = await make_provider(mock_api, policy).complete(
        system="s", messages=USER, model=MODEL, max_tokens=100
    )
    assert result.text == "answer"
    assert result.model == "claude-opus-4-8"
    assert result.usage == Usage(input_tokens=80, output_tokens=9)


async def test_truncated_output_is_flagged(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(anthropic_message("partial", stop_reason="max_tokens"))
    result = await make_provider(mock_api, policy).complete(
        system="s", messages=USER, model=MODEL, max_tokens=10
    )
    assert result.truncated is True
    assert result.text == "partial"


async def test_empty_output_is_an_error(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(anthropic_message(None, stop_reason="max_tokens"), anthropic_message(""))
    provider = make_provider(mock_api, policy)
    with pytest.raises(ProviderResponseError, match="raise max_tokens"):
        await provider.complete(system="s", messages=USER, model=MODEL, max_tokens=10)
    with pytest.raises(ProviderResponseError, match="no text"):
        await provider.complete(system="s", messages=USER, model=MODEL, max_tokens=10)


async def test_refusal_raises_response_error(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(
        anthropic_message(
            None,
            stop_reason="refusal",
            stop_details={"type": "refusal", "category": "bio", "explanation": BODY_MARKER},
        )
    )
    with pytest.raises(ProviderResponseError) as raised:
        await make_provider(mock_api, policy).complete(
            system="s", messages=USER, model=MODEL, max_tokens=100
        )
    assert "declined" in str(raised.value)
    assert "category: bio" in str(raised.value)
    assert BODY_MARKER not in str(raised.value)


# --- structured output ------------------------------------------------------------


async def test_structured_success_uses_json_schema_output(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(anthropic_message(VALID_PLAN))
    result = await make_provider(mock_api, policy).complete_structured(
        system="s", messages=USER, schema=Plan, model=MODEL, max_tokens=500
    )
    assert result.value == Plan(steps=["search literature"], budget=4)
    assert result.repaired is False
    output_format = mock_api.body()["output_config"]["format"]
    assert output_format["type"] == "json_schema"
    schema = output_format["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"steps", "budget"}
    assert mock_api.body()["output_config"]["effort"] == "high"


async def test_structured_repair_succeeds_on_second_attempt(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(
        anthropic_message(
            '{"steps": ["x"], "budget": "many"}', usage={"input_tokens": 10, "output_tokens": 4}
        ),
        anthropic_message(VALID_PLAN, usage={"input_tokens": 30, "output_tokens": 6}),
    )
    result = await make_provider(mock_api, policy).complete_structured(
        system="s", messages=USER, schema=Plan, model=MODEL, max_tokens=500
    )
    assert result.repaired is True
    assert result.value.budget == 4
    assert result.usage == Usage(40, 10)
    assert len(mock_api.requests) == 2
    repair_messages = mock_api.body(1)["messages"]
    assert [m["role"] for m in repair_messages] == ["user", "assistant", "user"]
    assert repair_messages[1]["content"] == '{"steps": ["x"], "budget": "many"}'
    assert "budget" in repair_messages[2]["content"]
    # The repair request keeps the same schema constraint.
    assert (
        mock_api.body(1)["output_config"]["format"] == mock_api.body(0)["output_config"]["format"]
    )


async def test_structured_output_error_after_failed_repair(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(anthropic_message("nope"), anthropic_message('{"steps": "x"}'))
    with pytest.raises(StructuredOutputError, match="after one repair attempt"):
        await make_provider(mock_api, policy).complete_structured(
            system="s", messages=USER, schema=Plan, model=MODEL, max_tokens=500
        )
    assert len(mock_api.requests) == 2


async def test_structured_refusal_is_not_repaired(mock_api: MockAPI, policy: RetryPolicy) -> None:
    mock_api.add(anthropic_message(None, stop_reason="refusal"))
    with pytest.raises(ProviderResponseError, match="declined"):
        await make_provider(mock_api, policy).complete_structured(
            system="s", messages=USER, schema=Plan, model=MODEL, max_tokens=500
        )
    assert len(mock_api.requests) == 1


async def test_structured_prompt_fallback_when_native_output_disabled(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(anthropic_message(f"```json\n{VALID_PLAN}\n```"))
    provider = make_provider(mock_api, policy, native_structured_output=False)
    assert provider.capabilities.structured_output is False
    result = await provider.complete_structured(
        system="Base.", messages=USER, schema=Plan, model=MODEL, max_tokens=500
    )
    assert result.value.budget == 4
    body = mock_api.body()
    assert "format" not in body.get("output_config", {})
    assert body["system"].startswith("Base.\n\n")
    assert "<json_schema>" in body["system"]


# --- errors and retries -------------------------------------------------------------


async def test_401_maps_to_auth_error_without_retry_or_leaks(
    mock_api: MockAPI, policy: RetryPolicy, sleep: RecordingSleep
) -> None:
    mock_api.add(anthropic_error(401, "authentication_error"))
    with pytest.raises(ProviderAuthError) as raised:
        await make_provider(mock_api, policy).complete(
            system="s", messages=USER, model=MODEL, max_tokens=100
        )
    message = str(raised.value)
    assert "HTTP 401" in message
    assert "authentication_error" in message
    assert "request_id=req_err1" in message
    assert FAKE_ANTHROPIC_KEY not in message
    assert BODY_MARKER not in message
    assert USER[0].content not in message
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__ is True
    assert len(mock_api.requests) == 1
    assert sleep.delays == []


async def test_429_is_retried_then_succeeds(
    mock_api: MockAPI, policy: RetryPolicy, sleep: RecordingSleep
) -> None:
    mock_api.add(anthropic_error(429, "rate_limit_error"), anthropic_message("ok"))
    result = await make_provider(mock_api, policy).complete(
        system="s", messages=USER, model=MODEL, max_tokens=100
    )
    assert result.text == "ok"
    assert len(mock_api.requests) == 2
    assert sleep.delays == [policy.backoff_cap(0)]


async def test_5xx_exhausts_retries_then_raises_unavailable(
    mock_api: MockAPI, policy: RetryPolicy, sleep: RecordingSleep
) -> None:
    mock_api.add(*(anthropic_error(500, "api_error") for _ in range(4)))
    with pytest.raises(ProviderUnavailableError, match=r"gave up after 4 attempts") as raised:
        await make_provider(mock_api, policy).complete(
            system="s", messages=USER, model=MODEL, max_tokens=100
        )
    assert BODY_MARKER not in str(raised.value)
    assert len(mock_api.requests) == 4  # 1 + LLM_MAX_RETRIES(3); SDK retries are off
    assert len(sleep.delays) == 3


async def test_overloaded_and_timeouts_are_unavailable(
    mock_api: MockAPI, sleep: RecordingSleep
) -> None:
    no_retry = RetryPolicy(max_retries=0, sleep=sleep)
    mock_api.add(anthropic_error(529, "overloaded_error"), httpx2.ReadTimeout("slow"))
    provider = make_provider(mock_api, no_retry)
    with pytest.raises(ProviderUnavailableError, match="HTTP 529"):
        await provider.complete(system="s", messages=USER, model=MODEL, max_tokens=100)
    with pytest.raises(ProviderUnavailableError, match="timed out"):
        await provider.complete(system="s", messages=USER, model=MODEL, max_tokens=100)


async def test_rate_limit_error_class_when_retries_disabled(
    mock_api: MockAPI, sleep: RecordingSleep
) -> None:
    mock_api.add(anthropic_error(429, "rate_limit_error"))
    provider = make_provider(mock_api, RetryPolicy(max_retries=0, sleep=sleep))
    with pytest.raises(ProviderRateLimitError):
        await provider.complete(system="s", messages=USER, model=MODEL, max_tokens=100)


async def test_400_is_a_response_error_and_not_retried(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(anthropic_error(400, "invalid_request_error"))
    with pytest.raises(ProviderResponseError, match="HTTP 400"):
        await make_provider(mock_api, policy).complete(
            system="s", messages=USER, model=MODEL, max_tokens=100
        )
    assert len(mock_api.requests) == 1


def test_requires_api_key_and_satisfies_protocol(mock_api: MockAPI) -> None:
    with pytest.raises(ProviderNotConfiguredError):
        AnthropicProvider(api_key="")
    provider = AnthropicProvider(api_key=FAKE_ANTHROPIC_KEY, http_client=mock_api.client())
    assert isinstance(provider, LLMProvider)
    assert provider.capabilities.structured_output is True
