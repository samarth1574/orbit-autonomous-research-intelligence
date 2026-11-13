from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.config import Settings
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import ModelRole, ProviderNotConfiguredError
from app.providers.embeddings import (
    DeterministicHashEmbedding,
    FastEmbedEmbedding,
    OpenAIEmbedding,
)
from app.providers.openai_provider import OpenAICompatibleProvider, OpenAIProvider
from app.providers.registry import (
    DEFAULT_ANTHROPIC_MODELS,
    build_embedding_provider,
    build_llm_provider,
    build_reranker,
    model_for_role,
    retry_policy,
)
from app.providers.rerankers import FastEmbedCrossEncoderReranker, LexicalReranker
from tests.providers.helpers import FAKE_ANTHROPIC_KEY, FAKE_OPENAI_KEY

SettingsFactory = Callable[..., Settings]


def test_deterministic_mode_has_no_llm_provider(make_settings: SettingsFactory) -> None:
    settings = make_settings()
    assert build_llm_provider(settings) is None
    with pytest.raises(ProviderNotConfiguredError, match="deterministic"):
        model_for_role(settings, ModelRole.PLANNER)


@pytest.mark.parametrize(
    ("provider", "extra", "expected"),
    [
        ("anthropic", {}, AnthropicProvider),
        ("openai", {}, OpenAIProvider),
        (
            "openai_compatible",
            {"llm_base_url": "https://nim.example.test/v1"},
            OpenAICompatibleProvider,
        ),
    ],
)
def test_live_llm_providers_are_built(
    make_settings: SettingsFactory, provider: str, extra: dict[str, str], expected: type
) -> None:
    settings = make_settings(llm_provider=provider, llm_api_key=FAKE_OPENAI_KEY, **extra)
    assert isinstance(build_llm_provider(settings), expected)


@pytest.mark.parametrize("provider", ["anthropic", "openai", "openai_compatible"])
def test_missing_llm_key_names_the_variable(make_settings: SettingsFactory, provider: str) -> None:
    settings = make_settings(llm_provider=provider, llm_base_url="https://x.example.test")
    with pytest.raises(
        ProviderNotConfiguredError, match=f"LLM_API_KEY is required when LLM_PROVIDER={provider}"
    ):
        build_llm_provider(settings)


def test_missing_base_url_error_never_contains_the_key(make_settings: SettingsFactory) -> None:
    settings = make_settings(llm_provider="openai_compatible", llm_api_key=FAKE_OPENAI_KEY)
    with pytest.raises(ProviderNotConfiguredError, match="LLM_BASE_URL") as raised:
        build_llm_provider(settings)
    assert FAKE_OPENAI_KEY not in str(raised.value)


def test_model_for_role_resolution(make_settings: SettingsFactory) -> None:
    settings = make_settings(
        llm_provider="openai", llm_model="gpt-4.1", verification_model="gpt-4.1-mini"
    )
    assert model_for_role(settings, ModelRole.PLANNER) == "gpt-4.1"
    assert model_for_role(settings, ModelRole.SYNTHESIS) == "gpt-4.1"
    assert model_for_role(settings, ModelRole.VERIFICATION) == "gpt-4.1-mini"


def test_model_for_role_missing_raises_for_non_anthropic(make_settings: SettingsFactory) -> None:
    settings = make_settings(llm_provider="openai_compatible", synthesis_model="llama")
    assert model_for_role(settings, ModelRole.SYNTHESIS) == "llama"
    with pytest.raises(ProviderNotConfiguredError, match="PLANNER_MODEL or LLM_MODEL"):
        model_for_role(settings, ModelRole.PLANNER)


def test_anthropic_role_defaults(make_settings: SettingsFactory) -> None:
    settings = make_settings(llm_provider="anthropic", planner_model="claude-sonnet-5-5")
    assert model_for_role(settings, ModelRole.PLANNER) == "claude-sonnet-5-5"
    assert model_for_role(settings, ModelRole.SYNTHESIS) == "claude-opus-5-5"
    assert model_for_role(settings, ModelRole.VERIFICATION) == "claude-opus-5-5"
    assert set(DEFAULT_ANTHROPIC_MODELS) == set(ModelRole)
    pinned = make_settings(llm_provider="anthropic", llm_model="claude-haiku-5-5")
    assert model_for_role(pinned, ModelRole.VERIFICATION) == "claude-haiku-5-5"


