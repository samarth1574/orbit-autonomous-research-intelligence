from __future__ import annotations

from collections.abc import Sequence

import pytest
from pydantic import BaseModel, Field

from app.providers.base import Message, StructuredOutputError, Usage
from app.providers.structured import (
    RawAttempt,
    extract_json_payload,
    generate_structured,
    json_instruction,
    with_json_instruction,
)


class Plan(BaseModel):
    steps: list[str] = Field(min_length=1)
    budget: int


VALID = '{"steps": ["search"], "budget": 3}'
SECRET_OUTPUT = "model-output-" + "SENSITIVE"


class Attempts:
    def __init__(self, *outputs: RawAttempt) -> None:
        self.outputs = list(outputs)
        self.conversations: list[list[Message]] = []

    async def __call__(self, conversation: Sequence[Message]) -> RawAttempt:
        self.conversations.append(list(conversation))
        return self.outputs.pop(0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (VALID, VALID),
        (f"  {VALID}\n", VALID),
        (f"```json\n{VALID}\n```", VALID),
        (f"```\n{VALID}\n```", VALID),
        (f"Here is the plan:\n{VALID}\nHope it helps.", VALID),
        ("[1, 2]", "[1, 2]"),
        ("not json at all", "not json at all"),
    ],
)
def test_extract_json_payload(text: str, expected: str) -> None:
    assert extract_json_payload(text) == expected


def test_json_instruction_embeds_schema() -> None:
    instruction = json_instruction(Plan)
    assert "<json_schema>" in instruction
    assert '"budget"' in instruction
    assert with_json_instruction("", Plan) == instruction
    assert with_json_instruction("Be careful.", Plan).startswith("Be careful.\n\n")


async def test_valid_first_attempt_needs_no_repair() -> None:
    attempts = Attempts(RawAttempt(VALID, "m1", Usage(5, 2)))
    result = await generate_structured(
        provider="p", schema=Plan, messages=[Message("user", "plan")], attempt=attempts
    )
    assert result.value == Plan(steps=["search"], budget=3)
    assert result.repaired is False
    assert result.model == "m1"
    assert result.usage == Usage(5, 2)
    assert len(attempts.conversations) == 1


async def test_repair_replays_output_and_lists_validation_errors() -> None:
    bad = '{"steps": [], "budget": "lots"}'
    attempts = Attempts(
        RawAttempt(bad, "m1", Usage(5, 2)),
        RawAttempt(VALID, "m2", Usage(7, 3)),
    )
    original = [Message("user", "plan")]

    result = await generate_structured(
        provider="p", schema=Plan, messages=original, attempt=attempts
    )

    assert result.repaired is True
    assert result.value.budget == 3
    assert result.model == "m2"
    assert result.usage == Usage(12, 5)
    repair_conversation = attempts.conversations[1]
    assert repair_conversation[:1] == original
    assert repair_conversation[1] == Message("assistant", bad)
    assert repair_conversation[2].role == "user"
    assert "steps" in repair_conversation[2].content
    assert "budget" in repair_conversation[2].content
    assert "cut off" not in repair_conversation[2].content


async def test_repair_prompt_mentions_truncation_and_replaces_empty_output() -> None:
    attempts = Attempts(RawAttempt("", "m", truncated=True), RawAttempt(VALID, "m"))
    await generate_structured(
        provider="p", schema=Plan, messages=[Message("user", "x")], attempt=attempts
    )
    assistant, repair = attempts.conversations[1][1:]
    assert assistant.content == "(no output)"
    assert "cut off at the output token limit" in repair.content


async def test_failed_repair_raises_structured_output_error_without_model_output() -> None:
    attempts = Attempts(
        RawAttempt(f"{SECRET_OUTPUT} not json", "m"),
        RawAttempt(f'{{"steps": [], "budget": "{SECRET_OUTPUT}"}}', "m"),
    )
    with pytest.raises(StructuredOutputError) as raised:
        await generate_structured(
            provider="p", schema=Plan, messages=[Message("user", "x")], attempt=attempts
        )
    message = str(raised.value)
    assert message.startswith("p: output did not validate against Plan after one repair attempt")
    assert "steps (too_short)" in message
    assert "budget (int_parsing)" in message
    assert SECRET_OUTPUT not in message
    assert len(attempts.conversations) == 2
