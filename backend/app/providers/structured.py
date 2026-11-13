"""Schema-validated structured output with one bounded repair attempt.

Every `LLMProvider.complete_structured` implementation funnels through
`generate_structured`, so validation and repair behave identically across
providers (including the scripted test double):

1. Ask the provider for JSON (natively constrained where the provider supports
   it, otherwise instructed via `json_instruction`).
2. Extract the JSON payload and validate it with pydantic.
3. On failure, make exactly one repair attempt: the failed output is replayed
   as the assistant turn and a user turn lists the validation errors.
4. If the repaired output still fails, raise `StructuredOutputError`.

The exception message names the schema and the failing field paths / error
types only - never the model output, which may be large or sensitive.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from app.providers.base import Message, StructuredOutputError, StructuredResult, Usage

MAX_ERRORS_IN_REPAIR_PROMPT = 20
_EMPTY_OUTPUT_PLACEHOLDER = "(no output)"


@dataclass(frozen=True)
class RawAttempt:
    """One provider round trip, before validation."""

    text: str
    model: str
    usage: Usage = field(default_factory=Usage)
    truncated: bool = False  # output stopped at the token limit


AttemptFn = Callable[[Sequence[Message]], Awaitable[RawAttempt]]


def json_instruction(schema: type[BaseModel]) -> str:
    """System-prompt suffix for providers without native JSON-schema output."""
    schema_json = json.dumps(schema.model_json_schema(), sort_keys=True, separators=(",", ":"))
    return (
        "Respond with a single JSON value that validates against the JSON Schema below. "
        "Output only the JSON: no prose, no explanations and no Markdown code fences.\n"
        f"<json_schema>{schema_json}</json_schema>"
    )


def with_json_instruction(system: str, schema: type[BaseModel]) -> str:
    instruction = json_instruction(schema)
    return f"{system}\n\n{instruction}" if system else instruction


def extract_json_payload(text: str) -> str:
    """Return the JSON document contained in `text`.

    Accepts bare JSON, JSON wrapped in a Markdown code fence, or JSON preceded
    or followed by prose (the first decodable object/array wins). If nothing
    decodes, the stripped text is returned so pydantic reports `json_invalid`.
    """
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        body = lines[1:]
        if body and body[-1].strip().startswith("```"):
            body = body[:-1]
        stripped = "\n".join(body).strip()
    try:
        json.loads(stripped)
    except ValueError:
        pass
    else:
        return stripped
    decoder = json.JSONDecoder()
    for index, char in enumerate(stripped):
        if char not in "{[":
            continue
        try:
            _, end = decoder.raw_decode(stripped, index)
        except ValueError:
            continue
        return stripped[index:end]
    return stripped


def parse_structured[ModelT: BaseModel](schema: type[ModelT], text: str) -> ModelT:
    """Validate `text` against `schema`; raises `pydantic.ValidationError`."""
    return schema.model_validate_json(extract_json_payload(text))


def _error_lines(exc: ValidationError) -> list[str]:
    lines = []
    for error in exc.errors(include_url=False, include_input=False)[:MAX_ERRORS_IN_REPAIR_PROMPT]:
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"- {location}: {error['msg']}")
    return lines


def _safe_summary(exc: ValidationError) -> str:
    """Field paths and error types only (no messages, which may echo values)."""
    parts = []
    for error in exc.errors(include_url=False, include_input=False)[:5]:
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        parts.append(f"{location} ({error['type']})")
    more = exc.error_count() - len(parts)
    suffix = f", and {more} more" if more > 0 else ""
    return ", ".join(parts) + suffix


def repair_prompt(exc: ValidationError, *, truncated: bool) -> str:
    lines = [
        "Your previous response could not be used: it did not validate against the "
        "required JSON Schema.",
    ]
    if truncated:
        lines.append("It was cut off at the output token limit; return a more concise JSON value.")
    lines.append("Validation errors:")
    lines.extend(_error_lines(exc))
    if exc.error_count() > MAX_ERRORS_IN_REPAIR_PROMPT:
        lines.append(f"- ... {exc.error_count() - MAX_ERRORS_IN_REPAIR_PROMPT} more")
    lines.append("Reply again with only the corrected JSON value, satisfying the schema exactly.")
    return "\n".join(lines)


async def generate_structured[ModelT: BaseModel](
    *,
    provider: str,
    schema: type[ModelT],
    messages: Sequence[Message],
    attempt: AttemptFn,
) -> StructuredResult[ModelT]:
    """Run the validate / repair-once / fail protocol described in the module docstring."""
    conversation = list(messages)
    first = await attempt(conversation)
    try:
        value = parse_structured(schema, first.text)
    except ValidationError as exc:
        first_error = exc
    else:
        return StructuredResult(value=value, model=first.model, usage=first.usage)

    repair_conversation = [
        *conversation,
        Message(role="assistant", content=first.text.strip() or _EMPTY_OUTPUT_PLACEHOLDER),
        Message(role="user", content=repair_prompt(first_error, truncated=first.truncated)),
    ]
    second = await attempt(repair_conversation)
    usage = first.usage + second.usage
    try:
        value = parse_structured(schema, second.text)
    except ValidationError as exc:
        raise StructuredOutputError(
            f"{provider}: output did not validate against {schema.__name__} after one "
            f"repair attempt: {_safe_summary(exc)}"
        ) from None
    return StructuredResult(value=value, model=second.model, usage=usage, repaired=True)
