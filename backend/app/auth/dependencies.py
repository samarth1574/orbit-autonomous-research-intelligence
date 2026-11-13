"""FastAPI dependencies: authenticate the request, then resolve the principal.

A bearer token always takes precedence. The dev identity header is consulted
only when no `Authorization` header is present and dev auth is active. Every
failure produces the same `401` body; the reason is logged without the token.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.clerk import ClerkVerifier, TokenRejected
from app.auth.dev import DEV_USER_HEADER, parse_dev_identity
from app.auth.principal import Principal, VerifiedIdentity
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.core.ratelimit import TokenBucketLimiter
from app.db.session import get_session
from app.services.identity import provision_principal

logger = logging.getLogger("orbit.auth")


def _unauthenticated() -> AppError:
    return AppError(ErrorCode.UNAUTHENTICATED, 401, headers={"WWW-Authenticate": "Bearer"})


async def authenticate(request: Request) -> VerifiedIdentity:
    settings: Settings = request.app.state.settings
    authorization = request.headers.get("authorization")
    if authorization is not None:
        scheme, _, token = authorization.partition(" ")
        verifier: ClerkVerifier | None = request.app.state.clerk_verifier
        if scheme.lower() != "bearer" or not token.strip() or verifier is None:
            logger.info("authentication rejected", extra={"reason": "bad_authorization_header"})
            raise _unauthenticated()
        try:
            return await verifier.verify(token.strip())
        except TokenRejected as exc:
            logger.info("authentication rejected", extra={"reason": exc.reason})
            raise _unauthenticated() from None

    if settings.dev_auth_active:
        raw = request.headers.get(DEV_USER_HEADER)
        identity = parse_dev_identity(raw) if raw else None
        if identity is not None:
            return identity

    logger.info("authentication rejected", extra={"reason": "no_credentials"})
    raise _unauthenticated()


async def get_principal(
    request: Request,
    identity: Annotated[VerifiedIdentity, Depends(authenticate)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Principal:
    principal = await provision_principal(session, identity)
    limiter: TokenBucketLimiter = request.app.state.request_limiter
    retry_after = limiter.acquire(str(principal.user_id))
    if retry_after is not None:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            429,
            details=[{"field": "", "issue": "request_rate"}],
            headers={"Retry-After": str(retry_after)},
        )
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
