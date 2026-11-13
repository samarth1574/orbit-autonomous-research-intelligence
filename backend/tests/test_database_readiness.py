"""Exercises the real database readiness check against a port nothing listens on."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_unreachable_database_reports_unavailable_without_leaking_details(
    make_settings: Callable[..., Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    secret_password = "pw-" + "never-log-me"
    settings = make_settings(
        postgres_host="127.0.0.1",
        postgres_port=1,
        postgres_password=secret_password,
        db_connect_timeout_seconds=2,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}
    assert "127.0.0.1" not in response.text

    logs = capsys.readouterr().out
    assert "database ping failed" in logs
    assert secret_password not in logs
