"""Retrieval evaluation gate (runs in CI with the deterministic embedder)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.evaluation.retrieval import evaluate
from app.models.jobs import EvaluationRun
from app.providers.embeddings import DeterministicHashEmbedding
from app.providers.rerankers import LexicalReranker

pytestmark = pytest.mark.db


async def test_retrieval_eval_meets_thresholds_and_is_recorded(
    migrated_database: str, make_settings: Callable[..., Settings]
) -> None:
    settings = make_settings(database_url=migrated_database)
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        report = await evaluate(
            sessionmaker, settings, DeterministicHashEmbedding(dimensions=384), LexicalReranker()
        )
        assert report["status"] == "passed", report["threshold_failures"]
        assert set(report["results"]) == {"semantic", "keyword", "hybrid", "reranked"}
        hybrid = report["results"]["hybrid"]["overall"]
        assert hybrid["recall@5"] >= report["results"]["semantic"]["overall"]["recall@5"]
        async with sessionmaker() as session:
            run = await session.scalar(select(EvaluationRun))
        assert run is not None
        assert (run.suite, run.status, run.scope) == ("retrieval", "passed", "system")
    finally:
        await engine.dispose()
