"""Document ingestion: read → parse / OCR → normalize → chunk → dedupe → embed → persist.

Idempotent: re-running for the same document replaces its chunks, so a job
re-delivered after a worker crash produces the same end state.

Chunks are embedded with a short contextual header (document title and
section path) prepended, which helps short chunks retrieve well; the stored
chunk text stays exactly as extracted.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from itertools import batched

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.documents import (
    Document,
    DocumentChunk,
    DocumentStatus,
    Source,
    SourceAvailability,
    SourceKind,
)
from app.providers.base import EmbeddingProvider
from app.rag.chunking import ChunkDraft, chunk_blocks
from app.rag.normalize import content_hash
from app.rag.ocr import build_ocr_engine, ocr_options
from app.rag.parsing import ParsedDocument, ParseError, parse_document
from app.rag.storage import FileStorage

logger = logging.getLogger("orbit.ingestion")
EMBED_BATCH = 64


class DocumentMissing(Exception):
    """The document was deleted before ingestion ran."""


def embedding_input(title: str, section_path: str | None, chunk_text: str) -> str:
    header = title if not section_path else f"{title} — {section_path}"
    return f"{header}\n\n{chunk_text}"


async def ingest_document(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    document_id: uuid.UUID,
    storage: FileStorage,
    embedder: EmbeddingProvider,
    settings: Settings,
) -> Document:
    document = await session.scalar(
        select(Document).where(Document.workspace_id == workspace_id, Document.id == document_id)
    )
    if document is None:
        raise DocumentMissing(str(document_id))
    if document.status == DocumentStatus.READY.value:
        return document
    # Capture what we need before committing (safe even with expire_on_commit=True).
    storage_key, media_type, title = document.storage_key, document.media_type, document.title
    document.status = DocumentStatus.PROCESSING.value
    await session.commit()

    ocr, options = build_ocr_engine(settings), ocr_options(settings)

    def parse_and_chunk(data: bytes) -> tuple[ParsedDocument, list[ChunkDraft]]:
        parsed = parse_document(media_type, data, ocr=ocr, options=options)
        return parsed, _dedupe(
            chunk_blocks(parsed.blocks, settings.chunk_size_words, settings.chunk_overlap_words)
        )

    try:
        data = await storage.read(storage_key)
        # CPU-bound parsing and OCR run off the event loop, so lease and presence
        # heartbeats keep running while a large or scanned PDF is processed.
        parsed, drafts = await asyncio.to_thread(parse_and_chunk, data)
    except (ParseError, FileNotFoundError) as exc:
        code = exc.code if isinstance(exc, ParseError) else "file_missing"
        await _mark_failed(session, document, code)
        logger.info("ingestion failed", extra={"document_id": str(document_id), "error_code": code})
        return document
    except Exception as exc:  # a parser bug or hostile file: fail the document, safely
        await _mark_failed(session, document, "parse_failed")
        logger.warning(
            "ingestion failed unexpectedly",
            extra={"document_id": str(document_id), "error_type": type(exc).__name__},
        )
        return document

    vectors: list[list[float]] = []
    for batch in batched(drafts, EMBED_BATCH):
        vectors.extend(
            await embedder.embed_documents(
                [embedding_input(title, d.section_path, d.text) for d in batch]
            )
        )

    await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    session.add_all(
        DocumentChunk(
            workspace_id=workspace_id,
            document_id=document.id,
            chunk_index=index,
            text=draft.text,
            content_hash=content_hash(draft.text),
            page_start=draft.page_start,
            page_end=draft.page_end,
            section_path=draft.section_path,
            char_start=draft.char_start,
            char_end=draft.char_end,
            token_count=draft.token_count,
            embedding=vector,
            embedding_model=f"{embedder.name}:{embedder.model}",
        )
        for index, (draft, vector) in enumerate(zip(drafts, vectors, strict=True))
    )
    await session.execute(
        insert(Source)
        .values(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            kind=SourceKind.DOCUMENT.value,
            document_id=document.id,
            title=document.title,
            availability=SourceAvailability.AVAILABLE.value,
        )
        .on_conflict_do_update(
            index_elements=[Source.workspace_id, Source.document_id],
            index_where=text("document_id IS NOT NULL"),
            set_={"title": document.title, "updated_at": func.now()},
        )
    )
    document.status = DocumentStatus.READY.value
    document.error_code = None
    document.page_count = parsed.page_count
    document.chunk_count = len(drafts)
    document.metadata_ = {
        **parsed.metadata,
        "embedding_model": f"{embedder.name}:{embedder.model}",
        "chunk_size_words": settings.chunk_size_words,
        "chunk_overlap_words": settings.chunk_overlap_words,
    }
    await session.commit()
    logger.info("document ingested", extra={"document_id": str(document_id), "chunks": len(drafts)})
    return document


def _dedupe(drafts: list[ChunkDraft]) -> list[ChunkDraft]:
    seen: set[str] = set()
    unique: list[ChunkDraft] = []
    for draft in drafts:
        key = content_hash(draft.text)
        if key not in seen:
            seen.add(key)
            unique.append(draft)
    return unique


async def _mark_failed(session: AsyncSession, document: Document, code: str) -> None:
    document.status = DocumentStatus.FAILED.value
    document.error_code = code
    await session.commit()
