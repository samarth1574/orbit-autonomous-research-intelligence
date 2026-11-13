"""Clears evidence → chunk references before a document's chunks are deleted.

It nulls `evidence.document_chunk_id` for the
document's chunks so evidence snapshots survive document deletion.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import WorkspaceScope
from app.models.documents import DocumentChunk
from app.models.research import Evidence


async def detach_document_chunks(
    session: AsyncSession, scope: WorkspaceScope, document_id: uuid.UUID
) -> None:
    chunk_ids = select(DocumentChunk.id).where(
        DocumentChunk.workspace_id == scope.workspace_id, DocumentChunk.document_id == document_id
    )
    await session.execute(
        update(Evidence)
        .where(
            Evidence.workspace_id == scope.workspace_id, Evidence.document_chunk_id.in_(chunk_ids)
        )
        .values(document_chunk_id=None)
    )
