from __future__ import annotations

import logging

import anthropic
import httpx
import httpx2
import openai
import pytest

from app.providers.base import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderUnavailableError,
)
from app.providers.retry import (
    RetryPolicy,
    call_with_retries,
    error_for_status,
    map_provider_exception,
)
from tests.providers.helpers import BODY_MARKER, FAKE_ANTHROPIC_KEY, RecordingSleep


class Flaky:
    """Raises the given errors in order, then returns "ok"."""

    def __init__(self, *errors: ProviderError) -> None:
        self.errors = list(errors)
        self.calls = 0

    async def __call__(self) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


async def test_backoff_is_exponential_with_full_jitter_and_uses_injected_sleep(
    sleep: RecordingSleep,
) -> None:
    policy = RetryPolicy(
        max_retries=3,
        base_delay_seconds=0.5,
        max_delay_seconds=20.0,
        sleep=sleep,
        jitter=lambda: 0.5,
    )
    op = Flaky(*(ProviderUnavailableError("down") for _ in range(3)))

    assert await call_with_retries(op, policy) == "ok"

    assert op.calls == 4
    # jitter (0.5) * min(max_delay, base * 2**n)
    assert sleep.delays == [0.25, 0.5, 1.0]


async def test_backoff_is_capped_at_max_delay(sleep: RecordingSleep) -> None:
    policy = RetryPolicy(
        max_retries=4,
        base_delay_seconds=1.0,
        max_delay_seconds=3.0,
        sleep=sleep,
        jitter=lambda: 1.0,
    )
    op = Flaky(*(ProviderRateLimitError("slow down") for _ in range(4)))

    await call_with_retries(op, policy)

    assert sleep.delays == [1.0, 2.0, 3.0, 3.0]


async def test_default_jitter_stays_within_the_backoff_cap(sleep: RecordingSleep) -> None:
    policy = RetryPolicy(max_retries=5, sleep=sleep)
    await call_with_retries(Flaky(*(ProviderUnavailableError("x") for _ in range(5))), policy)
    assert len(sleep.delays) == 5
    for retry_number, delay in enumerate(sleep.delays):
        assert 0.0 <= delay <= policy.backoff_cap(retry_number)


@pytest.mark.parametrize(
    "error",
    [ProviderAuthError("no"), ProviderResponseError("bad"), ProviderError("generic")],
)
async def test_non_retryable_errors_are_raised_immediately(
    sleep: RecordingSleep, error: ProviderError
) -> None:
    op = Flaky(error)
    with pytest.raises(type(error)):
        await call_with_retries(op, RetryPolicy(max_retries=3, sleep=sleep))
    assert op.calls == 1
    assert sleep.delays == []


async def test_exhausted_retries_reraise_the_same_class_with_attempt_count(
    sleep: RecordingSleep,
) -> None:
    op = Flaky(*(ProviderUnavailableError("svc: service unavailable") for _ in range(10)))
    with pytest.raises(ProviderUnavailableError) as raised:
        await call_with_retries(op, RetryPolicy(max_retries=2, sleep=sleep, jitter=lambda: 0.0))
    assert op.calls == 3
    assert len(sleep.delays) == 2
    assert str(raised.value) == "svc: service unavailable (gave up after 3 attempts)"
    assert raised.value.__cause__ is None


async def test_zero_retries_makes_a_single_attempt(sleep: RecordingSleep) -> None:
    op = Flaky(ProviderRateLimitError("limited"))
    with pytest.raises(ProviderRateLimitError, match=r"^limited$"):
        await call_with_retries(op, RetryPolicy(max_retries=0, sleep=sleep))
    assert op.calls == 1


async def test_retry_logs_are_safe_and_informative(
    sleep: RecordingSleep, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="app.providers.retry")
    await call_with_retries(
        Flaky(ProviderRateLimitError("x")),
        RetryPolicy(max_retries=1, sleep=sleep),
        description="anthropic messages.create",
    )
    assert "anthropic messages.create failed with ProviderRateLimitError; retry 1/1" in caplog.text


def test_policy_rejects_negative_values() -> None:
    with pytest.raises(ValueError, match="max_retries"):
        RetryPolicy(max_retries=-1)
    with pytest.raises(ValueError, match="delays"):
        RetryPolicy(base_delay_seconds=-1)


