"""Embedding providers.

`DeterministicHashEmbedding` (`EMBEDDING_PROVIDER=deterministic`, the default)
    Offline, key-free feature hashing. Each text is normalised and tokenised
    (`app.providers.text`), turned into word unigrams (weight 1.0) and adjacent
    bigrams (weight 0.5) with sublinear term frequency, and each feature is
    hashed with keyed BLAKE2b into one of `EMBEDDING_DIMENSIONS` buckets with a
    hash-derived sign (signed hashing keeps collisions unbiased). The vector is
    L2-normalised. `hashlib` is used rather than `hash()`, which is salted per
    process, so vectors are identical across processes and machines. This
    captures lexical overlap only - it is not semantic.

`FastEmbedEmbedding` (`EMBEDDING_PROVIDER=local`, extra `local-ml`)
    ONNX models via fastembed, default `BAAI/bge-small-en-v1.5` (384 dims).
    The model's declared dimension must equal `EMBEDDING_DIMENSIONS`. The
    model is loaded lazily on first use (weights cached under
    `STORAGE_DIR/models`) and inference runs in a worker thread.

`OpenAIEmbedding` (`EMBEDDING_PROVIDER=openai` / `openai_compatible`)
    The official SDK's embeddings endpoint. `dimensions` is sent for models
    that support shortening (the `text-embedding-3` family) and every returned
    vector is checked against `EMBEDDING_DIMENSIONS`.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import math
import threading
from collections import Counter
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx2
from openai import AsyncOpenAI, omit

from app.providers.base import (
    ProviderNotConfiguredError,
    ProviderResponseError,
)
from app.providers.fastembed_support import load_cached, require_fastembed
from app.providers.openai_provider import OPENAI_BASE_URL
from app.providers.retry import (
    SDK_EXCEPTIONS,
    RetryPolicy,
    call_with_retries,
    map_provider_exception,
)
from app.providers.text import tokenize

if TYPE_CHECKING:
    from fastembed import TextEmbedding

HASH_EMBEDDING_MODEL = "orbit-feature-hash-v1"
_HASH_PERSON = b"orbit-hash-v1"  # BLAKE2b personalisation: bump to version the space
_BIGRAM_WEIGHT = 0.5

DEFAULT_FASTEMBED_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
_OPENAI_DIMENSIONS_PREFIXES = ("text-embedding-3",)


# --- Deterministic feature hashing ----------------------------------------------


def _bucket_and_sign(feature: str, dimensions: int) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=16, person=_HASH_PERSON).digest()
    bucket = int.from_bytes(digest[:8], "big") % dimensions
    sign = 1.0 if digest[8] & 1 == 0 else -1.0
    return bucket, sign


class DeterministicHashEmbedding:
    """Feature-hashing `EmbeddingProvider`; see the module docstring."""

    name = "deterministic"

    def __init__(self, *, dimensions: int = 384) -> None:
        if dimensions < 1:
            raise ValueError("dimensions must be positive")
        self.model = HASH_EMBEDDING_MODEL
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        """Synchronous embedding of one text (all-zero vector for text without words)."""
        tokens = tokenize(text)
        unigrams: Counter[str] = Counter(f"u:{token}" for token in tokens)
        bigrams: Counter[str] = Counter(f"b:{a} {b}" for a, b in pairwise(tokens))
        vector = [0.0] * self.dimensions
        for features, weight in ((unigrams, 1.0), (bigrams, _BIGRAM_WEIGHT)):
            for feature in sorted(features):  # fixed order => bit-identical sums
                bucket, sign = _bucket_and_sign(feature, self.dimensions)
                vector[bucket] += sign * weight * (1.0 + math.log(features[feature]))
        norm = math.sqrt(math.fsum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self.embed(text)


# --- fastembed (local ONNX) -----------------------------------------------------


def fastembed_text_model_dimensions(model: str) -> int | None:
    """Declared output dimension of a fastembed text model, or None if unsupported."""
    from fastembed import TextEmbedding

    wanted = model.lower()
    for description in TextEmbedding.list_supported_models():
        if str(description.get("model", "")).lower() == wanted:
            return int(description["dim"])
    return None


def _as_floats(vector: Any) -> list[float]:
    return [float(value) for value in vector]


class FastEmbedEmbedding:
    """Local ONNX `EmbeddingProvider` (fastembed); see the module docstring."""

    name = "local"

    def __init__(
        self,
        *,
        cache_dir: Path,
        model: str = DEFAULT_FASTEMBED_MODEL,
        dimensions: int = 384,
        batch_size: int = 64,
    ) -> None:
        require_fastembed(self.name)
        declared = fastembed_text_model_dimensions(model)
        if declared is None:
            raise ProviderNotConfiguredError(
                f"{self.name}: embedding model {model!r} is not supported by fastembed"
            )
        if declared != dimensions:
            raise ProviderNotConfiguredError(
                f"{self.name}: embedding model {model!r} produces {declared}-dimensional "
                f"vectors but EMBEDDING_DIMENSIONS is {dimensions}"
            )
        self.model = model
        self.dimensions = dimensions
        self._cache_dir = cache_dir
        self._batch_size = batch_size
        self._inference_lock = threading.Lock()

    def _load(self) -> TextEmbedding:
        from fastembed import TextEmbedding

        return load_cached(
            kind="text-embedding",
            model=self.model,
            cache_dir=self._cache_dir,
            factory=lambda: TextEmbedding(model_name=self.model, cache_dir=str(self._cache_dir)),
            provider=self.name,
        )

    def _check(self, vectors: list[list[float]], expected: int) -> list[list[float]]:
        if len(vectors) != expected:
            raise ProviderResponseError(f"{self.name}: expected {expected} vectors")
        for vector in vectors:
            if len(vector) != self.dimensions:
                raise ProviderResponseError(
                    f"{self.name}: model returned {len(vector)}-dimensional vectors, "
                    f"expected {self.dimensions}"
                )
        return vectors

    def _embed_passages(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        with self._inference_lock:
            vectors = [
                _as_floats(v) for v in model.passage_embed(texts, batch_size=self._batch_size)
            ]
        return self._check(vectors, len(texts))

    def _embed_query(self, text: str) -> list[float]:
        model = self._load()
        with self._inference_lock:
            vectors = [_as_floats(v) for v in model.query_embed(text)]
        return self._check(vectors, 1)[0]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        return await asyncio.to_thread(self._embed_passages, list(texts))

    async def embed_query(self, text: str) -> list[float]:
        return await asyncio.to_thread(self._embed_query, text)


# --- OpenAI / OpenAI-compatible -------------------------------------------------


class OpenAIEmbedding:
    """`EmbeddingProvider` for OpenAI or an OpenAI-compatible embeddings endpoint."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_OPENAI_EMBEDDING_MODEL,
        dimensions: int = 384,
        base_url: str | None = None,
        compatible: bool = False,
        send_dimensions: bool | None = None,
        timeout_seconds: float = 60.0,
        retry_policy: RetryPolicy | None = None,
        batch_size: int = 128,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self.name = "openai_compatible" if compatible else "openai"
        if not api_key:
            raise ProviderNotConfiguredError(f"{self.name}: an API key is required")
        if compatible and not base_url:
            raise ProviderNotConfiguredError(f"{self.name}: a base URL is required")
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self.model = model
        self.dimensions = dimensions
        self._send_dimensions = (
            model.startswith(_OPENAI_DIMENSIONS_PREFIXES)
            if send_dimensions is None
            else send_dimensions
        )
        self._batch_size = batch_size
        self._retry = retry_policy or RetryPolicy()
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url or OPENAI_BASE_URL,
            timeout=timeout_seconds,
            max_retries=0,
            http_client=http_client,
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def _request(self, chunk: list[str]) -> list[list[float]]:
        try:
            response = await self._client.embeddings.create(
                input=chunk,
                model=self.model,
                dimensions=self.dimensions if self._send_dimensions else omit,
                encoding_format="float",
            )
        except SDK_EXCEPTIONS as exc:
            mapped = map_provider_exception(self.name, exc)
            if mapped is None:
                raise
            raise mapped from None
        data = sorted(response.data, key=lambda item: item.index)
        if len(data) != len(chunk):
            raise ProviderResponseError(
                f"{self.name}: expected {len(chunk)} embeddings, received {len(data)}"
            )
        vectors = [list(item.embedding) for item in data]
        for vector in vectors:
            if len(vector) != self.dimensions:
                raise ProviderResponseError(
                    f"{self.name}: model returned {len(vector)}-dimensional vectors but "
                    f"EMBEDDING_DIMENSIONS is {self.dimensions}"
                )
        return vectors

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        # The API rejects empty strings; a single space embeds as "no content".
        inputs = [text if text.strip() else " " for text in texts]
        vectors: list[list[float]] = []
        for start in range(0, len(inputs), self._batch_size):
            chunk = inputs[start : start + self._batch_size]
            vectors.extend(
                await call_with_retries(
                    functools.partial(self._request, chunk),
                    self._retry,
                    description=f"{self.name} embeddings.create",
                )
            )
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        return (await self.embed_documents([text]))[0]
