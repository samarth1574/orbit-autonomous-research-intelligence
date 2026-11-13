"""Knowledge-base tools over the workspace's own documents (no network).

`knowledge_base_search` runs the same hybrid retriever as
`POST /api/retrieval/search` (reranked when a reranker is configured), scoped
to the task's workspace and optional document selection. `document_search`
matches document titles and returns each match's opening passage.
"""

from __future__ import annotations

from sqlalchemy import and_, select

from app.core.config import Settings
from app.models.documents import Document, DocumentChunk, DocumentStatus
from app.rag.retrieval import RetrievalStrategy, Retriever
from app.tools.base import (
    Tool,
    ToolCapability,
    ToolContext,
    ToolError,
    ToolInput,
    ToolItem,
    ToolSpec,
)

PUBLISHER = "Workspace documents"


def _require(context: ToolContext) -> tuple[Retriever, object]:
    retriever = context.extras.get("retriever")
    if context.session is None or not isinstance(retriever, Retriever):
        raise ToolError("kb_unavailable")
    return retriever, context.session


class KnowledgeBaseSearch:
    spec = ToolSpec(
        name="knowledge_base_search",
        version="1",
        description=(
            "Hybrid semantic + keyword search over the user's uploaded documents; returns "
            "passages with page and section locations."
        ),
        capability=ToolCapability.KB_RETRIEVAL,
        network_access=False,
        timeout_seconds=20,
        max_results=6,
    )

    def available(self, settings: Settings, *, deterministic: bool) -> bool:
        return True

    async def run(self, call: ToolInput, context: ToolContext) -> list[ToolItem]:
        retriever, _ = _require(context)
        assert context.session is not None  # noqa: S101 - checked in _require
        strategy = (
            RetrievalStrategy.RERANKED
            if context.settings.reranker_enabled
            else RetrievalStrategy.HYBRID
        )
        hits = await retriever.search(
            context.session,
            context.scope,
            call.query,
            k=call.max_results,
            strategy=strategy,
            document_ids=context.document_ids,
        )
        return [
            ToolItem(
                title=hit.document_title,
                snippet=hit.text[:2000],
                source_kind="document",
                evidence_type="document_chunk",
                publisher=PUBLISHER,
                document_id=hit.document_id,
                chunk_id=hit.chunk_id,
                locator={
                    "page_start": hit.page_start,
                    "page_end": hit.page_end,
                    "section_path": hit.section_path,
                    "char_start": hit.char_start,
                    "char_end": hit.char_end,
                },
                score=hit.scores.get("rerank") or hit.scores.get("fused"),
                rank=hit.rank,
            )
            for hit in hits
        ]


class DocumentSearch:
    spec = ToolSpec(
        name="document_search",
        version="1",
        description="Find the user's documents by title and return each one's opening passage.",
        capability=ToolCapability.DOCUMENT_SEARCH,
        network_access=False,
        timeout_seconds=10,
        max_results=5,
    )

    def available(self, settings: Settings, *, deterministic: bool) -> bool:
        return True

    async def run(self, call: ToolInput, context: ToolContext) -> list[ToolItem]:
        if context.session is None:
            raise ToolError("kb_unavailable")
        words = [w for w in call.query.split() if len(w) > 2][:6]
        if not words:
            return []
        conditions = [
            Document.title.ilike(f"%{w.replace('%', '').replace('_', '')}%") for w in words
        ]
        from sqlalchemy import or_

        stmt = (
            select(Document, DocumentChunk)
            .join(
                DocumentChunk,
                and_(
                    DocumentChunk.workspace_id == Document.workspace_id,
                    DocumentChunk.document_id == Document.id,
                    DocumentChunk.chunk_index == 0,
                ),
            )
            .where(
                Document.workspace_id == context.scope.workspace_id,
                Document.status == DocumentStatus.READY.value,
                or_(*conditions),
            )
            .order_by(Document.created_at.desc())
            .limit(call.max_results)
        )
        if context.document_ids is not None:
            stmt = stmt.where(Document.id.in_(list(context.document_ids)))
        rows = await context.session.execute(stmt)
        return [
            ToolItem(
                title=document.title,
                snippet=chunk.text[:2000],
                source_kind="document",
                evidence_type="metadata",
                publisher=PUBLISHER,
                document_id=document.id,
                chunk_id=chunk.id,
                locator={"page_start": chunk.page_start, "section_path": chunk.section_path},
            )
            for document, chunk in rows
        ]


def kb_tools() -> list[Tool]:
    return [KnowledgeBaseSearch(), DocumentSearch()]