@pytest.mark.parametrize(
    ("status", "expected", "retryable"),
    [
        (401, ProviderAuthError, False),
        (403, ProviderAuthError, False),
        (429, ProviderRateLimitError, True),
        (408, ProviderUnavailableError, True),
        (500, ProviderUnavailableError, True),
        (503, ProviderUnavailableError, True),
        (529, ProviderUnavailableError, True),
        (400, ProviderResponseError, False),
        (404, ProviderResponseError, False),
        (422, ProviderResponseError, False),
    ],
)
def test_status_mapping(status: int, expected: type[ProviderError], retryable: bool) -> None:
    error = error_for_status("svc", status, error_type="some_error", request_id="req_1")
    assert type(error) is expected
    assert error.retryable is retryable
    assert str(error).startswith("svc: ")
    assert f"HTTP {status}" in str(error)
    assert "some_error" in str(error)
    assert "request_id=req_1" in str(error)


def test_status_mapping_drops_unsafe_codes() -> None:
    error = error_for_status("svc", 400, error_type="has spaces and {json}", request_id="a b")
    assert str(error) == "svc: request rejected (HTTP 400)"


def _anthropic_response(status: int) -> httpx2.Response:
    return httpx2.Response(
        status,
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
        json={"type": "error", "error": {"type": "x_error", "message": BODY_MARKER}},
        headers={"request-id": "req_9"},
    )


def test_maps_anthropic_sdk_exceptions_without_leaking_bodies() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    body = {"error": {"message": f"{BODY_MARKER} {FAKE_ANTHROPIC_KEY}"}}
    cases: list[tuple[BaseException, type[ProviderError]]] = [
        (
            anthropic.AuthenticationError(
                f"401 {BODY_MARKER}", response=_anthropic_response(401), body=body
            ),
            ProviderAuthError,
        ),
        (
            anthropic.RateLimitError(
                f"429 {BODY_MARKER}", response=_anthropic_response(429), body=body
            ),
            ProviderRateLimitError,
        ),
        (
            anthropic.InternalServerError(
                f"500 {BODY_MARKER}", response=_anthropic_response(500), body=body
            ),
            ProviderUnavailableError,
        ),
        (
            anthropic.BadRequestError(
                f"400 {BODY_MARKER}", response=_anthropic_response(400), body=body
            ),
            ProviderResponseError,
        ),
        (anthropic.APITimeoutError(request=request), ProviderUnavailableError),
        (anthropic.APIConnectionError(request=request), ProviderUnavailableError),
    ]
    for exc, expected in cases:
        mapped = map_provider_exception("anthropic", exc)
        assert type(mapped) is expected, exc
        assert BODY_MARKER not in str(mapped)
        assert FAKE_ANTHROPIC_KEY not in str(mapped)


def test_maps_openai_sdk_exceptions() -> None:
    request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
    response = httpx2.Response(
        429, request=request, json={"error": {"code": "rate_limit_exceeded"}}
    )
    rate_limited = openai.RateLimitError(
        BODY_MARKER, response=response, body={"code": "rate_limit_exceeded"}
    )
    mapped = map_provider_exception("openai", rate_limited)
    assert isinstance(mapped, ProviderRateLimitError)
    assert "rate_limit_exceeded" in str(mapped)
    assert BODY_MARKER not in str(mapped)
    assert isinstance(
        map_provider_exception("openai", openai.APITimeoutError(request=request)),
        ProviderUnavailableError,
    )
    assert isinstance(
        map_provider_exception("openai", openai.APIConnectionError(request=request)),
        ProviderUnavailableError,
    )


def test_maps_raw_http_client_exceptions() -> None:
    request = httpx.Request("GET", "https://example.test")
    status = httpx.HTTPStatusError(
        BODY_MARKER, request=request, response=httpx.Response(503, request=request)
    )
    assert isinstance(map_provider_exception("tool", status), ProviderUnavailableError)
    assert isinstance(
        map_provider_exception("tool", httpx.ReadTimeout("t", request=request)),
        ProviderUnavailableError,
    )
    assert isinstance(
        map_provider_exception("tool", httpx.ConnectError("c", request=request)),
        ProviderUnavailableError,
    )
    assert isinstance(
        map_provider_exception("tool", httpx2.ConnectTimeout("t")), ProviderUnavailableError
    )


def test_unknown_exceptions_are_not_mapped() -> None:
    assert map_provider_exception("svc", ValueError("x")) is None
    original = ProviderAuthError("already mapped")
    assert map_provider_exception("svc", original) is original
