"""Liveness and readiness endpoints.

`/api/health` says the process is up and reveals nothing about configuration.
`/api/ready` runs the registered readiness checks (database today) and reports
only `ok` / `unavailable` per check, never hostnames, URLs or exception text.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import __version__
from app.schemas.health import HealthResponse, ReadinessResponse

logger = logging.getLogger("orbit.health")

router = APIRouter(prefix="/api", tags=["health"])

ReadinessCheck = Callable[[], Awaitable[bool]]


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", service="orbit-api", version=__version__)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "A dependency is unavailable"}},
)
async def ready(request: Request) -> JSONResponse:
    checks: dict[str, ReadinessCheck] = request.app.state.readiness_checks
    names = list(checks)
    outcomes = await asyncio.gather(*(checks[name]() for name in names), return_exceptions=True)
    results: dict[str, str] = {}
    for name, outcome in zip(names, outcomes, strict=True):
        if isinstance(outcome, BaseException):
            logger.warning(
                "readiness check raised",
                extra={"check": name, "error_type": type(outcome).__name__},
            )
            results[name] = "unavailable"
        else:
            results[name] = "ok" if outcome is True else "unavailable"
    is_ready = all(value == "ok" for value in results.values())
    body = ReadinessResponse.model_validate(
        {"status": "ready" if is_ready else "not_ready", "checks": results}
    )
    return JSONResponse(body.model_dump(), status_code=200 if is_ready else 503)
