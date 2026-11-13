"""Hybrid retrieval over workspace documents (brief Part 7.3, ADR 0006).

Strategies:

- `semantic` — pgvector cosine distance on chunk embeddings (HNSW index).
- `keyword`  — PostgreSQL full-text search (`ts_rank_cd` over a generated
  `tsvector`), with the query's terms OR-ed so natural-language questions match.
- `hybrid`   — Reciprocal Rank Fusion of the two ranked lists
  (score = Σ 1 / (k + rank), k = 60).
- `reranked` — hybrid candidates re-scored by a reranker (cross-encoder or
  BM25) and cut to `k`.

Isolation: every entry point takes a `WorkspaceScope` and every SQL statement
filters on `workspace_id`; there is no unscoped variant (ADR 0005). Only
chunks of `ready` documents are searchable.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import Select, and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import WorkspaceScope
from app.models.documents import Document, DocumentChunk, DocumentStatus, Source
from app.providers.base import EmbeddingProvider, Reranker
from app.providers.rerankers import LexicalReranker

RRF_K = 60
_TERM = re.compile(r"[A-Za-z0-9]+")


class RetrievalStrategy(StrEnum):
    SEMANTIC = "semantic"
    KEYWORD = "keyword"
    HYBRID = "hybrid"
    RERANKED = "reranked"


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_id: uuid.UUID | None
    document_title: str
    text: str
    page_start: int | None
    page_end: int | None
    section_path: str | None
    char_start: int
    char_end: int
    rank: int
    scores: dict[str, float | None] = field(default_factory=dict)


class Retriever:
    def __init__(
        self,
        embedder: EmbeddingProvider,
        reranker: Reranker | None = None,
        *,
        candidates: int = 40,
        rerank_candidates: int = 30,
    ) -> None:
        self._embedder = embedder
        self._reranker = reranker or LexicalReranker()
        self._candidates = candidates
        self._rerank_candidates = rerank_candidates
        self._pgvector_version: tuple[int, ...] | None = None

    @property
    def reranker_name(self) -> str:
        return self._reranker.name

    async def search(
        self,
        session: AsyncSession,
        scope: WorkspaceScope,
        query: str,
        *,
        k: int = 8,
        strategy: RetrievalStrategy = RetrievalStrategy.HYBRID,
        document_ids: Sequence[uuid.UUID] | None = None,
    ) -> list[RetrievedChunk]:
        query = query.strip()
        if not query or k <= 0:
            return []
        pool = max(self._candidates, k * 4)

        dense: list[tuple[uuid.UUID, float]] = []
        keyword: list[tuple[uuid.UUID, float]] = []
        if strategy is not RetrievalStrategy.KEYWORD:
            dense = await self._semantic(session, scope, query, pool, document_ids)
        if strategy is not RetrievalStrategy.SEMANTIC:
            keyword = await self._keyword(session, scope, query, pool, document_ids)

        scores: dict[uuid.UUID, dict[str, float | None]] = {}
        for chunk_id, similarity in dense:
            scores.setdefault(chunk_id, {})["dense"] = similarity
        for chunk_id, rank_score in keyword:
            scores.setdefault(chunk_id, {})["keyword"] = rank_score

        if strategy is RetrievalStrategy.SEMANTIC:
            ordered = [chunk_id for chunk_id, _ in dense]
        elif strategy is RetrievalStrategy.KEYWORD:
            ordered = [chunk_id for chunk_id, _ in keyword]
        else:
            fused = reciprocal_rank_fusion([[c for c, _ in dense], [c for c, _ in keyword]])
            for chunk_id, value in fused.items():
                scores[chunk_id]["fused"] = value
            ordered = sorted(fused, key=lambda c: fused[c], reverse=True)

        if strategy is RetrievalStrategy.RERANKED:
            candidates = ordered[: self._rerank_candidates]
            rows = await self._load(session, scope, candidates)
            texts = [rows[c].text for c in candidates]
            reranked = await self._reranker.rerank(query, texts, top_k=k)
            ordered = [candidates[r.index] for r in reranked]
            for result in reranked:
                scores[candidates[result.index]]["rerank"] = result.score
        else:
            ordered = ordered[:k]
            rows = await self._load(session, scope, ordered)

        return [
            _with_rank(rows[chunk_id], rank, scores.get(chunk_id, {}))
            for rank, chunk_id in enumerate(ordered, start=1)
            if chunk_id in rows
        ]

    # --- ranked candidate lists -------------------------------------------------

    def _scoped[*Ts](
        self,
        stmt: Select[*Ts],
        scope: WorkspaceScope,
        document_ids: Sequence[uuid.UUID] | None,
    ) -> Select[*Ts]:
        stmt = stmt.join(
            Document,
            and_(
                Document.workspace_id == DocumentChunk.workspace_id,
                Document.id == DocumentChunk.document_id,
            ),
        ).where(
            DocumentChunk.workspace_id == scope.workspace_id,
            Document.workspace_id == scope.workspace_id,
            Document.status == DocumentStatus.READY.value,
        )
        if document_ids is not None:
            stmt = stmt.where(DocumentChunk.document_id.in_(list(document_ids)))
        return stmt

    async def _semantic(
        self,
        session: AsyncSession,
        scope: WorkspaceScope,
        query: str,
        limit: int,
        document_ids: Sequence[uuid.UUID] | None,
    ) -> list[tuple[uuid.UUID, float]]:
        vector = await self._embedder.embed_query(query)
        await self._tune_hnsw(session)
        distance = DocumentChunk.embedding.cosine_distance(vector)
        stmt = self._scoped(
            select(DocumentChunk.id, (1 - distance).label("similarity")), scope, document_ids
        ).where(DocumentChunk.embedding.is_not(None))
        rows = await session.execute(stmt.order_by(distance).limit(limit))
        return [(row[0], float(row[1])) for row in rows]

    async def _keyword(
        self,
        session: AsyncSession,
        scope: WorkspaceScope,
        query: str,
        limit: int,
        document_ids: Sequence[uuid.UUID] | None,
    ) -> list[tuple[uuid.UUID, float]]:
        terms = list(dict.fromkeys(t.lower() for t in _TERM.findall(query)))[:32]
        if not terms:
            return []
        tsquery = func.websearch_to_tsquery("english", " OR ".join(terms))
        rank = func.ts_rank_cd(DocumentChunk.tsv, tsquery, 32)
        stmt = self._scoped(
            select(DocumentChunk.id, rank.label("rank")), scope, document_ids
        ).where(DocumentChunk.tsv.op("@@")(tsquery))
        # Ties are broken by content, not by the random chunk UUID, so the same
        # corpus ranks the same way after every fresh ingest.
        rows = await session.execute(
            stmt.order_by(rank.desc(), DocumentChunk.content_hash, DocumentChunk.chunk_index).limit(
                limit
            )
        )
        return [(row[0], float(row[1])) for row in rows]

    async def _tune_hnsw(self, session: AsyncSession) -> None:
        """Keep filtered HNSW scans from returning fewer than `k` rows."""
        if self._pgvector_version is None:
            version = await session.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
            self._pgvector_version = tuple(int(p) for p in str(version or "0").split(".")[:2])
        await session.execute(text("SET LOCAL hnsw.ef_search = 200"))
        if self._pgvector_version >= (0, 8):
            await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))

    async def _load(
        self, session: AsyncSession, scope: WorkspaceScope, chunk_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, RetrievedChunk]:
        if not chunk_ids:
            return {}
        stmt = (
            select(DocumentChunk, Document.title, Source.id)
            .join(
                Document,
                and_(
                    Document.workspace_id == DocumentChunk.workspace_id,
                    Document.id == DocumentChunk.document_id,
                ),
            )
            .outerjoin(
                Source,
                and_(
                    Source.workspace_id == DocumentChunk.workspace_id,
                    Source.document_id == DocumentChunk.document_id,
                ),
            )
            .where(
                DocumentChunk.workspace_id == scope.workspace_id,
                DocumentChunk.id.in_(list(chunk_ids)),
            )
        )
        result: dict[uuid.UUID, RetrievedChunk] = {}
        for chunk, title, source_id in await session.execute(stmt):
            result[chunk.id] = RetrievedChunk(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                source_id=source_id,
                document_title=title,
                text=chunk.text,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_path=chunk.section_path,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                rank=0,
            )
        return result


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[uuid.UUID]], k: int = RRF_K
) -> dict[uuid.UUID, float]:
    fused: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            fused[item] = fused.get(item, 0.0) + 1.0 / (k + position)
    return fused


def _with_rank(chunk: RetrievedChunk, rank: int, scores: dict[str, float | None]) -> RetrievedChunk:
    return RetrievedChunk(**{**chunk.__dict__, "rank": rank, "scores": dict(scores)})
