from __future__ import annotations

import re

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import __version__


def test_health_returns_minimal_liveness_payload(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "orbit-api", "version": __version__}


def test_request_id_is_generated_when_missing(client: TestClient) -> None:
    response = client.get("/api/health")
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


def test_valid_incoming_request_id_is_kept(client: TestClient) -> None:
    response = client.get("/api/health", headers={"X-Request-ID": "trace-1234abcd"})
    assert response.headers["X-Request-ID"] == "trace-1234abcd"


def test_malformed_incoming_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/health", headers={"X-Request-ID": "<script>alert(1)</script>"})
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def _not_ready() -> bool:
    return False


async def _raises() -> bool:
    raise RuntimeError("connection to db.internal:5432 failed for user orbit")


def test_ready_when_every_check_passes(client: TestClient) -> None:
    response = client.get("/api/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}


def test_not_ready_when_a_check_fails(app: FastAPI, client: TestClient) -> None:
    app.state.readiness_checks = {"database": _not_ready}
    response = client.get("/api/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}


def test_not_ready_when_a_check_raises_and_hides_the_exception(
    app: FastAPI, client: TestClient
) -> None:
    app.state.readiness_checks = {"database": _raises}
    response = client.get("/api/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}
    assert "db.internal" not in response.text
