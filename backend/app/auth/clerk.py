"""Clerk session JWT verification (ADR 0003, security model §7.4).

Checks, in order: header parses; `alg` is RS256 (asymmetric only — `none` and
HMAC are rejected); `kid` present and found in the JWKS; signature; `exp`,
`iat`, `iss` and `sub` required, `nbf` honoured, with a small leeway; `azp`
is one of `CLERK_AUTHORIZED_PARTIES`. Clerk session tokens carry no `aud`, so
the authorized-party check is the audience control.

Every failure raises `TokenRejected` with an internal reason that is logged
without the token; callers turn it into one identical `401` body.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from typing import Any

import httpx
import jwt
from jwt import PyJWK

from app.auth.principal import VerifiedIdentity
from app.models.identity import AuthProvider

logger = logging.getLogger("orbit.auth")

ALGORITHM = "RS256"


class TokenRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class JWKSCache:
    """Caches signing keys by `kid`; refetches when stale or on an unknown `kid`.

    Unknown-`kid` refetches are rate limited so a flood of forged tokens
    cannot hammer the JWKS endpoint. If a refresh fails, previously cached
    keys stay in use (Clerk session tokens are short-lived).
    """

    def __init__(
        self,
        jwks_url: str,
        http: httpx.AsyncClient,
        ttl_seconds: float = 3600,
        min_refresh_interval_seconds: float = 30,
    ) -> None:
        self._url = jwks_url
        self._http = http
        self._ttl = ttl_seconds
        self._min_interval = min_refresh_interval_seconds
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at = float("-inf")
        self._last_attempt = float("-inf")
        self._lock = asyncio.Lock()

    async def get_key(self, kid: str) -> PyJWK | None:
        if kid in self._keys and not self._stale():
            return self._keys[kid]
        async with self._lock:
            # At most one refresh attempt per interval, also while the cache is stale:
            # during a JWKS outage requests must not queue behind one 5-second fetch
            # each. Cached keys stay in use until a refresh works.
            if (kid not in self._keys or self._stale()) and (
                time.monotonic() - self._last_attempt >= self._min_interval
            ):
                await self._refresh()
        return self._keys.get(kid)

    def _stale(self) -> bool:
        return time.monotonic() - self._fetched_at >= self._ttl

    async def _refresh(self) -> None:
        self._last_attempt = time.monotonic()
        try:
            response = await self._http.get(self._url, timeout=5.0)
            response.raise_for_status()
            data: Any = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("jwks refresh failed", extra={"error_type": type(exc).__name__})
            return
        keys: dict[str, PyJWK] = {}
        for jwk in data.get("keys", []) if isinstance(data, dict) else []:
            if not isinstance(jwk, dict) or jwk.get("kty") != "RSA":
                continue
            kid = jwk.get("kid")
            if not isinstance(kid, str) or jwk.get("use", "sig") != "sig":
                continue
            try:
                keys[kid] = PyJWK.from_dict(jwk, algorithm=ALGORITHM)
            except jwt.PyJWTError:
                continue
        if keys:
            self._keys = keys
            self._fetched_at = time.monotonic()


class ClerkVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        authorized_parties: Sequence[str],
        jwks: JWKSCache,
        leeway_seconds: int = 30,
    ) -> None:
        self._issuer = issuer
        self._authorized_parties = frozenset(authorized_parties)
        self._jwks = jwks
        self._leeway = leeway_seconds

    async def verify(self, token: str) -> VerifiedIdentity:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise TokenRejected("malformed") from exc
        if header.get("alg") != ALGORITHM:
            raise TokenRejected("algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise TokenRejected("missing_kid")
        key = await self._jwks.get_key(kid)
        if key is None:
            raise TokenRejected("unknown_kid")
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key=key.key,
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
            )
        except jwt.ExpiredSignatureError as exc:
            raise TokenRejected("expired") from exc
        except jwt.ImmatureSignatureError as exc:
            raise TokenRejected("not_yet_valid") from exc
        except jwt.InvalidIssuerError as exc:
            raise TokenRejected("issuer") from exc
        except jwt.PyJWTError as exc:
            raise TokenRejected("invalid") from exc

        if claims.get("azp") not in self._authorized_parties:
            raise TokenRejected("authorized_party")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise TokenRejected("subject")

        return VerifiedIdentity(
            provider=AuthProvider.CLERK,
            external_id=subject,
            email=_optional_str(claims.get("email")),
            display_name=_optional_str(claims.get("name")),
            avatar_url=_optional_str(claims.get("image_url") or claims.get("picture")),
        )


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
