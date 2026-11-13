"""Job handlers, wired to their dependencies."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.jobs import Job
from app.providers.base import EmbeddingProvider, ProviderError
from app.rag.ingestion import DocumentMissing, ingest_document
from app.rag.storage import FileStorage
from app.workers.runner import JobCancelled, RetryableJobError


@dataclass
class IngestionHandler:
    settings: Settings
    storage: FileStorage
    embedder: EmbeddingProvider

    async def __call__(self, job: Job, session: AsyncSession) -> None:
        if job.document_id is None:
            raise JobCancelled("target_missing")
        try:
            await ingest_document(
                session,
                workspace_id=job.workspace_id,
                document_id=job.document_id,
                storage=self.storage,
                embedder=self.embedder,
                settings=self.settings,
            )
        except DocumentMissing as exc:
            raise JobCancelled("target_missing") from exc
        except ProviderError as exc:
            # Leave the document pending so the retry can pick it up again.
            raise RetryableJobError("embedding_unavailable") from exc
