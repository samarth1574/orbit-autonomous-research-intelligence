"""Worker entry point: `uv run python -m app.workers`."""

from __future__ import annotations

import asyncio
import signal

from app.core.config import ensure_safe_configuration, get_settings
from app.core.logging import configure_logging
from app.db.session import Database
from app.models.jobs import JobKind
from app.providers.registry import build_embedding_provider
from app.rag.storage import FileStorage
from app.workers.handlers import IngestionHandler
from app.workers.runner import Handler, Worker


async def main() -> None:
    settings = get_settings()
    ensure_safe_configuration(settings)
    configure_logging(settings.log_level)
    database = Database(settings)
    handlers: dict[JobKind, Handler] = {
        JobKind.DOCUMENT_INGESTION: IngestionHandler(
            settings=settings,
            storage=FileStorage(settings.storage_dir),
            embedder=build_embedding_provider(settings),
        ),
    }
    worker = Worker(database.sessionmaker, handlers)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)
    try:
        await worker.run_forever()
    finally:
        await database.dispose()


if __name__ == "__main__":
    asyncio.run(main())
