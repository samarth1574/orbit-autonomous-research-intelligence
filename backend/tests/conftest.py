"""Shared fixtures. Tests never need Docker, a database or network access."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app

_ENV_PREFIXES = (
    "APP_",
    "LOG_",
    "CORS_",
    "POSTGRES_",
    "DATABASE_",
    "DB_",
    "CLERK_",
    "DEV_AUTH",
    "OCR_",
    "TESSERACT_",
)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep the developer's real environment out of every test."""
    for name in list(os.environ):
        if name.upper().startswith(_ENV_PREFIXES):
            monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {"app_env": "test", "postgres_password": "test-password"}
        values.update(overrides)
        return Settings.model_validate(values)

    return factory


async def _always_ready() -> bool:
    return True


@pytest.fixture
def app(make_settings: Callable[..., Settings]) -> FastAPI:
    application = create_app(make_settings())
    application.state.readiness_checks = {"database": _always_ready}
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
