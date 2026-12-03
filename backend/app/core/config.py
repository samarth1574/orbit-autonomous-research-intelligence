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
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

PLACEHOLDER = "CHANGE_ME"
_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LLMProviderKind(StrEnum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    OPENAI_COMPATIBLE = "openai_compatible"
    DETERMINISTIC = "deterministic"


class EmbeddingProviderKind(StrEnum):
    DETERMINISTIC = "deterministic"  # feature hashing; offline, lexical only
    LOCAL = "local"  # fastembed ONNX model (extra: local-ml)
    OPENAI = "openai"
    OPENAI_COMPATIBLE = "openai_compatible"


class RerankerKind(StrEnum):
    LEXICAL = "lexical"  # deterministic term-overlap scorer
    LOCAL = "local"  # fastembed cross-encoder (extra: local-ml)


class OcrEngineKind(StrEnum):
    TESSERACT = "tesseract"  # the `tesseract` binary (apt: tesseract-ocr; brew: tesseract)
    NONE = "none"  # no OCR: scanned pages fail with `ocr_unavailable`


_REPO_ROOT = Path(__file__).resolve().parents[3]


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
    clerk_jwks_cache_seconds: int = Field(default=3600, ge=60, le=86400)
    dev_auth_enabled: bool = False

    # --- Model providers (see docs/decisions/0004) ---------------------------------
    llm_provider: LLMProviderKind = LLMProviderKind.DETERMINISTIC
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    planner_model: str | None = None
    synthesis_model: str | None = None
    verification_model: str | None = None
    llm_timeout_seconds: float = Field(default=180.0, gt=0, le=900)
    llm_max_retries: int = Field(default=3, ge=0, le=8)

    embedding_provider: EmbeddingProviderKind = EmbeddingProviderKind.DETERMINISTIC
    embedding_model: str | None = None
    embedding_api_key: SecretStr | None = None
    embedding_base_url: str | None = None
    embedding_dimensions: int = Field(default=384, ge=8, le=2000)

    reranker_enabled: bool = False
    reranker_provider: RerankerKind = RerankerKind.LEXICAL
    reranker_model: str | None = None

    # --- RAG -----------------------------------------------------------------------
    storage_dir: Path = Field(default_factory=lambda: _REPO_ROOT / "var")
    max_upload_mb: int = Field(default=25, ge=1, le=200)
    chunk_size_words: int = Field(default=220, ge=50, le=2000)
    chunk_overlap_words: int = Field(default=40, ge=0, le=500)

    # --- OCR (scanned PDFs and images; docs/document-ai.md) ---------------------------
    ocr_engine: OcrEngineKind = OcrEngineKind.TESSERACT
    tesseract_cmd: str = "tesseract"
    # Tesseract language packs joined with "+", e.g. "eng" or "eng+spa".
    ocr_languages: str = Field(default="eng", pattern=r"^[a-z_]{3,16}(\+[a-z_]{3,16}){0,4}$")
    # Tesseract page segmentation mode. 4 (one column of variable-size lines) and 3
    # (automatic) measured about equal on forms, 6 clearly worse (ocr-sweep).
    ocr_page_segmentation_mode: int = Field(default=4, ge=1, le=13)
    # Median filter against scan speckle: 0 (off), 3 or 5 (see the preprocessing sweep).
    ocr_median_filter: Literal[0, 3, 5] = 3
    ocr_dpi: int = Field(default=300, ge=72, le=600)
    ocr_max_pages: int = Field(default=50, ge=1, le=500)
    ocr_timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    # A PDF page with fewer extractable characters than this is treated as scanned.
    ocr_min_page_chars: int = Field(default=25, ge=0, le=10_000)
    # Pages whose mean word confidence is below this are flagged in the metadata.
    ocr_low_confidence: float = Field(default=0.6, ge=0, le=1)

    # --- Research tools --------------------------------------------------------------
    academic_search_enabled: bool = True
    web_search_provider: str | None = None
    web_search_api_key: SecretStr | None = None
    semantic_scholar_api_key: SecretStr | None = None

    @field_validator("cors_allowed_origins", "clerk_authorized_parties", mode="before")
    @classmethod
    def _parse_csv(cls, value: Any) -> Any:
        return _split_csv(value)

    @field_validator(
        "database_url",
        "clerk_secret_key",
        "clerk_issuer",
        "clerk_jwks_url",
        "llm_model",
        "llm_api_key",
        "llm_base_url",
        "planner_model",
        "synthesis_model",
        "verification_model",
        "embedding_model",
        "embedding_api_key",
        "embedding_base_url",
        "reranker_model",
        "web_search_provider",
        "web_search_api_key",
        "semantic_scholar_api_key",
        mode="before",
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

    if settings.chunk_overlap_words >= settings.chunk_size_words:
        problems.append("CHUNK_OVERLAP_WORDS must be smaller than CHUNK_SIZE_WORDS")

    live_llm = settings.llm_provider is not LLMProviderKind.DETERMINISTIC
    needs_model = live_llm and settings.llm_provider is not LLMProviderKind.ANTHROPIC
    if needs_model and not (settings.llm_model or _all_role_models(settings)):
        problems.append("LLM_MODEL (or every per-role model) is required for this LLM provider")
    if settings.llm_provider is LLMProviderKind.OPENAI_COMPATIBLE and not settings.llm_base_url:
        problems.append("LLM_BASE_URL is required when LLM_PROVIDER=openai_compatible")
    if (
        settings.embedding_provider is EmbeddingProviderKind.OPENAI_COMPATIBLE
        and not settings.embedding_base_url
    ):
        problems.append("EMBEDDING_BASE_URL is required when EMBEDDING_PROVIDER=openai_compatible")

    if problems:
        raise ConfigurationError("Unsafe configuration: " + "; ".join(problems))


def _all_role_models(settings: Settings) -> bool:
    return bool(settings.planner_model and settings.synthesis_model and settings.verification_model)


def _contains_placeholder(settings: Settings) -> bool:
    # POSTGRES_PASSWORD only matters when DATABASE_URL is not given (audit L5).
    secrets = [
        settings.postgres_password if settings.database_url is None else None,
        settings.database_url,
        settings.clerk_secret_key,
        settings.llm_api_key,
        settings.embedding_api_key,
        settings.web_search_api_key,
    ]
    return any(s is not None and PLACEHOLDER in s.get_secret_value() for s in secrets)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings from the environment (cached)."""
    return Settings()
