"""Rerankers (optional, behind `RERANKER_ENABLED`).

`LexicalReranker` (`RERANKER_PROVIDER=lexical`)
    Okapi BM25 computed over the candidate set itself: documents and query are
    tokenised with `app.providers.text.tokenize`; IDF uses the non-negative
    form `ln(1 + (N - df + 0.5) / (df + 0.5))` with document frequencies
    counted across the candidates; term frequency is saturated with `k1` and
    length-normalised with `b` against the candidates' average length. Each
    distinct query term contributes once. Ties keep input order, so results are
    fully deterministic.

`FastEmbedCrossEncoderReranker` (`RERANKER_PROVIDER=local`, extra `local-ml`)
    fastembed's `TextCrossEncoder` (ONNX), default
    `Xenova/ms-marco-MiniLM-L-6-v2` (~80 MB, an MS MARCO MiniLM cross-encoder).
    Scores are raw model logits (higher is more relevant). Loaded lazily,
    weights cached under `STORAGE_DIR/models`, inference in a worker thread.
"""

from __future__ import annotations

import asyncio
import math
import threading
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from app.providers.base import ProviderNotConfiguredError, ProviderResponseError, RerankResult
from app.providers.fastembed_support import load_cached, require_fastembed
from app.providers.text import tokenize

if TYPE_CHECKING:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

DEFAULT_CROSS_ENCODER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


def _top_k(scores: Sequence[float], top_k: int) -> list[RerankResult]:
    order = sorted(range(len(scores)), key=lambda index: (-scores[index], index))
    return [RerankResult(index=index, score=scores[index]) for index in order[: max(top_k, 0)]]


class LexicalReranker:
    """Deterministic BM25 reranker; see the module docstring."""

    name = "lexical"

    def __init__(self, *, k1: float = 1.2, b: float = 0.75) -> None:
        if k1 < 0 or not 0 <= b <= 1:
            raise ValueError("BM25 requires k1 >= 0 and 0 <= b <= 1")
        self._k1 = k1
        self._b = b

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        """BM25 score of every document for `query` (0.0 when nothing matches)."""
        docs = [Counter(tokenize(document)) for document in documents]
        lengths = [sum(counts.values()) for counts in docs]
        total = len(docs)
        if total == 0:
            return []
        average_length = sum(lengths) / total
        query_terms = list(dict.fromkeys(tokenize(query)))
        if average_length == 0 or not query_terms:
            return [0.0] * total

        idf: dict[str, float] = {}
        for term in query_terms:
            df = sum(1 for counts in docs if term in counts)
            idf[term] = math.log(1.0 + (total - df + 0.5) / (df + 0.5))

        scores = []
        for counts, length in zip(docs, lengths, strict=True):
            norm = self._k1 * (1.0 - self._b + self._b * length / average_length)
            score = 0.0
            for term in query_terms:
                tf = counts.get(term, 0)
                if tf:
                    score += idf[term] * tf * (self._k1 + 1.0) / (tf + norm)
            scores.append(score)
        return scores

    async def rerank(self, query: str, documents: Sequence[str], top_k: int) -> list[RerankResult]:
        return _top_k(self.score(query, documents), top_k)


def fastembed_cross_encoder_supported(model: str) -> bool:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    wanted = model.lower()
    return any(
        str(description.get("model", "")).lower() == wanted
        for description in TextCrossEncoder.list_supported_models()
    )


class FastEmbedCrossEncoderReranker:
    """Local cross-encoder reranker (fastembed); see the module docstring."""

    name = "local"

    def __init__(
        self,
        *,
        cache_dir: Path,
        model: str = DEFAULT_CROSS_ENCODER_MODEL,
        batch_size: int = 32,
    ) -> None:
        require_fastembed(self.name)
        if not fastembed_cross_encoder_supported(model):
            raise ProviderNotConfiguredError(
                f"{self.name}: reranker model {model!r} is not a fastembed cross-encoder"
            )
        self.model = model
        self._cache_dir = cache_dir
        self._batch_size = batch_size
        self._inference_lock = threading.Lock()

    def _load(self) -> TextCrossEncoder:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return load_cached(
            kind="cross-encoder",
            model=self.model,
            cache_dir=self._cache_dir,
            factory=lambda: TextCrossEncoder(model_name=self.model, cache_dir=str(self._cache_dir)),
            provider=self.name,
        )

    def _score(self, query: str, documents: list[str]) -> list[float]:
        model = self._load()
        with self._inference_lock:
            scores = [
                float(score)
                for score in model.rerank(query, documents, batch_size=self._batch_size)
            ]
        if len(scores) != len(documents):
            raise ProviderResponseError(f"{self.name}: expected {len(documents)} scores")
        return scores

    async def rerank(self, query: str, documents: Sequence[str], top_k: int) -> list[RerankResult]:
        if not documents or top_k <= 0:
            return []
        scores = await asyncio.to_thread(self._score, query, list(documents))
        return _top_k(scores, top_k)
