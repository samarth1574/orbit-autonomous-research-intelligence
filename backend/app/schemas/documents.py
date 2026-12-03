"""Document and retrieval schemas (api-design §2, §5)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.documents import DocumentStatus
from app.rag.retrieval import RetrievalStrategy


class OcrSummary(BaseModel):
    """How a scanned document's text was obtained (no recognised text is included)."""

    engine: str
    pages: list[int]
    mean_confidence: float | None
    low_confidence_pages: list[int]


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    original_filename: str
    media_type: str
    size_bytes: int
    status: DocumentStatus
    error_code: str | None
    page_count: int | None
    chunk_count: int | None
    source_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    ocr: OcrSummary | None = None


class DocumentEnvelope(BaseModel):
    document: DocumentOut


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    next_cursor: str | None


class RetrievalRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    k: int = Field(default=8, ge=1, le=50)
    strategy: RetrievalStrategy = RetrievalStrategy.HYBRID
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


class RetrievalScores(BaseModel):
    dense: float | None = None
    keyword: float | None = None
    fused: float | None = None
    rerank: float | None = None


class RetrievalHit(BaseModel):
    rank: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_id: uuid.UUID | None
    document_title: str
    text: str
    page_start: int | None
    page_end: int | None
    section_path: str | None
    scores: RetrievalScores


class RetrievalResponse(BaseModel):
    strategy: RetrievalStrategy
    embedding_model: str
    reranker: str | None
    hits: list[RetrievalHit]
