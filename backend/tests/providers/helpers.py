"""Shared test utilities for provider tests.

No network: SDK clients are given an `httpx2.AsyncClient` whose transport is
`httpx2.MockTransport` (both official SDKs are built on httpx2). Fake secrets
are assembled at runtime so the repository secrets scan does not flag them.
"""

from __future__ import annotations

import json
from collections import deque
from typing import Any

import httpx2

FAKE_ANTHROPIC_KEY = "sk-ant-" + "k" * 32
FAKE_OPENAI_KEY = "sk-proj-" + "q" * 40
# Appears in mocked error bodies; must never surface in our error messages.
BODY_MARKER = "RAW-BODY-" + "MARKER"


class RecordingSleep:
    """Injectable async sleep that records the requested delays."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


class MockAPI:
    """Serves queued responses (or raises queued exceptions) and records requests."""

    def __init__(self) -> None:
        self._queue: deque[httpx2.Response | Exception] = deque()
        self.requests: list[httpx2.Request] = []

    def add(self, *items: httpx2.Response | Exception) -> MockAPI:
        self._queue.extend(items)
        return self

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if not self._queue:
            raise AssertionError(f"unexpected request #{len(self.requests)}: {request.url}")
        item = self._queue.popleft()
        if isinstance(item, Exception):
            raise item
        return item

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))

    def body(self, index: int = -1) -> dict[str, Any]:
        payload: dict[str, Any] = json.loads(self.requests[index].content)
        return payload

    @property
    def remaining(self) -> int:
        return len(self._queue)


# --- Anthropic Messages API payloads --------------------------------------------


def anthropic_message(
    text: str | None = None,
    *,
    stop_reason: str = "end_turn",
    model: str = "claude-opus-5-5",
    usage: dict[str, Any] | None = None,
    content: list[dict[str, Any]] | None = None,
    stop_details: dict[str, Any] | None = None,
) -> httpx2.Response:
    blocks = content if content is not None else []
    if text is not None:
        blocks = [*blocks, {"type": "text", "text": text}]
    payload = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "stop_details": stop_details,
        "usage": usage or {"input_tokens": 10, "output_tokens": 5},
    }
    return httpx2.Response(200, json=payload, headers={"request-id": "req_ok"})


def anthropic_error(status: int, error_type: str) -> httpx2.Response:
    payload = {
        "type": "error",
        "error": {"type": error_type, "message": f"details {BODY_MARKER}"},
        "request_id": "req_err1",
    }
    return httpx2.Response(status, json=payload, headers={"request-id": "req_err1"})


# --- OpenAI Chat Completions / Embeddings payloads ------------------------------


def chat_completion(
    content: str | None,
    *,
    finish_reason: str = "stop",
    model: str = "gpt-test",
    refusal: str | None = None,
    usage: dict[str, Any] | None = None,
    include_usage: bool = True,
) -> httpx2.Response:
    payload: dict[str, Any] = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": model,
        "choices": [
            {
                "index": 0,
                "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content, "refusal": refusal},
            }
        ],
    }
    if include_usage:
        payload["usage"] = usage or {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
    return httpx2.Response(200, json=payload, headers={"x-request-id": "req_ok"})


def openai_error(status: int, code: str) -> httpx2.Response:
    payload = {
        "error": {
            "message": f"details {BODY_MARKER}",
            "type": "invalid_request_error",
            "code": code,
            "param": None,
        }
    }
    return httpx2.Response(status, json=payload, headers={"x-request-id": "req_err1"})


def embeddings_response(
    vectors: list[list[float]], *, order: list[int] | None = None
) -> httpx2.Response:
    indices = order if order is not None else list(range(len(vectors)))
    payload = {
        "object": "list",
        "model": "embed-test",
        "data": [
            {"object": "embedding", "index": index, "embedding": vectors[index]}
            for index in indices
        ],
        "usage": {"prompt_tokens": 3, "total_tokens": 3},
    }
    return httpx2.Response(200, json=payload)
