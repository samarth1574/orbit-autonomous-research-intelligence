"""Real fastembed models (ONNX). Opt-in: set ORBIT_RUN_LOCAL_ML=1.

Needs the `local-ml` extra. The first run downloads model weights (roughly
70 MB for bge-small-en-v1.5 and 80 MB for the MiniLM cross-encoder) into
`STORAGE_DIR/models` (`var/models`, git-ignored); later runs reuse them.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import pytest

from app.core.config import Settings
from app.providers.embeddings import FastEmbedEmbedding
from app.providers.rerankers import FastEmbedCrossEncoderReranker

pytestmark = [
    pytest.mark.local_ml,
    pytest.mark.skipif(
        os.environ.get("ORBIT_RUN_LOCAL_ML") != "1",
        reason="local ML models are opt-in: set ORBIT_RUN_LOCAL_ML=1 (downloads ~150 MB once)",
    ),
]


@pytest.fixture
def models_dir() -> Path:
    pytest.importorskip("fastembed", reason="needs the local-ml extra: uv sync --extra local-ml")
    return Settings().storage_dir / "models"


def cosine(a: list[float], b: list[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b, strict=True)) / (
        math.sqrt(math.fsum(x * x for x in a)) * math.sqrt(math.fsum(y * y for y in b))
    )


async def test_bge_small_embeddings(models_dir: Path) -> None:
    provider = FastEmbedEmbedding(cache_dir=models_dir)
    documents = await provider.embed_documents(
        [
            "Perovskite solar cells degrade when exposed to humidity.",
            "Sourdough bread needs a long, slow fermentation.",
        ]
    )
    query = await provider.embed_query("What makes perovskite photovoltaics unstable?")
    assert len(query) == 384
    assert all(len(vector) == 384 for vector in documents)
    assert math.isclose(math.sqrt(math.fsum(x * x for x in query)), 1.0, rel_tol=1e-3)
    assert cosine(query, documents[0]) > cosine(query, documents[1])
    assert await provider.embed_query("same") == await provider.embed_query("same")


async def test_minilm_cross_encoder_reranks(models_dir: Path) -> None:
    reranker = FastEmbedCrossEncoderReranker(cache_dir=models_dir)
    results = await reranker.rerank(
        "How does humidity affect perovskite solar cells?",
        [
            "Sourdough bread needs a long, slow fermentation.",
            "Moisture ingress accelerates the degradation of perovskite solar cells.",
            "Rooftop solar installation costs fell in 2024.",
        ],
        top_k=3,
    )
    assert results[0].index == 1
    assert results[0].score > results[-1].score
