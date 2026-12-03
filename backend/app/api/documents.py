"""Documents and knowledge-base retrieval. Every route is workspace-scoped."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentPrincipal
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.pagination import DEFAULT_LIMIT, MAX_LIMIT
from app.db.session import get_session
from app.models.documents import Document, DocumentStatus
from app.rag.retrieval import RetrievalStrategy, Retriever
from app.rag.storage import FileStorage
from app.schemas.documents import (
    DocumentEnvelope,
    DocumentOut,
    DocumentPage,
    OcrSummary,
    RetrievalHit,
    RetrievalRequest,
    RetrievalResponse,
    RetrievalScores,
)
from app.schemas.errors import ErrorResponse
from app.services import documents as service

router = APIRouter(prefix="/api", tags=["documents"])
Session = Annotated[AsyncSession, Depends(get_session)]
_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (400, 401, 404, 409, 413, 415, 422, 429)
}


def _out(document: Document, source_id: uuid.UUID | None) -> DocumentOut:
    return DocumentOut(
        id=document.id,
        title=document.title,
        original_filename=document.original_filename,
        media_type=document.media_type,
        size_bytes=document.size_bytes,
        status=DocumentStatus(document.status),
        error_code=document.error_code,
        page_count=document.page_count,
        chunk_count=document.chunk_count,
        source_id=source_id,
        created_at=document.created_at,
        updated_at=document.updated_at,
        ocr=_ocr_summary(document),
    )


def _ocr_summary(document: Document) -> OcrSummary | None:
    raw = (document.metadata_ or {}).get("ocr")
    if not isinstance(raw, dict):
        return None
    try:
        return OcrSummary.model_validate(
            {
                "engine": raw.get("engine", "unknown"),
                "pages": raw.get("pages", []),
                "mean_confidence": raw.get("mean_confidence"),
                "low_confidence_pages": raw.get("low_confidence_pages", []),
            }
        )
    except ValidationError:
        return None


async def _read_limited(upload: UploadFile, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while chunk := await upload.read(1024 * 1024):
        total += len(chunk)
        if total > limit:
            raise AppError(ErrorCode.PAYLOAD_TOO_LARGE, 413)
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/documents", status_code=202, response_model=DocumentEnvelope, responses=_ERRORS)
async def upload_document(
    request: Request,
    principal: CurrentPrincipal,
    session: Session,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form(max_length=300)] = None,
) -> DocumentEnvelope:
    settings: Settings = request.app.state.settings
    limit = settings.max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit + 64 * 1024:
        raise AppError(ErrorCode.PAYLOAD_TOO_LARGE, 413)
    data = await _read_limited(file, limit)
    storage: FileStorage = request.app.state.storage
    document = await service.create_document(
        session, principal.scope, filename=file.filename, data=data, title=title, storage=storage
    )
    return DocumentEnvelope(document=_out(document, None))


@router.get("/documents", response_model=DocumentPage, responses=_ERRORS)
async def list_documents(
    principal: CurrentPrincipal,
    session: Session,
    status: DocumentStatus | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> DocumentPage:
    rows, next_cursor = await service.list_documents(
        session, principal.scope, status=status, query=q, limit=limit, cursor=cursor
    )
    return DocumentPage(items=[_out(d, s) for d, s in rows], next_cursor=next_cursor)


@router.get("/documents/{document_id}", response_model=DocumentOut, responses=_ERRORS)
async def get_document(
    document_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> DocumentOut:
    document, source_id = await service.get_document(session, principal.scope, document_id)
    return _out(document, source_id)


@router.delete("/documents/{document_id}", status_code=204, responses=_ERRORS)
async def delete_document(
    document_id: uuid.UUID, request: Request, principal: CurrentPrincipal, session: Session
) -> Response:
    await service.delete_document(session, principal.scope, document_id, request.app.state.storage)
    return Response(status_code=204)


@router.post("/retrieval/search", response_model=RetrievalResponse, responses=_ERRORS)
async def search(
    body: RetrievalRequest, request: Request, principal: CurrentPrincipal, session: Session
) -> RetrievalResponse:
    """Knowledge-base retrieval over the caller's ready documents (with per-stage scores)."""
    retriever: Retriever = request.app.state.retriever
    hits = await retriever.search(
        session,
        principal.scope,
        body.query,
        k=body.k,
        strategy=body.strategy,
        document_ids=body.document_ids,
    )
    embedder = request.app.state.embedder
    return RetrievalResponse(
        strategy=body.strategy,
        embedding_model=f"{embedder.name}:{embedder.model}",
        reranker=retriever.reranker_name if body.strategy is RetrievalStrategy.RERANKED else None,
        hits=[
            RetrievalHit(
                rank=hit.rank,
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                source_id=hit.source_id,
                document_title=hit.document_title,
                text=hit.text,
                page_start=hit.page_start,
                page_end=hit.page_end,
                section_path=hit.section_path,
                scores=RetrievalScores(**hit.scores),
            )
            for hit in hits
        ],
    )
