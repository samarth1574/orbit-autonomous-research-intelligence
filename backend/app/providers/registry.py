"""Build providers from `Settings` (the only place adapters are chosen).

LLM
---
`build_llm_provider` returns None for `LLM_PROVIDER=deterministic` (the
default): deterministic mode uses no LLM and the role layer switches to
heuristic strategies. Live providers require `LLM_API_KEY`;
`openai_compatible` also requires `LLM_BASE_URL`. Errors name the variable,
never its value.

Per-role models (`model_for_role`) resolve in this order:

1. the role override (`PLANNER_MODEL`, `SYNTHESIS_MODEL`, `VERIFICATION_MODEL`);
2. `LLM_MODEL`;
3. for `LLM_PROVIDER=anthropic` only, the defaults in `DEFAULT_ANTHROPIC_MODELS`;
4. otherwise `ProviderNotConfiguredError`.

Default Anthropic models: every role defaults to **Claude Opus 5.5**
(`claude-opus-5-5`), Anthropic's current default model and the Opus tier
recommended for intelligence-sensitive work - planning, evidence synthesis
and claim verification all qualify, and verification must be at least as
careful as the synthesis it checks. The adapter sends `effort="high"` (Opus
5.5's API default is "medium"). Cheaper per-role models (for example
`claude-sonnet-5-5` or `claude-haiku-5-5` for verification) are a cost
decision to make after the Phase 11 evaluations, via the role variables.
Note: `ensure_safe_configuration` currently still requires `LLM_MODEL` (or
all three role models) for any live provider, so step 3 only applies to
settings that were not passed through that check.

Embeddings / reranker
---------------------
`build_embedding_provider` defaults to the offline `DeterministicHashEmbedding`.
`local` uses fastembed (`EMBEDDING_MODEL`, default `BAAI/bge-small-en-v1.5`);
`openai` needs `EMBEDDING_API_KEY` (model default `text-embedding-3-small`);
`openai_compatible` needs `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL` and
`EMBEDDING_MODEL`. Embedding keys are deliberately not shared with
`LLM_API_KEY`. `build_reranker` returns None unless `RERANKER_ENABLED`.

Retries (`LLM_MAX_RETRIES`) and timeouts (`LLM_TIMEOUT_SECONDS`) apply to all
remote calls, including remote embeddings.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from app.core.config import EmbeddingProviderKind, LLMProviderKind, RerankerKind, Settings
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import (
    EmbeddingProvider,
    LLMProvider,
    ModelRole,
    ProviderNotConfiguredError,
    Reranker,
)
from app.providers.embeddings import (
    DEFAULT_FASTEMBED_MODEL,
    DEFAULT_OPENAI_EMBEDDING_MODEL,
    DeterministicHashEmbedding,
    FastEmbedEmbedding,
    OpenAIEmbedding,
)
from app.providers.openai_provider import OpenAICompatibleProvider, OpenAIProvider
from app.providers.rerankers import (
    DEFAULT_CROSS_ENCODER_MODEL,
    FastEmbedCrossEncoderReranker,
    LexicalReranker,
)
from app.providers.retry import RetryPolicy

DEFAULT_ANTHROPIC_MODELS: Mapping[ModelRole, str] = MappingProxyType(
    {
        ModelRole.PLANNER: "claude-opus-5-5",
        ModelRole.SYNTHESIS: "claude-opus-5-5",
        ModelRole.VERIFICATION: "claude-opus-5-5",
    }
)

_ROLE_ENV = {
    ModelRole.PLANNER: "PLANNER_MODEL",
    ModelRole.SYNTHESIS: "SYNTHESIS_MODEL",
    ModelRole.VERIFICATION: "VERIFICATION_MODEL",
}


def retry_policy(settings: Settings) -> RetryPolicy:
    return RetryPolicy(max_retries=settings.llm_max_retries)


def _role_override(settings: Settings, role: ModelRole) -> str | None:
    match role:
        case ModelRole.PLANNER:
            return settings.planner_model
        case ModelRole.SYNTHESIS:
            return settings.synthesis_model
        case ModelRole.VERIFICATION:
            return settings.verification_model


def model_for_role(settings: Settings, role: ModelRole) -> str:
    """Model id for `role`; see the module docstring for the resolution order."""
    if settings.llm_provider is LLMProviderKind.DETERMINISTIC:
        raise ProviderNotConfiguredError(
            "LLM_PROVIDER=deterministic uses no language model; there is no model for "
            f"role {role.value}"
        )
    override = _role_override(settings, role)
    if override:
        return override
    if settings.llm_model:
        return settings.llm_model
    if settings.llm_provider is LLMProviderKind.ANTHROPIC:
        return DEFAULT_ANTHROPIC_MODELS[role]
    raise ProviderNotConfiguredError(
        f"no model configured for role {role.value}: set {_ROLE_ENV[role]} or LLM_MODEL "
        f"(LLM_PROVIDER={settings.llm_provider.value})"
    )


def _require(value: str | None, variable: str, context: str) -> str:
    if not value:
        raise ProviderNotConfiguredError(f"{variable} is required when {context}")
    return value


def build_llm_provider(settings: Settings) -> LLMProvider | None:
    """The configured LLM provider, or None in deterministic mode."""
    kind = settings.llm_provider
    if kind is LLMProviderKind.DETERMINISTIC:
        return None
    context = f"LLM_PROVIDER={kind.value}"
    api_key = _require(
        settings.llm_api_key.get_secret_value() if settings.llm_api_key else None,
        "LLM_API_KEY",
        context,
    )
    policy = retry_policy(settings)
    timeout = settings.llm_timeout_seconds
    if kind is LLMProviderKind.ANTHROPIC:
        return AnthropicProvider(
            api_key=api_key,
            base_url=settings.llm_base_url,
            timeout_seconds=timeout,
            retry_policy=policy,
        )

    if kind is LLMProviderKind.OPENAI:
        return OpenAIProvider(
            api_key=api_key,
            base_url=settings.llm_base_url,
            timeout_seconds=timeout,
            retry_policy=policy,
        )
    base_url = _require(settings.llm_base_url, "LLM_BASE_URL", context)
    return OpenAICompatibleProvider(
        api_key=api_key,
        base_url=base_url,
        timeout_seconds=timeout,
        retry_policy=policy,
    )


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """The configured embedding provider (deterministic feature hashing by default)."""
    kind = settings.embedding_provider
    dimensions = settings.embedding_dimensions
    if kind is EmbeddingProviderKind.DETERMINISTIC:
        return DeterministicHashEmbedding(dimensions=dimensions)
    if kind is EmbeddingProviderKind.LOCAL:
        return FastEmbedEmbedding(
            model=settings.embedding_model or DEFAULT_FASTEMBED_MODEL,
            dimensions=dimensions,
            cache_dir=settings.storage_dir / "models",
        )

    context = f"EMBEDDING_PROVIDER={kind.value}"
    api_key = _require(
        settings.embedding_api_key.get_secret_value() if settings.embedding_api_key else None,
        "EMBEDDING_API_KEY",
        context,
    )
    if kind is EmbeddingProviderKind.OPENAI:
        return OpenAIEmbedding(
            api_key=api_key,
            model=settings.embedding_model or DEFAULT_OPENAI_EMBEDDING_MODEL,
            dimensions=dimensions,
            base_url=settings.embedding_base_url,
            timeout_seconds=settings.llm_timeout_seconds,
            retry_policy=retry_policy(settings),
        )
    return OpenAIEmbedding(
        api_key=api_key,
        model=_require(settings.embedding_model, "EMBEDDING_MODEL", context),
        dimensions=dimensions,
        base_url=_require(settings.embedding_base_url, "EMBEDDING_BASE_URL", context),
        compatible=True,
        timeout_seconds=settings.llm_timeout_seconds,
        retry_policy=retry_policy(settings),
    )


def build_reranker(settings: Settings) -> Reranker | None:
    """The configured reranker, or None when `RERANKER_ENABLED` is false."""
    if not settings.reranker_enabled:
        return None
    if settings.reranker_provider is RerankerKind.LEXICAL:
        return LexicalReranker()

    return FastEmbedCrossEncoderReranker(
        model=settings.reranker_model or DEFAULT_CROSS_ENCODER_MODEL,
        cache_dir=settings.storage_dir / "models",
    )
