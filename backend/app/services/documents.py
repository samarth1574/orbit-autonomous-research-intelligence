"""Document use cases. Every function takes a `WorkspaceScope`; none is unscoped."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import PurePath

from sqlalchemy import and_, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import WorkspaceScope
from app.core.errors import AppError, ErrorCode
from app.db.base import new_id
from app.db.pagination import encode_cursor, paginate
from app.models.documents import Document, DocumentStatus, Source, SourceAvailability
from app.models.jobs import Job, JobKind, JobStatus
from app.rag.detect import UnsupportedContent, detect_media_type
from app.rag.storage import FileStorage, storage_key

logger = logging.getLogger("orbit.documents")

UPLOADS_PER_HOUR = 30
MAX_TITLE_CHARS = 300
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f/\\]")


def not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404)


def safe_filename(filename: str | None) -> str:
    name = PurePath((filename or "").replace("\\", "/")).name
    name = _UNSAFE_NAME.sub("", name).strip()
    return name[:255] or "upload"


def default_title(filename: str) -> str:
    stem = PurePath(filename).stem.replace("_", " ").replace("-", " ").strip()
    return (stem or "Untitled document")[:MAX_TITLE_CHARS]


async def create_document(
    session: AsyncSession,
    scope: WorkspaceScope,
    *,
    filename: str | None,
    data: bytes,
    title: str | None,
    storage: FileStorage,
) -> Document:
    if not data:
        raise AppError(
            ErrorCode.VALIDATION_ERROR, 422, details=[{"field": "file", "issue": "empty"}]
        )
    original = safe_filename(filename)
    try:
        media_type = detect_media_type(data, original)
    except UnsupportedContent as exc:
        raise AppError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE, 415, details=[{"field": "file", "issue": exc.code}]
        ) from exc

    recent = await session.scalar(
        select(func.count())
        .select_from(Document)
        .where(
            Document.workspace_id == scope.workspace_id,
            Document.created_at > datetime.now(UTC) - timedelta(hours=1),
        )
    )
    if (recent or 0) >= UPLOADS_PER_HOUR:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            429,
            details=[{"field": "", "issue": "upload_rate"}],
            headers={"Retry-After": "3600"},
        )

    digest = hashlib.sha256(data).hexdigest()
    existing = await session.scalar(
        select(Document.id).where(
            Document.workspace_id == scope.workspace_id, Document.content_sha256 == digest
        )
    )
    if existing is not None:
        raise _duplicate(existing)

    document_id = new_id()
    key = storage_key(scope.workspace_id, document_id)
    clean_title = (title or "").strip()[:MAX_TITLE_CHARS] or default_title(original)
    document = Document(
        id=document_id,
        workspace_id=scope.workspace_id,
        uploaded_by=scope.user_id,
        title=clean_title,
        original_filename=original,
        media_type=media_type,
        size_bytes=len(data),
        content_sha256=digest,
        storage_key=key,
        status=DocumentStatus.PENDING.value,
        metadata_={},
    )
    await storage.save(key, data)
    session.add(document)
    session.add(
        Job(
            workspace_id=scope.workspace_id,
            kind=JobKind.DOCUMENT_INGESTION.value,
            document_id=document_id,
            payload={"document_id": str(document_id)},
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:  # a concurrent identical upload won the race
        await session.rollback()
        await storage.delete(key)
        winner = await session.scalar(
            select(Document.id).where(
                Document.workspace_id == scope.workspace_id, Document.content_sha256 == digest
            )
        )
        raise _duplicate(winner) from exc
    await session.refresh(document)
    return document


def _duplicate(existing: uuid.UUID | None) -> AppError:
    details = [{"field": "file", "issue": "duplicate_document"}]
    if existing is not None:
        details.append({"field": "existing_document_id", "issue": str(existing)})
    return AppError(ErrorCode.CONFLICT, 409, "This document was already uploaded.", details)


async def get_document(
    session: AsyncSession, scope: WorkspaceScope, document_id: uuid.UUID
) -> tuple[Document, uuid.UUID | None]:
    row = (
        await session.execute(
            select(Document, Source.id)
            .outerjoin(
                Source,
                and_(
                    Source.workspace_id == Document.workspace_id, Source.document_id == Document.id
                ),
            )
            .where(Document.workspace_id == scope.workspace_id, Document.id == document_id)
        )
    ).first()
    if row is None:
        raise not_found()
    return row[0], row[1]


async def list_documents(
    session: AsyncSession,
    scope: WorkspaceScope,
    *,
    status: DocumentStatus | None,
    query: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[tuple[Document, uuid.UUID | None]], str | None]:
    stmt = (
        select(Document, Source.id)
        .outerjoin(
            Source,
            and_(Source.workspace_id == Document.workspace_id, Source.document_id == Document.id),
        )
        .where(Document.workspace_id == scope.workspace_id)
    )
    if status is not None:
        stmt = stmt.where(Document.status == status.value)
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(Document.title.ilike(f"%{escaped}%", escape="\\"))
    rows: list[tuple[Document, uuid.UUID | None]] = [
        (row[0], row[1])
        for row in await session.execute(
            paginate(stmt, Document.created_at, Document.id, cursor, limit)
        )
    ]
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1][0]
        next_cursor = encode_cursor(last.created_at, last.id)
    return rows, next_cursor


async def delete_document(
    session: AsyncSession, scope: WorkspaceScope, document_id: uuid.UUID, storage: FileStorage
) -> None:
    """Delete per database-design §9, in one transaction, then remove the file."""
    document = await session.scalar(
        select(Document).where(
            Document.workspace_id == scope.workspace_id, Document.id == document_id
        )
    )
    if document is None:
        raise not_found()
    key = document.storage_key
    await session.execute(
        update(Job)
        .where(
            Job.workspace_id == scope.workspace_id,
            Job.document_id == document_id,
            Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
        )
        .values(status=JobStatus.CANCELLED.value, last_error_code="document_deleted")
    )
    # Evidence and citations keep their content snapshots; the source stays,
    # marked as no longer available. (Evidence chunk references are cleared here
    # once the evidence table exists — see the research migration.)
    await session.execute(
        update(Source)
        .where(Source.workspace_id == scope.workspace_id, Source.document_id == document_id)
        .values(document_id=None, availability=SourceAvailability.DOCUMENT_DELETED.value)
    )
    await _detach_evidence(session, scope, document_id)
    await session.delete(document)  # chunks cascade
    await session.commit()
    try:
        await storage.delete(key)
    except OSError:
        logger.warning("stored file could not be deleted", extra={"document_id": str(document_id)})


async def _detach_evidence(
    session: AsyncSession, scope: WorkspaceScope, document_id: uuid.UUID
) -> None:
    """Hook filled in by the research schema (evidence.document_chunk_id → NULL)."""
    from app.services import evidence_links

    await evidence_links.detach_document_chunks(session, scope, document_id)
