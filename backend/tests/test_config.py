from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import AppEnv, ConfigurationError, Settings, ensure_safe_configuration
from app.main import create_app

SettingsFactory = Callable[..., Settings]


def _production(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "app_env": "production",
        "postgres_password": "a-real-password",
        "clerk_issuer": "https://clerk.example.test",
        "clerk_jwks_url": "https://clerk.example.test/.well-known/jwks.json",
        "clerk_authorized_parties": ["https://orbit.example.test"],
        "cors_allowed_origins": ["https://orbit.example.test"],
    }
    values.update(overrides)
    return values


def test_defaults_are_development_without_dev_auth() -> None:
    settings = Settings()
    assert settings.app_env is AppEnv.DEVELOPMENT
    assert settings.dev_auth_active is False


def test_comma_separated_lists_are_parsed_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://a.test, http://b.test")
    monkeypatch.setenv("CLERK_AUTHORIZED_PARTIES", "http://a.test")
    settings = Settings()
    assert settings.cors_allowed_origins == ["http://a.test", "http://b.test"]
    assert settings.clerk_authorized_parties == ["http://a.test"]


def test_empty_optional_values_are_treated_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLERK_ISSUER", "")
    monkeypatch.setenv("DATABASE_URL", "  ")
    settings = Settings()
    assert settings.clerk_issuer is None
    assert settings.database_url is None


@pytest.mark.parametrize("env", ["development", "test"])
def test_dev_auth_is_active_only_when_enabled_outside_production(
    make_settings: SettingsFactory, env: str
) -> None:
    assert make_settings(app_env=env, dev_auth_enabled=True).dev_auth_active is True
    assert make_settings(app_env=env, dev_auth_enabled=False).dev_auth_active is False


def test_valid_production_configuration_is_accepted() -> None:
    ensure_safe_configuration(Settings.model_validate(_production()))


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"dev_auth_enabled": True}, "DEV_AUTH_ENABLED"),
        ({"clerk_issuer": None}, "CLERK_ISSUER is required"),
        ({"clerk_issuer": "http://clerk.example.test"}, "CLERK_ISSUER must be an https URL"),
        ({"clerk_jwks_url": None}, "CLERK_JWKS_URL is required"),
        ({"clerk_authorized_parties": []}, "CLERK_AUTHORIZED_PARTIES is required"),
        ({"cors_allowed_origins": ["*"]}, "CORS_ALLOWED_ORIGINS"),
        ({"postgres_password": "CHANGE_ME"}, "placeholder value"),
    ],
)
def test_unsafe_production_configuration_is_refused(
    overrides: dict[str, Any], expected: str
) -> None:
    with pytest.raises(ConfigurationError, match=expected):
        ensure_safe_configuration(Settings.model_validate(_production(**overrides)))


def test_refusal_message_never_contains_secret_values() -> None:
    secret = "CHANGE_ME-" + "but-also-secret"
    with pytest.raises(ConfigurationError) as excinfo:
        ensure_safe_configuration(Settings.model_validate(_production(postgres_password=secret)))
    assert "but-also-secret" not in str(excinfo.value)


def test_create_app_refuses_unsafe_production_configuration() -> None:
    with pytest.raises(ConfigurationError):
        create_app(Settings.model_validate(_production(dev_auth_enabled=True)))


def test_validation_errors_do_not_echo_input_values() -> None:
    secret = "secret-" + "port-value"
    with pytest.raises(ValidationError) as excinfo:
        Settings.model_validate({"postgres_port": secret})
    assert secret not in str(excinfo.value)


def test_database_url_normalizes_driver_and_exposes_only_the_database_name(
    make_settings: SettingsFactory,
) -> None:
    settings = make_settings(database_url="postgresql://orbit:" + "pw" + "@db.internal:5432/orbit")
    url = settings.sqlalchemy_url()
    assert url.drivername == "postgresql+psycopg"
    assert settings.safe_database_target() == "orbit"


def test_api_docs_are_disabled_in_production() -> None:
    with TestClient(create_app(Settings.model_validate(_production()))) as client:
        assert client.get("/api/openapi.json").status_code == 404
        assert client.get("/api/docs").status_code == 404


def test_api_docs_are_available_outside_production(client: TestClient) -> None:
    assert client.get("/api/openapi.json").status_code == 200
