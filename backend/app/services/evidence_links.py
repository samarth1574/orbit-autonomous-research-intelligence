"""Clears evidence → chunk references before a document's chunks are deleted.

The evidence table is created with the research schema (Phase 6). Until then
this is a no-op; afterwards it nulls `evidence.document_chunk_id` for the
document's chunks so evidence snapshots survive document deletion.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import WorkspaceScope


async def detach_document_chunks(
    session: AsyncSession, scope: WorkspaceScope, document_id: uuid.UUID
) -> None:
    return None
