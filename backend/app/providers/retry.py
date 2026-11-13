"""Retry policy and error mapping shared by every live provider adapter.

Retries
-------
`call_with_retries` is the single retry loop for provider calls. SDK-internal
retries are disabled in every adapter (`max_retries=0`), so this policy is the
only one in effect and its behaviour is observable in tests:

- only errors whose `ProviderError.retryable` is true are retried
  (`ProviderRateLimitError`, `ProviderUnavailableError`);
- at most `max_retries` retries (so `max_retries + 1` attempts in total),
  taken from `LLM_MAX_RETRIES`;
- exponential backoff with *full jitter*: before retry `n` (0-based) the loop
  sleeps `uniform(0, min(max_delay, base_delay * 2**n))`;
- `sleep` and `jitter` are injectable so tests run instantly and
  deterministically.

Error mapping
-------------
`map_provider_exception` converts SDK and HTTP-client exceptions into the
taxonomy in `base.py`:

=====================================  ==========================
Cause                                  Error
=====================================  ==========================
401 / 403                              `ProviderAuthError`
429                                    `ProviderRateLimitError`
408, 5xx (incl. 529 overloaded)        `ProviderUnavailableError`
timeouts, connection failures          `ProviderUnavailableError`
any other 4xx, unparseable responses   `ProviderResponseError`
=====================================  ==========================

Messages are built only from safe fields (provider name, HTTP status, the
provider's error *type* code and request id). SDK exception messages are never
copied because they embed the raw response body; mapped errors are raised
`from None` so the SDK exception (and its body) is not chained into logs.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import anthropic
import httpx
import httpx2
import openai

from app.providers.base import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)

DEFAULT_BASE_DELAY_SECONDS = 0.5
DEFAULT_MAX_DELAY_SECONDS = 20.0

# Only short machine-readable codes are echoed into messages.
_SAFE_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff with full jitter for retryable `ProviderError`s."""

    max_retries: int = 3
    base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS
    max_delay_seconds: float = DEFAULT_MAX_DELAY_SECONDS
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep, compare=False)
    # Jitter source in [0, 1); not a security control.
    jitter: Callable[[], float] = field(default=random.random, compare=False)

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("retry delays must be >= 0")

    def backoff_cap(self, retry_number: int) -> float:
        """Upper bound of the jittered delay before retry `retry_number` (0-based)."""
        return min(self.max_delay_seconds, self.base_delay_seconds * (2.0**retry_number))

    def delay(self, retry_number: int) -> float:
        return self.jitter() * self.backoff_cap(retry_number)


async def call_with_retries[R](
    operation: Callable[[], Awaitable[R]],
    policy: RetryPolicy,
    *,
    description: str = "provider call",
) -> R:
    """Run `operation`, retrying retryable `ProviderError`s according to `policy`.

    When retries are exhausted the last error is re-raised as the same error
    class with the attempt count appended to its (already safe) message.
    """
    retry_number = 0
    while True:
        try:
            return await operation()
        except ProviderError as exc:
            if not exc.retryable:
                raise
            if retry_number >= policy.max_retries:
                if retry_number == 0:
                    raise
                attempts = retry_number + 1
                raise type(exc)(f"{exc} (gave up after {attempts} attempts)") from None
            delay = policy.delay(retry_number)
            logger.warning(
                "%s failed with %s; retry %d/%d in %.2fs",
                description,
                type(exc).__name__,
                retry_number + 1,
                policy.max_retries,
                delay,
            )
            await policy.sleep(delay)
            retry_number += 1


# --- Error mapping -------------------------------------------------------------


def safe_code(value: object) -> str | None:
    """`value` if it is a short machine-readable code (safe to log), else None."""
    if isinstance(value, str) and _SAFE_CODE.match(value):
        return value
    return None


def error_for_status(
    provider: str,
    status_code: int,
    *,
    error_type: str | None = None,
    request_id: str | None = None,
) -> ProviderError:
    """Map an HTTP status from a provider API to the error taxonomy."""
    parts = [f"HTTP {status_code}"]
    if code := safe_code(error_type):
        parts.append(code)
    if rid := safe_code(request_id):
        parts.append(f"request_id={rid}")
    where = ", ".join(parts)
    if status_code in (401, 403):
        return ProviderAuthError(f"{provider}: credentials were rejected ({where})")
    if status_code == 429:
        return ProviderRateLimitError(f"{provider}: rate limited ({where})")
    if status_code == 408 or status_code >= 500:
        return ProviderUnavailableError(f"{provider}: service unavailable ({where})")
    hint = "; check the model name and endpoint" if status_code == 404 else ""
    return ProviderResponseError(f"{provider}: request rejected ({where}){hint}")


def map_provider_exception(provider: str, exc: BaseException) -> ProviderError | None:
    """Translate an SDK / HTTP-client exception, or return None if it is not one.

    Order matters: timeouts are connection errors in both SDKs, and status
    errors are checked before the generic SDK base classes.
    """
    if isinstance(exc, ProviderError):
        return exc
    # Anthropic SDK
    if isinstance(exc, anthropic.APIStatusError):
        return error_for_status(
            provider,
            exc.status_code,
            error_type=exc.type,
            request_id=exc.request_id,
        )
    if isinstance(exc, anthropic.APITimeoutError):
        return ProviderUnavailableError(f"{provider}: request timed out")
    if isinstance(exc, anthropic.APIConnectionError):
        return ProviderUnavailableError(f"{provider}: connection failed")
    if isinstance(exc, anthropic.APIError):
        return ProviderResponseError(f"{provider}: unusable response from the API")
    # OpenAI SDK (also used for OpenAI-compatible endpoints)
    if isinstance(exc, openai.APIStatusError):
        return error_for_status(
            provider,
            exc.status_code,
            error_type=exc.code or exc.type,
            request_id=exc.request_id,
        )
    if isinstance(exc, openai.APITimeoutError):
        return ProviderUnavailableError(f"{provider}: request timed out")
    if isinstance(exc, openai.APIConnectionError):
        return ProviderUnavailableError(f"{provider}: connection failed")
    if isinstance(exc, openai.APIError):
        return ProviderResponseError(f"{provider}: unusable response from the API")
    # Raw HTTP clients (httpx for our own calls; httpx2 is what both SDKs use)
    if isinstance(exc, httpx.HTTPStatusError | httpx2.HTTPStatusError):
        return error_for_status(provider, exc.response.status_code)
    if isinstance(exc, httpx.TimeoutException | httpx2.TimeoutException):
        return ProviderUnavailableError(f"{provider}: request timed out")
    if isinstance(exc, httpx.TransportError | httpx2.TransportError):
        return ProviderUnavailableError(f"{provider}: connection failed")
    return None


SDK_EXCEPTIONS: tuple[type[BaseException], ...] = (
    anthropic.APIError,
    openai.APIError,
    httpx.HTTPError,
    httpx2.HTTPError,
)
"""Exception types `map_provider_exception` knows how to translate."""
