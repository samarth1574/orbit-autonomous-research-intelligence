"""The research lifecycle over HTTP, executed by the real worker (deterministic mode)."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.api.stream import StreamSlots
from app.core.config import Settings
from app.main import create_app
from app.models.jobs import JobKind
from app.models.research import ResearchReport
from app.workers.handlers import IngestionHandler
from app.workers.research_handler import ResearchHandler
from app.workers.runner import Handler, Worker
from tests.db.conftest import as_user
from tests.db.research_support import checkpointer, research_deps

pytestmark = pytest.mark.db

ALICE, BOB = as_user("dev-alice"), as_user("dev-bob")
CORPUS = Path(__file__).resolve().parents[3] / "evals" / "datasets" / "retrieval" / "v1" / "corpus"
OBJECTIVE = (
    "Analyse the impact of artificial intelligence on India's employment market over the next "
    "five years. Compare opportunities and risks across IT, manufacturing, healthcare"
    " and education."
)


@pytest.fixture
def settings(
    make_settings: Callable[..., Settings], migrated_database: str, tmp_path: Path
) -> Settings:
    return make_settings(
        database_url=migrated_database, dev_auth_enabled=True, storage_dir=tmp_path
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
async def engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    yield engine
    await engine.dispose()


async def drain(app: FastAPI, engine: AsyncEngine, settings: Settings, database_url: str) -> int:
    async with checkpointer(database_url) as saver:
        handlers: dict[JobKind, Handler] = {
            JobKind.DOCUMENT_INGESTION: IngestionHandler(
                settings, app.state.storage, app.state.embedder
            ),
            JobKind.RESEARCH_TASK: ResearchHandler(research_deps(engine, settings), saver),
        }
        worker = Worker(async_sessionmaker(engine, expire_on_commit=False), handlers)
        count = 0
        while await worker.run_once():
            count += 1
        return count


def _strip(response: Any) -> dict[str, Any]:
    error: dict[str, Any] = response.json()["error"]
    return {k: v for k, v in error.items() if k != "request_id"}


async def test_research_lifecycle_over_http(
    client: TestClient,
    app: FastAPI,
    engine: AsyncEngine,
    settings: Settings,
    migrated_database: str,
) -> None:
    for name in (
        "ai-manufacturing-jobs.md",
        "ai-healthcare-diagnostics.md",
        "it-services-genai.md",
    ):
        assert (
            client.post(
                "/api/documents",
                headers=ALICE,
                files={"file": (name, (CORPUS / name).read_bytes())},
            ).status_code
            == 202
        )
    await drain(app, engine, settings, migrated_database)

    body = {"objective": OBJECTIVE, "mode": "standard"}
    created = client.post(
        "/api/research", headers={**ALICE, "Idempotency-Key": "lifecycle-1"}, json=body
    )
    assert created.status_code == 202
    task = created.json()["task"]
    assert (task["status"], task["generation_mode"]) == ("queued", "deterministic")
    assert created.json()["links"]["stream"] == f"/api/research/{task['id']}/stream"
    again = client.post(
        "/api/research", headers={**ALICE, "Idempotency-Key": "lifecycle-1"}, json=body
    )
    assert again.json()["task"]["id"] == task["id"]  # idempotent create

    await drain(app, engine, settings, migrated_database)
    base = f"/api/research/{task['id']}"

    detail = client.get(base, headers=ALICE).json()
    assert detail["status"] == "completed", detail.get("error")
    assert detail["plan"]["sub_questions"]
    assert detail["steps"]
    assert {s["tool"] for s in detail["steps"]} >= {"knowledge_base_search", "academic_search"}
    assert detail["counts"]["evidence"] > 0
    assert detail["counts"]["claims"] > 0

    report = client.get(f"{base}/report", headers=ALICE).json()
    assert (report["status"], report["citation_validated"], report["guardrails"]["passed"]) == (
        "validated",
        True,
        True,
    )
    assert len(report["sections"]) == 15
    assert report["citations"]
    assert all(
        c["validation_status"] == "valid" and c["source"]["title"] for c in report["citations"]
    )

    quality = client.get(f"{base}/quality", headers=ALICE).json()
    assert quality["final"] is True
    assert quality["coverage"]["sub_questions_total"] >= 4

    claims = client.get(f"{base}/claims", headers=ALICE).json()["items"]
    claim = client.get(f"{base}/claims/{claims[0]['id']}", headers=ALICE).json()
    assert claim["evidence"]
    assert claim["verifications"]
    assert claim["provenance_path"], "claim should trace back to the objective"
    graph = client.get(
        f"{base}/provenance", headers=ALICE, params={"focus": f"claim:{claim['id']}", "depth": 2}
    ).json()
    assert any(n["kind"] == "claim" for n in graph["nodes"])
    assert all("from" in e for e in graph["edges"])
    assert client.get(f"{base}/evidence", headers=ALICE).json()["items"]
    conflicts = client.get(f"{base}/conflicts", headers=ALICE).json()["items"]
    assert all(
        c["conflict_type"] != "genuine" or c["resolution"] in ("unresolved", "resolved")
        for c in conflicts
    )

    markdown = client.get(f"{base}/export/markdown", headers=ALICE)
    assert markdown.headers["content-disposition"].endswith(f'orbit-report-{task["id"]}.md"')
    assert markdown.text.startswith("# ")
    exported = client.get(f"{base}/export/json", headers=ALICE).json()
    assert exported["schema_version"] == "orbit-export-v1"
    assert exported["evidence"]

    # SSE: full replay ends at the terminal event; Last-Event-ID resumes after it.
    with client.stream("GET", f"{base}/stream", headers=ALICE) as stream:
        text = stream.read().decode()
    ids = [int(i) for i in re.findall(r"^id: (\d+)$", text, flags=re.M)]
    assert ids == sorted(ids)
    assert ids[0] == 1
    assert "event: task.created" in text
    assert text.rstrip().endswith("}")
    assert re.findall(r"^event: (\S+)$", text, flags=re.M)[-1] == "task.completed"
    with client.stream(
        "GET", f"{base}/stream", headers={**ALICE, "Last-Event-ID": str(ids[-3])}
    ) as stream:
        tail = stream.read().decode()
    assert [int(i) for i in re.findall(r"^id: (\d+)$", tail, flags=re.M)] == ids[-2:]

    history = client.get(
        "/api/research", headers=ALICE, params={"status": "completed", "q": "employment"}
    ).json()
    assert [t["id"] for t in history["items"]] == [task["id"]]
    assert (
        client.get("/api/analytics/overview", headers=ALICE).json()["totals"]["tasks_completed"]
        == 1
    )
    assert (
        client.get("/api/evaluations/summary", headers=ALICE).json()["live"]["status"] == "skipped"
    )

    cancel = client.post(f"{base}/cancel", headers=ALICE)
    assert cancel.status_code == 409
    assert cancel.json()["error"]["details"][0]["issue"] == "task_not_cancellable"

    # IDOR: Bob cannot see or touch Alice's task; responses match an unknown ID.
    unknown = "/api/research/00000000-0000-4000-8000-000000000000"
    evidence_id = client.get(f"{base}/evidence", headers=ALICE).json()["items"][0]["id"]
    for suffix in (
        "",
        "/report",
        "/claims",
        f"/claims/{claim['id']}",
        "/evidence",
        f"/evidence/{evidence_id}",
        "/conflicts",
        "/quality",
        "/provenance",
        "/export/markdown",
        "/export/json",
    ):
        foreign, missing = (
            client.get(base + suffix, headers=BOB),
            client.get(unknown + suffix, headers=BOB),
        )
        assert foreign.status_code == missing.status_code == 404, suffix
        assert _strip(foreign) == _strip(missing)
    assert client.post(f"{base}/cancel", headers=BOB).status_code == 404
    assert client.get(f"{base}/stream", headers=BOB).status_code == 404
    assert client.get("/api/research", headers=BOB).json()["items"] == []


def test_cancelling_a_queued_task_is_immediate(client: TestClient) -> None:
    task = client.post(
        "/api/research", headers=ALICE, json={"objective": OBJECTIVE, "mode": "quick"}
    ).json()["task"]
    response = client.post(f"/api/research/{task['id']}/cancel", headers=ALICE)
    assert response.status_code == 202
    assert response.json()["status"] == "cancelled"
    assert (
        client.get(f"/api/research/{task['id']}/report", headers=ALICE).json()["error"]["details"][
            0
        ]["issue"]
        == "report_not_ready"
    )


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"objective": "too short"}, "body.objective"),
        (
            {
                "objective": OBJECTIVE,
                "sources": {"web": False, "academic": False, "documents": False},
            },
            "body.sources",
        ),
        ({"objective": OBJECTIVE, "mode": "turbo"}, "body.mode"),
        (
            {"objective": OBJECTIVE, "document_ids": ["00000000-0000-4000-8000-000000000000"]},
            "document_ids",
        ),
    ],
)
def test_invalid_research_requests_are_rejected(
    client: TestClient, body: dict[str, Any], field: str
) -> None:
    response = client.post("/api/research", headers=ALICE, json=body)
    assert response.status_code == 422
    assert field in [d["field"] for d in response.json()["error"]["details"]]


def test_research_requires_authentication(client: TestClient) -> None:
    assert client.post("/api/research", json={"objective": OBJECTIVE}).status_code == 401
    assert client.get("/api/research").status_code == 401


async def test_exports_refuse_a_report_that_failed_validation(
    client: TestClient,
    app: FastAPI,
    engine: AsyncEngine,
    settings: Settings,
    migrated_database: str,
) -> None:
    for name in ("ai-manufacturing-jobs.md", "it-services-genai.md"):
        client.post(
            "/api/documents", headers=ALICE, files={"file": (name, (CORPUS / name).read_bytes())}
        )
    await drain(app, engine, settings, migrated_database)
    created = client.post(
        "/api/research",
        headers=ALICE,
        json={"objective": OBJECTIVE, "mode": "quick", "sources": {"web": False}},
    )
    task_id = created.json()["task"]["id"]
    await drain(app, engine, settings, migrated_database)
    base = f"/api/research/{task_id}"

    exported = client.get(f"{base}/export/json", headers=ALICE)
    assert exported.status_code == 200, client.get(f"{base}/report", headers=ALICE).json()[
        "guardrails"
    ]["violations"]
    assert exported.json()["validation"]["status"] in ("VALID", "WARNING")
    assert (
        client.get(f"{base}/report", headers=ALICE).json()["guardrails"]["metadata"]["citations"][
            "total"
        ]
        > 0
    )

    # The validator blocks a report by rejecting it; exports must then refuse it.
    async with AsyncSession(engine) as session:
        report = await session.scalar(
            select(ResearchReport).where(ResearchReport.task_id == uuid.UUID(task_id))
        )
        assert report is not None
        report.status, report.citation_validated = "rejected", False
        await session.commit()
    for fmt in ("markdown", "json"):
        refused = client.get(f"{base}/export/{fmt}", headers=ALICE)
        assert refused.status_code == 409, fmt
        assert refused.json()["error"]["details"][0]["issue"] == "report_not_validated"
    shown = client.get(f"{base}/report", headers=ALICE).json()
    assert shown["status"] == "rejected"  # still inspectable, with its guardrail results


async def test_task_detail_reports_a_structured_termination(
    client: TestClient,
    app: FastAPI,
    engine: AsyncEngine,
    settings: Settings,
    migrated_database: str,
) -> None:
    client.post(
        "/api/documents",
        headers=ALICE,
        files={"file": ("it.md", (CORPUS / "it-services-genai.md").read_bytes())},
    )
    await drain(app, engine, settings, migrated_database)
    created = client.post(
        "/api/research",
        headers=ALICE,
        json={"objective": OBJECTIVE, "mode": "quick", "sources": {"web": False}},
    )
    task_id = created.json()["task"]["id"]
    assert client.get(f"/api/research/{task_id}", headers=ALICE).json()["termination"] is None
    await drain(app, engine, settings, migrated_database)
    detail = client.get(f"/api/research/{task_id}", headers=ALICE).json()
    termination = detail["termination"]
    assert termination["stop_reason"] == detail["stop_reason"]
    assert termination["terminal"] is True
    assert termination["code"] != "UNKNOWN"


async def test_results_survive_an_api_restart(
    settings: Settings, engine: AsyncEngine, migrated_database: str
) -> None:
    """Everything is read back through a new app instance and connection pool."""
    before: dict[str, Any] = {}
    first = create_app(settings)
    with TestClient(first) as client:
        client.post(
            "/api/documents",
            headers=ALICE,
            files={"file": ("it.md", (CORPUS / "it-services-genai.md").read_bytes())},
        )
        await drain(first, engine, settings, migrated_database)
        task_id = client.post(
            "/api/research",
            headers=ALICE,
            json={"objective": OBJECTIVE, "mode": "quick", "sources": {"web": False}},
        ).json()["task"]["id"]
        await drain(first, engine, settings, migrated_database)
        base = f"/api/research/{task_id}"
        for key, path in {
            "history": "/api/research",
            "report": f"{base}/report",
            "evidence": f"{base}/evidence",
            "claims": f"{base}/claims",
            "provenance": f"{base}/provenance",
            "export": f"{base}/export/json",
        }.items():
            response = client.get(path, headers=ALICE)
            assert response.status_code == 200, key
            before[key] = response.json()
    assert before["report"]["status"] == "validated"

    second = create_app(settings)  # "restarted" API: new state, engine and pool
    with TestClient(second) as client:
        assert client.get("/api/ready").status_code == 200
        history = client.get("/api/research", headers=ALICE).json()
        assert [t["id"] for t in history["items"]] == [t["id"] for t in before["history"]["items"]]
        report = client.get(f"{base}/report", headers=ALICE).json()
        assert (report["id"], report["citations"]) == (
            before["report"]["id"],
            before["report"]["citations"],
        )
        assert client.get(f"{base}/evidence", headers=ALICE).json() == before["evidence"]
        assert client.get(f"{base}/claims", headers=ALICE).json() == before["claims"]
        assert client.get(f"{base}/provenance", headers=ALICE).json() == before["provenance"]
        exported = client.get(f"{base}/export/json", headers=ALICE).json()
        assert exported["report"] == before["export"]["report"]
        assert client.get(f"{base}/report", headers=BOB).status_code == 404


def test_open_streams_are_capped_per_user_and_released_on_close(
    client: TestClient, app: FastAPI
) -> None:
    """Audit M2 (cap per user) and L3 (non-ASCII digits in Last-Event-ID)."""
    task_id = client.post(
        "/api/research",
        headers=ALICE,
        json={"objective": OBJECTIVE, "mode": "quick", "sources": {"web": False}},
    ).json()["task"]["id"]
    assert client.post(f"/api/research/{task_id}/cancel", headers=ALICE).status_code == 202
    stream = f"/api/research/{task_id}/stream"

    app.state.stream_slots = StreamSlots(per_user=1)
    for _ in range(3):  # sequential streams of a finished task: each slot is released
        with client.stream("GET", stream, headers=ALICE) as response:
            assert response.status_code == 200
            assert "task.cancelled" in response.read().decode()
    assert app.state.stream_slots.open_for(uuid.UUID(_me(client)["user"]["id"])) == 0

    app.state.stream_slots = StreamSlots(per_user=0)
    refused = client.get(stream, headers=ALICE)
    assert refused.status_code == 429
    assert refused.json()["error"]["details"][0]["issue"] == "too_many_streams"

    app.state.stream_slots = StreamSlots(per_user=1)
    superscript_two = bytes([0xB2])  # "²" in latin-1: isdigit() is True, int() rejects it
    headers = {key.encode(): value.encode() for key, value in ALICE.items()}
    headers[b"Last-Event-ID"] = superscript_two
    with client.stream("GET", stream, headers=headers) as response:
        assert response.status_code == 200  # ignored, not a 500


def _me(client: TestClient) -> dict[str, Any]:
    me: dict[str, Any] = client.get("/api/auth/me", headers=ALICE).json()
    return me
