from __future__ import annotations

import pytest
from pydantic import BaseModel

from app.providers.base import (
    CompletionResult,
    LLMProvider,
    Message,
    ProviderError,
    ProviderUnavailableError,
    StructuredOutputError,
    Usage,
)
from app.providers.scripted import (
    ScriptedLLMProvider,
    ScriptedResponse,
    ScriptExhaustedError,
)


class Verdict(BaseModel):
    supported: bool
    rationale: str


USER = [Message("user", "Is the claim supported?")]


async def say(provider: ScriptedLLMProvider, temperature: float = 0.0) -> CompletionResult:
    return await provider.complete(
        system="You verify claims.",
        messages=USER,
        model="test-model",
        max_tokens=100,
        temperature=temperature,
    )


async def test_text_responses_are_consumed_in_order_and_recorded() -> None:
    provider = ScriptedLLMProvider(["first", {"k": 1}])
    assert isinstance(provider, LLMProvider)

    first = await say(provider, temperature=0.3)
    second = await say(provider)

    assert first.text == "first"
    assert first.model == "test-model"
    assert second.text == '{"k": 1}'
    assert provider.remaining == 0
    call = provider.calls[0]
    assert call.method == "complete"
    assert call.system == "You verify claims."
    assert call.messages == tuple(USER)
    assert call.temperature == 0.3
    assert call.repair is False


async def test_structured_accepts_dicts_models_and_json_text() -> None:
    provider = ScriptedLLMProvider(
        [
            {"supported": True, "rationale": "a"},
            Verdict(supported=False, rationale="b"),
            '{"supported": true, "rationale": "c"}',
        ]
    )
    values = [
        (
            await provider.complete_structured(
                system="s", messages=USER, schema=Verdict, model="m", max_tokens=10
            )
        ).value
        for _ in range(3)
    ]
    assert [v.rationale for v in values] == ["a", "b", "c"]
    provider.assert_exhausted()


async def test_structured_repair_path_consumes_the_next_item() -> None:
    provider = ScriptedLLMProvider(
        [
            ScriptedResponse("not json", usage=Usage(3, 1)),
            ScriptedResponse(
                {"supported": True, "rationale": "fixed"}, usage=Usage(5, 2), model="m-2"
            ),
        ]
    )
    result = await provider.complete_structured(
        system="s", messages=USER, schema=Verdict, model="m", max_tokens=10
    )
    assert result.repaired is True
    assert result.value.rationale == "fixed"
    assert result.model == "m-2"
    assert result.usage == Usage(8, 3)
    assert [c.repair for c in provider.calls] == [False, True]
    repair_call = provider.calls[1]
    assert repair_call.schema is Verdict
    assert repair_call.messages[1] == Message("assistant", "not json")
    assert repair_call.messages[2].role == "user"


async def test_structured_failure_after_repair() -> None:
    provider = ScriptedLLMProvider([{"supported": "maybe"}, {"rationale": 1}])
    with pytest.raises(StructuredOutputError, match="Verdict"):
        await provider.complete_structured(
            system="s", messages=USER, schema=Verdict, model="m", max_tokens=10
        )
    assert len(provider.calls) == 2


async def test_scripted_exceptions_are_raised() -> None:
    provider = ScriptedLLMProvider([ProviderUnavailableError("down"), ProviderUnavailableError])
    with pytest.raises(ProviderUnavailableError, match="down"):
        await say(provider)
    with pytest.raises(ProviderUnavailableError):
        await provider.complete_structured(
            system="s", messages=USER, schema=Verdict, model="m", max_tokens=10
        )


async def test_running_out_of_script_is_loud_and_not_a_provider_error() -> None:
    provider = ScriptedLLMProvider()
    with pytest.raises(ScriptExhaustedError) as raised:
        await say(provider)
    assert not isinstance(raised.value, ProviderError)
    provider.queue("late")
    assert (await say(provider)).text == "late"


def test_assert_exhausted_reports_leftovers() -> None:
    with pytest.raises(AssertionError, match="1 scripted response"):
        ScriptedLLMProvider(["unused"]).assert_exhausted()


async def test_truncation_flag_passes_through() -> None:
    provider = ScriptedLLMProvider([ScriptedResponse("cut", truncated=True)])
    assert (await say(provider)).truncated is True
