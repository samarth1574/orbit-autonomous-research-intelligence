"""Clerk JWT verification against locally generated RSA keys and a mock JWKS."""

from __future__ import annotations

import time
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.auth.clerk import ClerkVerifier, JWKSCache, TokenRejected
from app.models.identity import AuthProvider

ISSUER = "https://clerk.orbit.test"
PARTY = "http://localhost:5173"
JWKS_URL = "https://clerk.orbit.test/.well-known/jwks.json"


class KeyPair:
    def __init__(self, kid: str) -> None:
        self.kid = kid
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def jwk(self) -> dict[str, Any]:
        data: dict[str, Any] = RSAAlgorithm.to_jwk(self.private.public_key(), as_dict=True)
        data.update({"kid": self.kid, "use": "sig", "alg": "RS256"})
        return data

    def sign(self, *, headers: dict[str, Any] | None = None, **overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "sub": "user_123",
            "azp": PARTY,
            "iat": now,
            "nbf": now - 1,
            "exp": now + 60,
        }
        claims.update(overrides)
        claims = {key: value for key, value in claims.items() if value is not None}
        return jwt.encode(
            claims, self.private, algorithm="RS256", headers=headers or {"kid": self.kid}
        )


class FakeJWKS:
    def __init__(self, *pairs: KeyPair) -> None:
        self.pairs = list(pairs)
        self.requests = 0
        self.fail = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.fail:
            return httpx.Response(503)
        return httpx.Response(200, json={"keys": [pair.jwk() for pair in self.pairs]})


@pytest.fixture(scope="module")
def key_a() -> KeyPair:
    return KeyPair("kid-a")


@pytest.fixture(scope="module")
def key_b() -> KeyPair:
    return KeyPair("kid-b")


def make_verifier(fake: FakeJWKS, min_refresh: float = 30.0) -> ClerkVerifier:
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    cache = JWKSCache(JWKS_URL, client, min_refresh_interval_seconds=min_refresh)
    return ClerkVerifier(issuer=ISSUER, authorized_parties=[PARTY], jwks=cache)


async def _reason(verifier: ClerkVerifier, token: str) -> str:
    with pytest.raises(TokenRejected) as excinfo:
        await verifier.verify(token)
    return excinfo.value.reason


async def test_valid_token_yields_clerk_identity(key_a: KeyPair) -> None:
    verifier = make_verifier(FakeJWKS(key_a))
    identity = await verifier.verify(key_a.sign(email="a@example.test", name="Ada"))
    assert identity.provider is AuthProvider.CLERK
    assert identity.external_id == "user_123"
    assert identity.email == "a@example.test"
    assert identity.display_name == "Ada"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"exp": int(time.time()) - 120, "iat": int(time.time()) - 300}, "expired"),
        ({"nbf": int(time.time()) + 600}, "not_yet_valid"),
        ({"iss": "https://evil.test"}, "issuer"),
        ({"azp": "https://evil.test"}, "authorized_party"),
        ({"azp": None}, "authorized_party"),
        ({"sub": None}, "invalid"),
        ({"exp": None}, "invalid"),
    ],
)
async def test_invalid_claims_are_rejected(
    key_a: KeyPair, overrides: dict[str, Any], reason: str
) -> None:
    verifier = make_verifier(FakeJWKS(key_a))
    assert await _reason(verifier, key_a.sign(**overrides)) == reason


async def test_hmac_and_none_algorithms_are_rejected(key_a: KeyPair) -> None:
    verifier = make_verifier(FakeJWKS(key_a))
    claims = {"iss": ISSUER, "sub": "x", "azp": PARTY, "exp": int(time.time()) + 60}
    hmac_token = jwt.encode(
        claims, "shared-" + "s" * 40, algorithm="HS256", headers={"kid": "kid-a"}
    )
    none_token = jwt.encode(claims, "", algorithm="none", headers={"kid": "kid-a"})
    assert await _reason(verifier, hmac_token) == "algorithm"
    assert await _reason(verifier, none_token) == "algorithm"


async def test_tampered_signature_is_rejected(key_a: KeyPair) -> None:
    verifier = make_verifier(FakeJWKS(key_a))
    header, payload, signature = key_a.sign().split(".")
    forged = ".".join(
        [header, payload, signature[:-4] + ("AAAA" if signature[-4:] != "AAAA" else "BBBB")]
    )
    assert await _reason(verifier, forged) == "invalid"


async def test_missing_kid_and_malformed_tokens_are_rejected(key_a: KeyPair) -> None:
    verifier = make_verifier(FakeJWKS(key_a))
    assert await _reason(verifier, key_a.sign(headers={"typ": "JWT"})) == "missing_kid"
    assert await _reason(verifier, "not-a-jwt") == "malformed"


async def test_unknown_kid_refetches_at_most_once_per_interval(
    key_a: KeyPair, key_b: KeyPair
) -> None:
    fake = FakeJWKS(key_a)
    verifier = make_verifier(fake, min_refresh=30.0)
    assert await _reason(verifier, key_b.sign()) == "unknown_kid"
    assert await _reason(verifier, key_b.sign()) == "unknown_kid"
    assert fake.requests == 1  # the second unknown kid did not hammer the endpoint


async def test_key_rotation_is_picked_up_on_unknown_kid(key_a: KeyPair, key_b: KeyPair) -> None:
    fake = FakeJWKS(key_a)
    verifier = make_verifier(fake, min_refresh=0.0)
    await verifier.verify(key_a.sign())
    fake.pairs.append(key_b)
    identity = await verifier.verify(key_b.sign(sub="rotated"))
    assert identity.external_id == "rotated"
    assert fake.requests == 2


async def test_jwks_outage_rejects_tokens(key_a: KeyPair) -> None:
    fake = FakeJWKS(key_a)
    fake.fail = True
    verifier = make_verifier(fake)
    assert await _reason(verifier, key_a.sign()) == "unknown_kid"


async def test_stale_keys_keep_working_during_an_outage_with_one_fetch_per_interval(
    key_a: KeyPair,
) -> None:
    """Audit M11: once the cache is stale, an outage must not make every request wait
    on its own JWKS fetch; cached keys stay in use and refreshes stay rate limited."""
    fake = FakeJWKS(key_a)
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    cache = JWKSCache(JWKS_URL, client, ttl_seconds=0.0, min_refresh_interval_seconds=30.0)
    verifier = ClerkVerifier(issuer=ISSUER, authorized_parties=[PARTY], jwks=cache)
    await verifier.verify(key_a.sign())  # first fetch; with ttl 0 the cache is now stale
    fake.fail = True
    for _ in range(5):
        identity = await verifier.verify(key_a.sign())
        assert identity.external_id
    assert fake.requests == 1  # no refetch within the interval, despite staleness
