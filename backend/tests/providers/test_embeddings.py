from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.providers.base import (
    EmbeddingProvider,
    ProviderNotConfiguredError,
    ProviderResponseError,
)
from app.providers.embeddings import (
    DeterministicHashEmbedding,
    FastEmbedEmbedding,
    OpenAIEmbedding,
    _bucket_and_sign,
)
from app.providers.retry import RetryPolicy
from tests.providers.helpers import (
    FAKE_OPENAI_KEY,
    MockAPI,
    RecordingSleep,
    embeddings_response,
    openai_error,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
SAMPLE = "Solar panels convert sunlight into electricity."
# Pinned: changing the hashing scheme silently invalidates stored vectors.
SAMPLE_SHA256 = "68c981cff3fb8fc6682bcba37705eb3b58f0dbee48a78a0972b5984cf434ac52"


def cosine(a: list[float], b: list[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def digest(vector: list[float]) -> str:
    return hashlib.sha256(json.dumps(vector).encode()).hexdigest()


# --- deterministic feature hashing ------------------------------------------------


@pytest.mark.parametrize("dimensions", [8, 384, 1024])
async def test_hash_embedding_dimensions_and_unit_norm(dimensions: int) -> None:
    provider = DeterministicHashEmbedding(dimensions=dimensions)
    vectors = await provider.embed_documents([SAMPLE, "graph neural networks", "a"])
    for vector in vectors:
        assert len(vector) == dimensions
        assert math.isclose(math.sqrt(cosine(vector, vector)), 1.0, rel_tol=1e-12)


async def test_hash_embedding_is_stable_across_calls_and_instances() -> None:
    first = DeterministicHashEmbedding()
    second = DeterministicHashEmbedding()
    assert await first.embed_query(SAMPLE) == await first.embed_query(SAMPLE)
    assert await first.embed_query(SAMPLE) == (await second.embed_documents([SAMPLE]))[0]
    assert digest(await first.embed_query(SAMPLE)) == SAMPLE_SHA256
    assert _bucket_and_sign("u:research", 384) == (52, 1.0)
    assert _bucket_and_sign("b:solar panel", 384) == (371, -1.0)


def test_hash_embedding_is_identical_across_processes() -> None:
    script = (
        "import hashlib, json\n"
        "from app.providers.embeddings import DeterministicHashEmbedding\n"
        f"v = DeterministicHashEmbedding().embed({SAMPLE!r})\n"
        "print(hashlib.sha256(json.dumps(v).encode()).hexdigest())\n"
    )
    for seed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(BACKEND_DIR)}
        completed = subprocess.run(  # noqa: S603 - fixed interpreter and script
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            check=True,
            cwd=BACKEND_DIR,
            env=env,
            timeout=60,
        )
        assert completed.stdout.strip() == SAMPLE_SHA256


async def test_related_texts_score_higher_than_unrelated() -> None:
    provider = DeterministicHashEmbedding()
    query = await provider.embed_query("perovskite solar cell efficiency")
    related, paraphrase, unrelated = await provider.embed_documents(
        [
            "Perovskite solar cells improve photovoltaic efficiency.",
            "The efficiency of solar cells made from perovskite",
            "The recipe calls for flour, sugar and two eggs.",
        ]
    )
    assert cosine(query, related) > cosine(query, unrelated)
    assert cosine(query, paraphrase) > cosine(query, unrelated)
    assert cosine(query, related) > 0.4


async def test_normalisation_and_empty_text() -> None:
    provider = DeterministicHashEmbedding(dimensions=64)
    assert await provider.embed_query("CAFÉ Research!") == await provider.embed_query(
        "café research"
    )
    assert await provider.embed_query("   ...   ") == [0.0] * 64
    assert await provider.embed_documents([]) == []


def test_hash_embedding_metadata() -> None:
    provider = DeterministicHashEmbedding(dimensions=128)
    assert isinstance(provider, EmbeddingProvider)
    assert provider.name == "deterministic"
    assert provider.model == "orbit-feature-hash-v1"
    assert provider.dimensions == 128
    with pytest.raises(ValueError, match="positive"):
        DeterministicHashEmbedding(dimensions=0)


# --- OpenAI / compatible ---------------------------------------------------------


def openai_embedding(
    mock_api: MockAPI,
    policy: RetryPolicy,
    *,
    model: str = "text-embedding-3-small",
    dimensions: int = 3,
    compatible: bool = False,
    batch_size: int = 128,
) -> OpenAIEmbedding:
    return OpenAIEmbedding(
        api_key=FAKE_OPENAI_KEY,
        model=model,
        dimensions=dimensions,
        base_url="https://embed.example.test/v1" if compatible else None,
        compatible=compatible,
        retry_policy=policy,
        batch_size=batch_size,
        http_client=mock_api.client(),
    )


async def test_openai_embeddings_send_dimensions_and_restore_order(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(embeddings_response([[1.0, 0, 0], [0, 1.0, 0]], order=[1, 0]))
    provider = openai_embedding(mock_api, policy)
    vectors = await provider.embed_documents(["alpha", ""])
    assert vectors == [[1.0, 0, 0], [0, 1.0, 0]]
    body = mock_api.body()
    assert body["dimensions"] == 3
    assert body["model"] == "text-embedding-3-small"
    assert body["input"] == ["alpha", " "]
    assert body["encoding_format"] == "float"
    assert str(mock_api.requests[0].url) == "https://api.openai.com/v1/embeddings"


async def test_openai_embeddings_batch_and_retry(
    mock_api: MockAPI, policy: RetryPolicy, sleep: RecordingSleep
) -> None:
    mock_api.add(
        embeddings_response([[1.0, 0, 0], [0, 1.0, 0]]),
        openai_error(429, "rate_limit_exceeded"),
        embeddings_response([[0, 0, 1.0]]),
    )
    provider = openai_embedding(mock_api, policy, batch_size=2)
    vectors = await provider.embed_documents(["a", "b", "c"])
    assert vectors[2] == [0, 0, 1.0]
    assert [mock_api.body(i)["input"] for i in range(3)] == [["a", "b"], ["c"], ["c"]]
    assert len(sleep.delays) == 1


async def test_compatible_embeddings_skip_dimensions_and_check_vector_size(
    mock_api: MockAPI, policy: RetryPolicy
) -> None:
    mock_api.add(embeddings_response([[0.1, 0.2]]))
    provider = openai_embedding(mock_api, policy, model="nomic-embed-text", compatible=True)
    assert provider.name == "openai_compatible"
    with pytest.raises(ProviderResponseError, match="2-dimensional"):
        await provider.embed_query("text")
    assert "dimensions" not in mock_api.body()
    assert mock_api.requests[0].url.host == "embed.example.test"


def test_openai_embedding_configuration_errors() -> None:
    with pytest.raises(ProviderNotConfiguredError, match="API key"):
        OpenAIEmbedding(api_key="", model="m")
    with pytest.raises(ProviderNotConfiguredError, match="base URL"):
        OpenAIEmbedding(api_key=FAKE_OPENAI_KEY, model="m", compatible=True)


# --- fastembed configuration checks (no model download) ---------------------------


def test_fastembed_missing_extra_gives_install_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "fastembed", None)
    with pytest.raises(ProviderNotConfiguredError, match="local-ml"):
        FastEmbedEmbedding(cache_dir=tmp_path)


def test_fastembed_dimension_mismatch_is_rejected(tmp_path: Path) -> None:
    pytest.importorskip("fastembed")
    with pytest.raises(ProviderNotConfiguredError, match="384-dimensional"):
        FastEmbedEmbedding(cache_dir=tmp_path, dimensions=768)
    with pytest.raises(ProviderNotConfiguredError, match="not supported"):
        FastEmbedEmbedding(cache_dir=tmp_path, model="no-such/model")


def test_fastembed_construction_is_lazy(tmp_path: Path) -> None:
    pytest.importorskip("fastembed")
    provider = FastEmbedEmbedding(cache_dir=tmp_path / "models")
    assert provider.model == "BAAI/bge-small-en-v1.5"
    assert provider.dimensions == 384
    assert isinstance(provider, EmbeddingProvider)
    assert not (tmp_path / "models").exists()  # nothing downloaded until first use
