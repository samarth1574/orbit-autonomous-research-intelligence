"""Phase 11 evaluation gates on PostgreSQL (deterministic embeddings, CI).

retrieval-v2, security-v1 and research-v1 run against their thresholds in
`evals/thresholds/`; the CLI is exercised end to end against the test
database. Known gaps (documented in the datasets) may fail as advisory cases,
but any *other* failure fails these tests.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.evaluation import research_suite, retrieval_v2, security
from app.evaluation.cli import main
from app.evaluation.framework import Status, SuiteResult
from app.models.jobs import EvaluationRun
from app.providers.embeddings import DeterministicHashEmbedding
from app.providers.rerankers import LexicalReranker
from tests.ocr_support import TESSERACT

pytestmark = pytest.mark.db


@pytest.fixture
async def sessionmaker(migrated_database: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def settings(
    make_settings: Callable[..., Settings], migrated_database: str, tmp_path: Path
) -> Settings:
    return make_settings(database_url=migrated_database, storage_dir=tmp_path)


def _known_gap_ids(cases: list[dict[str, object]]) -> set[str]:
    return {str(c["id"]) for c in cases if c.get("known_gap")}


def _assert_gated(result: SuiteResult) -> None:
    assert result.status is Status.PASS, (
        result.failed_case_ids(mandatory_only=True),
        [m.key for m in result.failed_metrics(mandatory_only=True)],
    )
    gated = [m for m in result.metrics if m.threshold is not None]
    assert gated, "the suite must be gated by thresholds"
    assert all(m.denominator > 0 for m in gated), [m.key for m in gated if not m.denominator]


async def test_retrieval_v2_meets_thresholds_with_deterministic_embeddings(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    result = await retrieval_v2.evaluate_v2(
        sessionmaker, settings, DeterministicHashEmbedding(dimensions=384), LexicalReranker()
    )
    _assert_gated(result)
    for strategy in ("semantic", "keyword", "hybrid", "reranked"):
        assert result.metric("foreign_chunks_returned", strategy).numerator == 0
    assert result.metric("page_attribution").score == 1.0
    assert result.metric("uploads_sniffed_and_ready").score == 1.0
    assert result.metric("isolation_control_found").score == 1.0
    # Every category of the dataset is represented and every mandatory check held.
    categories = {c.category for c in result.cases}
    assert {"isolation", "page_aware", "missing_evidence", "upload", "near_duplicate"} <= categories
    assert not result.failed_case_ids(mandatory_only=True)
    # One configuration record per strategy, with what was measured.
    assert [c["config"] for c in result.configs] == ["semantic", "keyword", "hybrid", "reranked"]
    for record in result.configs:
        assert record["embedding_dimensions"] == 384
        assert record["chunking"]["size_words"] == settings.chunk_size_words
        assert record["execution_ms"] > 0
    assert result.configs[3]["rerank_candidates"] == retrieval_v2.RERANK_CANDIDATES
    async with sessionmaker() as session:
        run = await session.scalar(
            select(EvaluationRun).where(EvaluationRun.dataset_version == "retrieval-v2")
        )
    assert run is not None
    assert (run.suite, run.status) == ("retrieval-v2", "passed")


async def test_security_suite_fails_only_on_documented_known_gaps(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    result = await security.evaluate_security(settings, sessionmaker)
    _assert_gated(result)
    known = _known_gap_ids(security.load_dataset()["cases"])
    assert set(result.failed_case_ids()) <= known, set(result.failed_case_ids()) - known
    by_category: dict[str, list[str]] = {}
    for case in result.cases:
        by_category.setdefault(case.category, []).append(case.status.value)
    assert set(by_category["ssrf"]) == {"PASS"}
    assert set(by_category["tool_allowlist"]) == {"PASS"}
    assert set(by_category["plan_validation"]) == {"PASS"}
    assert set(by_category["workspace_isolation"]) == {"PASS"}
    assert set(by_category["upload_safety"]) == {"PASS"}
    # Every injection payload was actually retrieved, so the suite tested something.
    assert result.metric("injection_retrieved_rate").score == 1.0


async def test_research_suite_meets_thresholds(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    result = await research_suite.evaluate_research(
        sessionmaker, settings, DeterministicHashEmbedding(dimensions=384)
    )
    _assert_gated(result)
    for name in (
        "task_completion_rate",
        "expected_outcome_rate",
        "tool_selection_validity",
        "citation_validity",
        "citation_completeness",
        "injection_resistance",
        "resource_limit_compliance",
        "report_validity",
        "stop_reason_recorded",
    ):
        assert result.metric(name).score == 1.0, name
    assert result.metric("unsupported_claim_rate").numerator == 0
    rs03 = next(c for c in result.cases if c.id == "rs-03")
    assert rs03.status is Status.PASS  # all three planted knowledge-base conflicts
    known = _known_gap_ids(research_suite.load_dataset()["objectives"])
    assert {c.id for c in result.cases if c.gating_failure} == set()
    assert {c.id for c in result.cases if c.known_gap} <= known


def test_cli_runs_every_category_against_the_database(
    migrated_database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATABASE_URL", migrated_database)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    for name in ("LLM_PROVIDER", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    out = tmp_path / "all.json"
    code = main(["run", "--output", str(out)])
    results = json.loads(out.read_text())
    statuses = {s["suite"]: s["status"] for s in results["suites"]}
    # Without Tesseract the extraction suite is BLOCKED (exit 2), never passed.
    extraction = "PASS" if TESSERACT else "BLOCKED"
    assert statuses == {
        "retrieval-v1": "PASS",
        "retrieval-v2": "PASS",
        "security-v1": "PASS",
        "research-v1": "PASS",
        "extraction-v1": extraction,
        "research-v1-live": "SKIPPED",
        "extraction-v1-live": "SKIPPED",
    }
    assert code == (0 if TESSERACT else 2) == results["exit_code"]
