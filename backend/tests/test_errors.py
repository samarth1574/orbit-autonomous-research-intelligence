from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.errors import AppError, ErrorCode

# Kept out of the `raise` line so the traceback's source excerpt cannot contain it.
_FAKE_PASSWORD = "hun" + "ter2"


class _Payload(BaseModel):
    objective: str = Field(min_length=5)
    count: int


@pytest.fixture
def error_client(app: FastAPI) -> Iterator[TestClient]:
    @app.post("/api/_test/validate")
    async def validate(payload: _Payload) -> dict[str, str]:
        return {"objective": payload.objective}

    @app.get("/api/_test/boom")
    async def boom() -> None:
        raise RuntimeError(f"database password={_FAKE_PASSWORD} leaked")

    @app.get("/api/_test/conflict")
    async def conflict() -> None:
        raise AppError(ErrorCode.CONFLICT, 409, "Task cannot be cancelled.")

    with TestClient(app) as client:
        yield client


def test_unknown_route_uses_error_envelope(error_client: TestClient) -> None:
    response = error_client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "Resource not found.",
            "request_id": response.headers["X-Request-ID"],
        }
    }


def test_wrong_method_uses_error_envelope(error_client: TestClient) -> None:
    response = error_client.post("/api/health")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_validation_error_names_fields_without_echoing_input(error_client: TestClient) -> None:
    sensitive = "sensitive-" + "input-value"
    response = error_client.post(
        "/api/_test/validate", json={"objective": "abc", "count": sensitive}
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    fields = {detail["field"] for detail in error["details"]}
    assert fields == {"body.objective", "body.count"}
    assert sensitive not in response.text
    assert "abc" not in json.dumps(error["details"])


def test_unhandled_exception_returns_generic_500_and_redacted_log(
    error_client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = error_client.get("/api/_test/boom")
    assert response.status_code == 500
    error = response.json()["error"]
    assert error == {
        "code": "internal_error",
        "message": "An unexpected error occurred.",
        "request_id": response.headers["X-Request-ID"],
    }
    assert "hunter2" not in response.text

    logs = capsys.readouterr().out
    assert "unhandled error" in logs
    assert "hunter2" not in logs
    assert "[REDACTED]" in logs


def test_app_error_maps_to_its_status_and_safe_message(error_client: TestClient) -> None:
    response = error_client.get("/api/_test/conflict")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"
    assert response.json()["error"]["message"] == "Task cannot be cancelled."


async def test_body_limit_rejects_a_declared_oversized_body_before_reading() -> None:
    """Audit M1: Content-Length above the limit is refused without reading the body."""
    from app.core.body_limit import BodySizeLimitMiddleware

    reads = {"n": 0}
    sent: list[dict[str, object]] = []

    async def app(scope: object, receive: object, send: object) -> None:
        raise AssertionError("the application must not run")

    async def receive() -> dict[str, object]:
        reads["n"] += 1
        return {"type": "http.request", "body": b"x", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    middleware = BodySizeLimitMiddleware(app, max_bytes=10)
    scope = {"type": "http", "headers": [(b"content-length", b"1000")]}
    await middleware(scope, receive, send)  # type: ignore[arg-type]
    assert sent[0]["status"] == 413
    assert b"payload_too_large" in sent[1]["body"]  # type: ignore[operator]
    assert reads["n"] == 0
