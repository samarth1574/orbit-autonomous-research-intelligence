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
        ({"cors_allowed_origins": ["https://orbit.example.test", "*"]}, "CORS_ALLOWED_ORIGINS"),
        (
            {"clerk_jwks_url": "http://clerk.example.test/jwks"},
            "CLERK_JWKS_URL must be an https URL",
        ),
        ({"postgres_password": "CHANGE_ME"}, "placeholder value"),
        ({"database_url": "postgresql://orbit:CHANGE_ME@db:5432/orbit"}, "placeholder value"),
        ({"llm_api_key": "CHANGE_ME"}, "placeholder value"),
    ],
)
def test_unsafe_production_configuration_is_refused(
    overrides: dict[str, Any], expected: str
) -> None:
    with pytest.raises(ConfigurationError, match=expected):
        ensure_safe_configuration(Settings.model_validate(_production(**overrides)))


def test_production_refuses_a_missing_database_password() -> None:
    # Neither POSTGRES_PASSWORD nor DATABASE_URL set: the built-in placeholder is refused.
    values = _production()
    del values["postgres_password"]
    with pytest.raises(ConfigurationError, match="placeholder value"):
        ensure_safe_configuration(Settings.model_validate(values))


def test_production_reports_every_problem_at_once() -> None:
    values = _production(dev_auth_enabled=True, cors_allowed_origins=["*"], clerk_issuer=None)
    with pytest.raises(ConfigurationError) as excinfo:
        ensure_safe_configuration(Settings.model_validate(values))
    message = str(excinfo.value)
    for name in ("DEV_AUTH_ENABLED", "CORS_ALLOWED_ORIGINS", "CLERK_ISSUER"):
        assert name in message


def test_production_from_environment_refuses_dev_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    # The same refusal through real environment variables, as a deployment sets them.
    for name, value in {
        "APP_ENV": "production",
        "DEV_AUTH_ENABLED": "true",
        "POSTGRES_PASSWORD": "a-real-password",
        "CLERK_ISSUER": "https://clerk.example.test",
        "CLERK_JWKS_URL": "https://clerk.example.test/.well-known/jwks.json",
        "CLERK_AUTHORIZED_PARTIES": "https://orbit.example.test",
        "CORS_ALLOWED_ORIGINS": "https://orbit.example.test",
    }.items():
        monkeypatch.setenv(name, value)
    settings = Settings()
    assert settings.dev_auth_active is False  # never honoured in production, even if enabled
    with pytest.raises(ConfigurationError, match="DEV_AUTH_ENABLED"):
        create_app(settings)


async def test_worker_refuses_unsafe_production_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.workers import __main__ as worker_main

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEV_AUTH_ENABLED", "true")
    monkeypatch.setenv("POSTGRES_PASSWORD", "a-real-password")
    opened: list[str] = []
    monkeypatch.setattr(worker_main, "Database", lambda *_: opened.append("database"))
    with pytest.raises(ConfigurationError, match="DEV_AUTH_ENABLED"):
        await worker_main.main()
    assert opened == []  # refused before connecting to anything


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


def test_production_with_only_a_database_url_is_accepted() -> None:
    """Audit L5: the POSTGRES_PASSWORD placeholder is irrelevant when DATABASE_URL is set."""
    values = _production()
    values.pop("postgres_password", None)
    values["database_url"] = "postgresql://orbit:password@db.internal:5432/orbit"
    ensure_safe_configuration(Settings.model_validate(values))
