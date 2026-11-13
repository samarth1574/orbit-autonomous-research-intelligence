"""Application settings loaded from environment variables.

Every variable is documented in the repository's `.env.example`. Settings are
validated in two layers:

1. Field validation by pydantic. `hide_input_in_errors` keeps raw values (which
   may be secrets) out of validation error messages.
2. `ensure_safe_configuration`, which refuses unsafe combinations, most
   importantly anything insecure when `APP_ENV=production`. Its messages name
   settings but never include their values.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

PLACEHOLDER = "CHANGE_ME"
_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class ConfigurationError(RuntimeError):
    """Raised when settings are unsafe or inconsistent. Never contains secret values."""


def _split_csv(value: Any) -> Any:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=None,
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    # --- Application -----------------------------------------------------------
    app_env: AppEnv = AppEnv.DEVELOPMENT
    log_level: str = "INFO"
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )

    # --- Database ----------------------------------------------------------------
    postgres_user: str = "orbit"
    postgres_password: SecretStr = SecretStr(PLACEHOLDER)
    postgres_db: str = "orbit"
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    database_url: SecretStr | None = None
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=5, ge=0, le=100)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)

    # --- Authentication ------------------------------------------------------------
    clerk_secret_key: SecretStr | None = None
    clerk_issuer: str | None = None
    clerk_jwks_url: str | None = None
    clerk_authorized_parties: Annotated[list[str], NoDecode] = Field(default_factory=list)
    dev_auth_enabled: bool = False

    @field_validator("cors_allowed_origins", "clerk_authorized_parties", mode="before")
    @classmethod
    def _parse_csv(cls, value: Any) -> Any:
        return _split_csv(value)

    @field_validator(
        "database_url", "clerk_secret_key", "clerk_issuer", "clerk_jwks_url", mode="before"
    )
    @classmethod
    def _empty_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> Any:
        if isinstance(value, str):
            level = value.strip().upper()
            if level not in _LOG_LEVELS:
                raise ValueError("unsupported log level")
            return level
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnv.PRODUCTION

    @property
    def dev_auth_active(self) -> bool:
        """Dev identity is honoured only outside production and only when explicitly enabled."""
        return self.dev_auth_enabled and self.app_env in {AppEnv.DEVELOPMENT, AppEnv.TEST}

    def sqlalchemy_url(self) -> URL:
        """Async SQLAlchemy URL (psycopg 3). Never log the result; use `safe_database_target`."""
        if self.database_url is not None:
            url = make_url(self.database_url.get_secret_value())
            if url.drivername in {"postgresql", "postgres"}:
                url = url.set(drivername="postgresql+psycopg")
            return url
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    def safe_database_target(self) -> str:
        """Database name only — safe for logs; no host, user or password."""
        return self.sqlalchemy_url().database or "<unset>"


def ensure_safe_configuration(settings: Settings) -> None:
    """Refuse unsafe configuration. Messages list setting names, never values."""
    problems: list[str] = []

    if settings.dev_auth_enabled and not settings.dev_auth_active:
        problems.append("DEV_AUTH_ENABLED is only allowed when APP_ENV is development or test")

    if settings.is_production:
        if not settings.clerk_issuer:
            problems.append("CLERK_ISSUER is required in production")
        elif not settings.clerk_issuer.startswith("https://"):
            problems.append("CLERK_ISSUER must be an https URL in production")
        if not settings.clerk_jwks_url:
            problems.append("CLERK_JWKS_URL is required in production")
        elif not settings.clerk_jwks_url.startswith("https://"):
            problems.append("CLERK_JWKS_URL must be an https URL in production")
        if not settings.clerk_authorized_parties:
            problems.append("CLERK_AUTHORIZED_PARTIES is required in production")
        if "*" in settings.cors_allowed_origins:
            problems.append("CORS_ALLOWED_ORIGINS must not contain '*' in production")
        if _contains_placeholder(settings):
            problems.append(f"placeholder value {PLACEHOLDER} found in a secret setting")

    if problems:
        raise ConfigurationError("Unsafe configuration: " + "; ".join(problems))


def _contains_placeholder(settings: Settings) -> bool:
    secrets = [settings.postgres_password, settings.database_url, settings.clerk_secret_key]
    return any(s is not None and PLACEHOLDER in s.get_secret_value() for s in secrets)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings from the environment (cached)."""
    return Settings()
