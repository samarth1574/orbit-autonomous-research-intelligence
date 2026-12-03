"""Documents end to end: upload API, IDOR isolation, ingestion worker, retrieval, deletion."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.auth.principal import WorkspaceScope
from app.core.config import OcrEngineKind, Settings
from app.main import create_app
from app.models.documents import DocumentChunk, Source
from app.models.jobs import Job, JobKind
from app.rag.retrieval import RetrievalStrategy
from app.workers.handlers import IngestionHandler
from app.workers.runner import Worker
from tests.db.conftest import as_user
from tests.ocr_support import requires_tesseract, text_image
from tests.rag_fixtures import MARKDOWN_DOC, make_docx, make_encrypted_pdf, make_pdf

pytestmark = pytest.mark.db

ALICE, BOB = as_user("dev-alice"), as_user("dev-bob")
HEALTH_TEXT = (
    "Hospitals in Kerala adopted AI triage assistants in 2025. Nurses reported that "
    "triage queues fell by a third, while radiologists used models to prioritise scans."
)


@pytest.fixture
def rag_settings(
    make_settings: Callable[..., Settings], migrated_database: str, tmp_path: Path
) -> Settings:
    return make_settings(
        database_url=migrated_database,
        dev_auth_enabled=True,
        storage_dir=tmp_path,
        chunk_size_words=60,
        chunk_overlap_words=10,
    )


@pytest.fixture
def app(rag_settings: Settings) -> FastAPI:
    return create_app(rag_settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
async def engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    yield engine
    await engine.dispose()


def upload(
    client: TestClient, who: dict[str, str], name: str, data: bytes, title: str | None = None
) -> httpx2.Response:
    form = {"title": title} if title else None
    return client.post("/api/documents", headers=who, files={"file": (name, data)}, data=form)


async def drain(app: FastAPI, engine: AsyncEngine) -> int:
    """Run the real worker until the queue is empty; returns jobs processed."""
    settings: Settings = app.state.settings
    handler = IngestionHandler(settings, app.state.storage, app.state.embedder)
    worker = Worker(
        async_sessionmaker(engine, expire_on_commit=False), {JobKind.DOCUMENT_INGESTION: handler}
    )
    count = 0
    while await worker.run_once():
        count += 1
    return count


# --- upload API ------------------------------------------------------------------


def test_upload_detects_type_enqueues_ingestion_and_is_listed(client: TestClient) -> None:
    response = upload(client, ALICE, "grid.md", MARKDOWN_DOC.encode(), title="Grid report")
    assert response.status_code == 202
    document = response.json()["document"]
    assert document["status"] == "pending"
    assert document["media_type"] == "text/markdown"
    assert document["title"] == "Grid report"
    listing = client.get("/api/documents", headers=ALICE).json()
    assert [d["id"] for d in listing["items"]] == [document["id"]]
    assert listing["next_cursor"] is None


def test_duplicate_upload_returns_conflict_with_existing_id(client: TestClient) -> None:
    first = upload(client, ALICE, "a.txt", b"same content here").json()["document"]
    second = upload(client, ALICE, "b.txt", b"same content here")
    assert second.status_code == 409
    details = second.json()["error"]["details"]
    assert {"field": "existing_document_id", "issue": first["id"]} in details
    # The same bytes in another workspace are not a duplicate.
    assert upload(client, BOB, "a.txt", b"same content here").status_code == 202


def test_unsupported_and_oversized_uploads_are_rejected(
    client: TestClient, rag_settings: Settings
) -> None:
    assert upload(client, ALICE, "malware.pdf", b"MZ\x90\x00binary").status_code == 415
    too_big = b"a" * (rag_settings.max_upload_mb * 1024 * 1024 + 1)
    assert upload(client, ALICE, "big.txt", too_big).status_code == 413
    assert upload(client, ALICE, "empty.txt", b"").status_code == 422


def test_oversized_bodies_are_refused_while_streaming(
    client: TestClient, rag_settings: Settings
) -> None:
    """Audit M1: the limit applies before the body is spooled, with or without
    Content-Length (a chunked upload of any size is cut off at the limit)."""
    limit = rag_settings.max_upload_mb * 1024 * 1024
    boundary = "orbit-test-boundary"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        'filename="big.txt"\r\nContent-Type: text/plain\r\n\r\n'
    ).encode()
    sent = {"bytes": 0}

    def chunked_body() -> Iterator[bytes]:
        yield head
        for _ in range(limit // (256 * 1024) + 4):
            sent["bytes"] += 256 * 1024
            yield b"a" * (256 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    response = client.post(
        "/api/documents",
        headers={**ALICE, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        content=chunked_body(),
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert client.get("/api/documents", headers=ALICE).json()["items"] == []


def test_pagination_walks_every_document_once(client: TestClient) -> None:
    ids = {
        upload(client, ALICE, f"d{i}.txt", f"document number {i}".encode()).json()["document"]["id"]
        for i in range(5)
    }
    seen: list[str] = []
    cursor: str | None = None
    while True:
        params = {"limit": "2", **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/documents", headers=ALICE, params=params).json()
        seen.extend(d["id"] for d in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == sorted(ids)
    assert (
        client.get("/api/documents", headers=ALICE, params={"cursor": "garbage"}).status_code == 400
    )


# --- IDOR: foreign and unknown resources are indistinguishable --------------------


def _without_request_id(response: httpx2.Response) -> dict[str, object]:
    error: dict[str, object] = response.json()["error"]
    return {key: value for key, value in error.items() if key != "request_id"}


def test_foreign_documents_are_indistinguishable_from_unknown(client: TestClient) -> None:
    doc_id = upload(client, ALICE, "a.md", MARKDOWN_DOC.encode()).json()["document"]["id"]
    unknown = "00000000-0000-4000-8000-000000000000"

    foreign_get = client.get(f"/api/documents/{doc_id}", headers=BOB)
    unknown_get = client.get(f"/api/documents/{unknown}", headers=BOB)
    assert foreign_get.status_code == unknown_get.status_code == 404
    assert _without_request_id(foreign_get) == _without_request_id(unknown_get)

    assert client.delete(f"/api/documents/{doc_id}", headers=BOB).status_code == 404
    assert client.get(f"/api/documents/{doc_id}", headers=ALICE).status_code == 200
    assert client.get("/api/documents", headers=BOB).json()["items"] == []


# --- ingestion worker ------------------------------------------------------------


async def test_worker_ingests_every_format_with_locations(
    client: TestClient, app: FastAPI, engine: AsyncEngine
) -> None:
    uploads = {
        "pdf": upload(client, ALICE, "study.pdf", make_pdf(["Page one on wages.", HEALTH_TEXT])),
        "docx": upload(client, ALICE, "study.docx", make_docx()),
        "md": upload(client, ALICE, "grid.md", MARKDOWN_DOC.encode()),
        "txt": upload(client, ALICE, "notes.txt", HEALTH_TEXT.encode()),
    }
    assert all(r.status_code == 202 for r in uploads.values())
    assert await drain(app, engine) == 4

    docs = {
        k: client.get(f"/api/documents/{r.json()['document']['id']}", headers=ALICE).json()
        for k, r in uploads.items()
    }
    assert {d["status"] for d in docs.values()} == {"ready"}
    assert all(d["chunk_count"] >= 1 and d["source_id"] for d in docs.values())
    assert docs["pdf"]["page_count"] == 2

    async with engine.connect() as conn:
        pages = (
            await conn.execute(
                select(DocumentChunk.page_start, DocumentChunk.page_end).where(
                    DocumentChunk.document_id == docs["pdf"]["id"]
                )
            )
        ).all()
        sections = (
            (
                await conn.execute(
                    select(DocumentChunk.section_path).where(
                        DocumentChunk.document_id == docs["docx"]["id"]
                    )
                )
            )
            .scalars()
            .all()
        )
        missing_vectors = await conn.scalar(
            select(func.count()).select_from(DocumentChunk).where(DocumentChunk.embedding.is_(None))
        )
    starts = [p[0] for p in pages if p[0] is not None]
    ends = [p[1] for p in pages if p[1] is not None]
    assert min(starts) == 1
    assert max(ends) == 2  # the chunk spans both PDF pages
    assert "Methods > Sampling" in sections
    assert missing_vectors == 0


async def test_unparseable_documents_fail_with_a_safe_code(
    client: TestClient, app: FastAPI, engine: AsyncEngine
) -> None:
    doc_id = upload(client, ALICE, "locked.pdf", make_encrypted_pdf("secret plans")).json()[
        "document"
    ]["id"]
    await drain(app, engine)
    document = client.get(f"/api/documents/{doc_id}", headers=ALICE).json()
    assert (document["status"], document["error_code"]) == ("failed", "encrypted_pdf")


@requires_tesseract
async def test_a_scanned_upload_is_recognised_with_an_ocr_summary(
    client: TestClient, app: FastAPI, engine: AsyncEngine
) -> None:
    scan = text_image(["Prior authorization request", "Member ID: XKP482913077", "CPT: 72148"])
    response = upload(client, ALICE, "fax-cover.png", scan)
    assert response.status_code == 202
    assert response.json()["document"]["media_type"] == "image/png"
    text_id = upload(client, ALICE, "notes.txt", HEALTH_TEXT.encode()).json()["document"]["id"]
    await drain(app, engine)

    document = client.get(
        f"/api/documents/{response.json()['document']['id']}", headers=ALICE
    ).json()
    assert document["status"] == "ready"
    assert document["chunk_count"] >= 1
    ocr = document["ocr"]
    assert ocr["engine"].startswith("tesseract")
    assert ocr["pages"] == [1]
    assert ocr["mean_confidence"] > 0.8
    assert ocr["low_confidence_pages"] == []
    assert "XKP482913077" not in str(ocr)  # a summary, never the recognised text
    assert client.get(f"/api/documents/{text_id}", headers=ALICE).json()["ocr"] is None
    async with engine.connect() as conn:
        chunks = (
            await conn.execute(
                select(DocumentChunk.text).where(DocumentChunk.document_id == document["id"])
            )
        ).scalars()
        assert any("XKP482913077" in chunk for chunk in chunks)


async def test_scans_fail_with_a_clear_code_when_ocr_is_disabled(
    rag_settings: Settings, engine: AsyncEngine
) -> None:
    app = create_app(rag_settings.model_copy(update={"ocr_engine": OcrEngineKind.NONE}))
    with TestClient(app) as client:
        doc_id = upload(client, ALICE, "scan.png", text_image(["Member ID: A1"])).json()[
            "document"
        ]["id"]
        await drain(app, engine)
        document = client.get(f"/api/documents/{doc_id}", headers=ALICE).json()
    assert (document["status"], document["error_code"]) == ("failed", "ocr_unavailable")


# --- retrieval ---------------------------------------------------------------------


async def _scope(client: TestClient, who: dict[str, str]) -> WorkspaceScope:
    me = client.get("/api/auth/me", headers=who).json()
    import uuid

    return WorkspaceScope(uuid.UUID(me["workspace"]["id"]), uuid.UUID(me["user"]["id"]))


@pytest.mark.parametrize("strategy", list(RetrievalStrategy))
async def test_retrieval_never_crosses_workspaces(
    client: TestClient, app: FastAPI, engine: AsyncEngine, strategy: RetrievalStrategy
) -> None:
    upload(client, ALICE, "alice.txt", HEALTH_TEXT.encode())
    upload(client, BOB, "bob.txt", (HEALTH_TEXT + " Bob's private copy.").encode())
    await drain(app, engine)

    for who in (ALICE, BOB):
        body = {"query": "AI triage in Kerala hospitals", "k": 5, "strategy": strategy.value}
        hits = client.post("/api/retrieval/search", headers=who, json=body).json()["hits"]
        assert hits, f"{strategy} returned nothing"
        own = client.get("/api/documents", headers=who).json()["items"]
        assert {h["document_id"] for h in hits} <= {d["id"] for d in own}


async def test_hybrid_retrieval_ranks_the_relevant_document_first(
    client: TestClient, app: FastAPI, engine: AsyncEngine
) -> None:
    upload(client, ALICE, "health.txt", HEALTH_TEXT.encode())
    upload(client, ALICE, "grid.md", MARKDOWN_DOC.encode())
    upload(client, ALICE, "study.docx", make_docx())
    await drain(app, engine)
    response = client.post(
        "/api/retrieval/search",
        headers=ALICE,
        json={"query": "battery storage cost per kilowatt-hour", "k": 3, "strategy": "hybrid"},
    ).json()
    top = response["hits"][0]
    assert top["document_title"] == "grid"
    assert top["scores"]["fused"] is not None
    assert response["embedding_model"].startswith("deterministic")


async def test_deleting_a_document_removes_chunks_but_keeps_the_source(
    client: TestClient, app: FastAPI, engine: AsyncEngine
) -> None:
    doc_id = upload(client, ALICE, "notes.txt", HEALTH_TEXT.encode()).json()["document"]["id"]
    await drain(app, engine)
    assert client.delete(f"/api/documents/{doc_id}", headers=ALICE).status_code == 204
    assert client.get(f"/api/documents/{doc_id}", headers=ALICE).status_code == 404
    async with engine.connect() as conn:
        chunks = await conn.scalar(select(func.count()).select_from(DocumentChunk))
        availability = await conn.scalar(select(Source.availability))
    assert chunks == 0
    assert availability == "document_deleted"
    body = {"query": "triage", "strategy": "keyword"}
    assert client.post("/api/retrieval/search", headers=ALICE, json=body).json()["hits"] == []


# --- job queue -------------------------------------------------------------------


async def test_one_active_job_per_document_and_skip_locked_claims(
    client: TestClient, engine: AsyncEngine
) -> None:
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.workers import queue

    upload(client, ALICE, "one.txt", b"first document text")
    upload(client, ALICE, "two.txt", b"second document text")
    async with (
        AsyncSession(engine, expire_on_commit=False) as s1,
        AsyncSession(engine, expire_on_commit=False) as s2,
    ):
        job_a = await queue.claim_next(s1, "worker-a")
        job_b = await queue.claim_next(s2, "worker-b")
        assert job_a is not None
        assert job_b is not None
        assert job_a.id != job_b.id
        assert await queue.claim_next(s1, "worker-c") is None  # nothing left to claim

        duplicate = Job(
            workspace_id=job_a.workspace_id, kind=job_a.kind, document_id=job_a.document_id
        )
        s1.add(duplicate)
        with pytest.raises(IntegrityError):
            await s1.commit()


async def test_an_unexpected_parser_error_fails_the_document_safely(
    client: TestClient, app: FastAPI, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit M6: a parser bug or hostile file must not leave a document `processing`."""
    from app.rag import ingestion

    def broken_parser(media_type: str, data: bytes, **_: object) -> object:
        raise RecursionError("pathological document")

    monkeypatch.setattr(ingestion, "parse_document", broken_parser)
    doc_id = upload(client, ALICE, "notes.txt", b"A perfectly ordinary text file.").json()[
        "document"
    ]["id"]
    await drain(app, engine)
    document = client.get(f"/api/documents/{doc_id}", headers=ALICE).json()
    assert (document["status"], document["error_code"]) == ("failed", "parse_failed")
