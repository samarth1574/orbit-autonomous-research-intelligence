"""HTTP-level authentication rules (no database: identity resolution only)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth.dependencies import authenticate
from app.auth.principal import VerifiedIdentity
from app.core.config import Settings
from app.core.ratelimit import TokenBucketLimiter
from app.main import create_app


def _with_identity_route(app: FastAPI) -> FastAPI:
    @app.get("/api/_test/identity")
    async def identity(
        identity: Annotated[VerifiedIdentity, Depends(authenticate)],
    ) -> dict[str, str]:
        return {"provider": identity.provider.value, "external_id": identity.external_id}

    return app


@pytest.fixture
def dev_client(make_settings: Callable[..., Settings]) -> Iterator[TestClient]:
    app = _with_identity_route(create_app(make_settings(dev_auth_enabled=True)))
    with TestClient(app) as client:
        yield client


@pytest.fixture
def strict_client(make_settings: Callable[..., Settings]) -> Iterator[TestClient]:
    app = _with_identity_route(create_app(make_settings(dev_auth_enabled=False)))
    with TestClient(app) as client:
        yield client


def test_dev_identity_is_accepted_when_explicitly_enabled(dev_client: TestClient) -> None:
    response = dev_client.get("/api/_test/identity", headers={"X-Dev-User": "dev-alice"})
    assert response.status_code == 200
    assert response.json() == {"provider": "dev", "external_id": "dev-alice"}


def test_dev_identity_is_ignored_when_disabled(strict_client: TestClient) -> None:
    response = strict_client.get("/api/_test/identity", headers={"X-Dev-User": "dev-alice"})
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthenticated"


@pytest.mark.parametrize("name", ["", "A", "x", "../etc", "has space", "a" * 80])
def test_malformed_dev_identity_is_rejected(dev_client: TestClient, name: str) -> None:
    response = dev_client.get("/api/_test/identity", headers={"X-Dev-User": name})
    assert response.status_code == 401


def test_bearer_token_takes_precedence_and_fails_without_clerk(dev_client: TestClient) -> None:
    response = dev_client.get(
        "/api/_test/identity",
        headers={"Authorization": "Bearer abc.def.ghi", "X-Dev-User": "dev-alice"},
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Basic dXNlcjpwdw=="},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer x"},
    ],
)
def test_every_rejection_has_the_same_body(
    strict_client: TestClient, headers: dict[str, str]
) -> None:
    response = strict_client.get("/api/_test/identity", headers=headers)
    assert response.status_code == 401
    error = response.json()["error"]
    assert {key: error[key] for key in ("code", "message")} == {
        "code": "unauthenticated",
        "message": "Authentication is required.",
    }
    assert "details" not in error


def test_token_bucket_allows_capacity_then_reports_retry_after() -> None:
    now = [0.0]
    limiter = TokenBucketLimiter(capacity=3, per_seconds=3, clock=lambda: now[0])
    assert [limiter.acquire("u") for _ in range(3)] == [None, None, None]
    assert limiter.acquire("u") == 1
    assert limiter.acquire("other") is None  # buckets are per key
    now[0] = 1.0
    assert limiter.acquire("u") is None  # one token refilled after a second
