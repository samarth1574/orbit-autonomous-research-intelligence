"""Documents, chunks and sources (docs/database-design.md §4).

Workspace integrity: child rows reference parents through composite
`(workspace_id, id)` foreign keys, so a row can never point at a row in
another workspace. Deletion semantics (database-design §9) are implemented
explicitly in `app.services.documents.delete_document` inside one transaction,
which is why these foreign keys use the default (restrict) action except where
a cascade is intended.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, check_in, new_id

# Fixed by migration 0002. Changing it requires a new migration and re-embedding;
# the app refuses to start if EMBEDDING_DIMENSIONS disagrees (see main.py).
EMBEDDING_DIMENSIONS = 384


class DocumentStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class SourceKind(StrEnum):
    DOCUMENT = "document"
    WEB_PAGE = "web_page"
    ACADEMIC_PAPER = "academic_paper"


class SourceAvailability(StrEnum):
    AVAILABLE = "available"
    DOCUMENT_DELETED = "document_deleted"


class Document(TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "content_sha256"),
        CheckConstraint(check_in("status", tuple(s.value for s in DocumentStatus)), name="status"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index(
            "ix_documents_workspace_created",
            "workspace_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index("ix_documents_workspace_status", "workspace_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    title: Mapped[str]
    original_filename: Mapped[str]
    media_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    content_sha256: Mapped[str]
    storage_key: Mapped[str]
    status: Mapped[str]
    error_code: Mapped[str | None]
    page_count: Mapped[int | None] = mapped_column(Integer)
    chunk_count: Mapped[int | None] = mapped_column(Integer)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("document_id", "chunk_index"),
        UniqueConstraint("workspace_id", "document_id", "content_hash"),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name="fk_document_chunks_document",
            ondelete="CASCADE",
        ),
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunks_tsv", "tsv", postgresql_using="gin"),
        Index("ix_document_chunks_workspace_document", "workspace_id", "document_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID]
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str]
    content_hash: Mapped[str]
    page_start: Mapped[int | None] = mapped_column(Integer)
    page_end: Mapped[int | None] = mapped_column(Integer)
    section_path: Mapped[str | None]
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    token_count: Mapped[int] = mapped_column(Integer)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str | None]
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', text)", persisted=True)
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Source(TimestampMixin, Base):
    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint(check_in("kind", tuple(k.value for k in SourceKind)), name="kind"),
        CheckConstraint(
            check_in("availability", tuple(a.value for a in SourceAvailability)),
            name="availability",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name="fk_sources_document",
        ),
        Index(
            "uq_sources_workspace_canonical_url",
            "workspace_id",
            "canonical_url",
            unique=True,
            postgresql_where=text("canonical_url IS NOT NULL"),
        ),
        Index(
            "uq_sources_workspace_document",
            "workspace_id",
            "document_id",
            unique=True,
            postgresql_where=text("document_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    kind: Mapped[str]
    document_id: Mapped[uuid.UUID | None]
    url: Mapped[str | None]
    canonical_url: Mapped[str | None]
    title: Mapped[str]
    authors: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    publisher: Mapped[str | None]
    published_at: Mapped[date | None]
    external_ids: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    quality: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    availability: Mapped[str] = mapped_column(server_default=SourceAvailability.AVAILABLE.value)
