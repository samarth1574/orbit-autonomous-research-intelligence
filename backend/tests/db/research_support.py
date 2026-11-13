"""Shared helpers for research API / recovery tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.config import Settings
from app.providers.embeddings import DeterministicHashEmbedding
from app.rag.retrieval import Retriever
from app.research.runtime import ResearchDeps
from app.tools.defaults import network_tools
from app.tools.kb import kb_tools
from app.tools.registry import ToolRegistry


def research_deps(engine: AsyncEngine, settings: Settings) -> ResearchDeps:
    embedder = DeterministicHashEmbedding(dimensions=384)
    return ResearchDeps(
        settings=settings,
        sessionmaker=async_sessionmaker(engine, expire_on_commit=False),
        registry=ToolRegistry([*kb_tools(), *network_tools(settings)]),
        retriever=Retriever(embedder),
        embedder=embedder,
    )


@asynccontextmanager
async def checkpointer(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    conninfo = (
        make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    )
    pool = AsyncConnectionPool(
        conninfo=conninfo,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c search_path=langgraph",
        },
        min_size=1,
        max_size=2,
        open=False,
    )
    await pool.open()
    try:
        saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]  # pool of dict-row connections
        await saver.setup()
        yield saver
    finally:
        await pool.close()
