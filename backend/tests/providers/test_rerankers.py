from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.providers.base import ProviderNotConfiguredError, Reranker, RerankResult
from app.providers.rerankers import FastEmbedCrossEncoderReranker, LexicalReranker

DOCS = [
    "A recipe for sourdough bread with a long fermentation.",
    "Perovskite solar cell efficiency improved by surface passivation of perovskite films.",
    "Solar panels on rooftops: installation costs and incentives.",
]


async def test_lexical_reranker_orders_by_relevance() -> None:
    reranker = LexicalReranker()
    results = await reranker.rerank("perovskite solar efficiency", DOCS, top_k=3)
    assert [r.index for r in results] == [1, 2, 0]
    assert results[0].score > results[1].score > results[2].score
    assert results[2].score == 0.0


async def test_top_k_bounds() -> None:
    reranker = LexicalReranker()
    assert len(await reranker.rerank("solar", DOCS, top_k=1)) == 1
    assert len(await reranker.rerank("solar", DOCS, top_k=10)) == 3
    assert await reranker.rerank("solar", DOCS, top_k=0) == []
    assert await reranker.rerank("solar", [], top_k=5) == []


async def test_rare_terms_outweigh_common_ones() -> None:
    docs = [
        "battery efficiency study",
        "battery efficiency study with perovskite",
        "battery efficiency review",
    ]
    results = await LexicalReranker().rerank("perovskite efficiency", docs, top_k=3)
    assert results[0].index == 1
    scores = LexicalReranker().score("efficiency", docs)
    assert all(score > 0 for score in scores)


async def test_length_normalisation_prefers_focused_documents() -> None:
    docs = [
        "graphene " + "unrelated filler words about many other topics " * 5,
        "graphene membranes",
    ]
    results = await LexicalReranker().rerank("graphene", docs, top_k=2)
    assert [r.index for r in results] == [1, 0]


async def test_ties_keep_input_order_and_results_are_deterministic() -> None:
    docs = ["same text here", "different words", "same text here"]
    reranker = LexicalReranker()
    first = await reranker.rerank("same text", docs, top_k=3)
    assert [r.index for r in first] == [0, 2, 1]
    assert first == await reranker.rerank("same text", docs, top_k=3)
    assert all(isinstance(r, RerankResult) for r in first)


async def test_no_overlap_scores_zero_in_input_order() -> None:
    results = await LexicalReranker().rerank("quantum chromodynamics", DOCS, top_k=3)
    assert [r.index for r in results] == [0, 1, 2]
    assert {r.score for r in results} == {0.0}


def test_lexical_reranker_contract() -> None:
    reranker = LexicalReranker()
    assert isinstance(reranker, Reranker)
    assert reranker.name == "lexical"
    with pytest.raises(ValueError, match="BM25"):
        LexicalReranker(b=2.0)


def test_cross_encoder_configuration_checks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("fastembed")
    with pytest.raises(ProviderNotConfiguredError, match="not a fastembed cross-encoder"):
        FastEmbedCrossEncoderReranker(cache_dir=tmp_path, model="BAAI/bge-small-en-v1.5")
    reranker = FastEmbedCrossEncoderReranker(cache_dir=tmp_path / "models")
    assert reranker.model == "Xenova/ms-marco-MiniLM-L-6-v2"
    assert isinstance(reranker, Reranker)
    assert not (tmp_path / "models").exists()
    monkeypatch.setitem(sys.modules, "fastembed", None)
    with pytest.raises(ProviderNotConfiguredError, match="local-ml"):
        FastEmbedCrossEncoderReranker(cache_dir=tmp_path)