def test_retry_policy_follows_settings(make_settings: SettingsFactory) -> None:
    assert retry_policy(make_settings(llm_max_retries=5)).max_retries == 5
    provider = build_llm_provider(
        make_settings(llm_provider="anthropic", llm_api_key=FAKE_ANTHROPIC_KEY, llm_max_retries=0)
    )
    assert isinstance(provider, AnthropicProvider)


# --- embeddings ----------------------------------------------------------------------


def test_default_embedding_is_deterministic_with_configured_dimensions(
    make_settings: SettingsFactory,
) -> None:
    provider = build_embedding_provider(make_settings())
    assert isinstance(provider, DeterministicHashEmbedding)
    assert provider.dimensions == 384
    assert build_embedding_provider(make_settings(embedding_dimensions=128)).dimensions == 128


def test_openai_embeddings_require_their_own_key(make_settings: SettingsFactory) -> None:
    settings = make_settings(embedding_provider="openai", llm_api_key=FAKE_OPENAI_KEY)
    with pytest.raises(ProviderNotConfiguredError, match="EMBEDDING_API_KEY"):
        build_embedding_provider(settings)
    built = build_embedding_provider(
        make_settings(embedding_provider="openai", embedding_api_key=FAKE_OPENAI_KEY)
    )
    assert isinstance(built, OpenAIEmbedding)
    assert built.model == "text-embedding-3-small"
    assert built.dimensions == 384


def test_compatible_embeddings_require_model_and_base_url(make_settings: SettingsFactory) -> None:
    base = {"embedding_provider": "openai_compatible", "embedding_api_key": FAKE_OPENAI_KEY}
    with pytest.raises(ProviderNotConfiguredError, match="EMBEDDING_MODEL"):
        build_embedding_provider(make_settings(**base, embedding_base_url="https://e.test/v1"))
    with pytest.raises(ProviderNotConfiguredError, match="EMBEDDING_BASE_URL"):
        build_embedding_provider(make_settings(**base, embedding_model="nomic-embed-text"))
    built = build_embedding_provider(
        make_settings(
            **base, embedding_model="nomic-embed-text", embedding_base_url="https://e.test/v1"
        )
    )
    assert isinstance(built, OpenAIEmbedding)
    assert built.name == "openai_compatible"


def test_local_embeddings_use_storage_dir_models(
    make_settings: SettingsFactory, tmp_path: Path
) -> None:
    pytest.importorskip("fastembed")
    provider = build_embedding_provider(
        make_settings(embedding_provider="local", storage_dir=str(tmp_path))
    )
    assert isinstance(provider, FastEmbedEmbedding)
    assert provider.model == "BAAI/bge-small-en-v1.5"
    with pytest.raises(ProviderNotConfiguredError, match="EMBEDDING_DIMENSIONS is 256"):
        build_embedding_provider(
            make_settings(
                embedding_provider="local", embedding_dimensions=256, storage_dir=str(tmp_path)
            )
        )


# --- reranker --------------------------------------------------------------------------


def test_reranker_disabled_by_default(make_settings: SettingsFactory) -> None:
    assert build_reranker(make_settings()) is None
    assert build_reranker(make_settings(reranker_provider="local")) is None


def test_lexical_reranker_when_enabled(make_settings: SettingsFactory) -> None:
    assert isinstance(build_reranker(make_settings(reranker_enabled=True)), LexicalReranker)


def test_local_reranker_when_enabled(make_settings: SettingsFactory, tmp_path: Path) -> None:
    pytest.importorskip("fastembed")
    reranker = build_reranker(
        make_settings(reranker_enabled=True, reranker_provider="local", storage_dir=str(tmp_path))
    )
    assert isinstance(reranker, FastEmbedCrossEncoderReranker)
    assert reranker.model == "Xenova/ms-marco-MiniLM-L-6-v2"
