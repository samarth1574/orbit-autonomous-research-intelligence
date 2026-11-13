"""Worker entry point: `uv run python -m app.workers`."""

from __future__ import annotations

import asyncio
import signal

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings, ensure_safe_configuration, get_settings
from app.core.logging import configure_logging
from app.db.session import Database
from app.models.jobs import JobKind
from app.providers.registry import build_embedding_provider, build_llm_provider, build_reranker
from app.rag.retrieval import Retriever
from app.rag.storage import FileStorage
from app.research.runtime import ResearchDeps
from app.tools.defaults import network_tools
from app.tools.kb import kb_tools
from app.tools.registry import ToolRegistry
from app.workers.handlers import IngestionHandler
from app.workers.research_handler import ResearchHandler
from app.workers.runner import Handler, Worker


def libpq_url(settings: Settings) -> str:
    url = settings.sqlalchemy_url().set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


async def open_checkpointer(settings: Settings) -> tuple[AsyncPostgresSaver, AsyncConnectionPool]:
    """LangGraph checkpoints in the `langgraph` schema (created by migration 0003)."""
    pool = AsyncConnectionPool(
        conninfo=libpq_url(settings),
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c search_path=langgraph",
        },
        min_size=1,
        max_size=4,
        open=False,
    )
    await pool.open()
    saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]  # pool of dict-row connections
    await saver.setup()
    return saver, pool


async def main() -> None:
    settings = get_settings()
    ensure_safe_configuration(settings)
    configure_logging(settings.log_level)
    database = Database(settings)
    embedder = build_embedding_provider(settings)
    http = httpx.AsyncClient(follow_redirects=False)
    checkpointer, pool = await open_checkpointer(settings)
    deps = ResearchDeps(
        settings=settings,
        sessionmaker=database.sessionmaker,
        registry=ToolRegistry([*kb_tools(), *network_tools(settings)]),
        retriever=Retriever(embedder, build_reranker(settings)),
        embedder=embedder,
        http=http,
        llm=build_llm_provider(settings),
    )
    handlers: dict[JobKind, Handler] = {
        JobKind.DOCUMENT_INGESTION: IngestionHandler(
            settings=settings, storage=FileStorage(settings.storage_dir), embedder=embedder
        ),
        JobKind.RESEARCH_TASK: ResearchHandler(deps, checkpointer),
    }
    worker = Worker(database.sessionmaker, handlers)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)
    try:
        await worker.run_forever()
    finally:
        await http.aclose()
        await pool.close()
        await database.dispose()


if __name__ == "__main__":
    asyncio.run(main())
