"""Retrieval evaluation (brief Part 7.4).

Ingests the deterministic corpus in `evals/datasets/retrieval/v1` into a
dedicated evaluation workspace through the real ingestion pipeline, runs every
query with every strategy through the real `Retriever`, and reports Hit@K,
Recall@K, Precision@K, MRR and nDCG@K — overall and per query kind. A chunk is
relevant when its text contains a labelled passage (case/whitespace-insensitive),
so labels do not depend on chunk boundaries.

Results are recorded in `evaluation_runs` and gated by
`evals/thresholds/retrieval-v1.json` for the embedding provider in use. A
provider without thresholds is recorded as `skipped`, never `passed`.

CLI (from backend/, with DATABASE_URL or POSTGRES_* set):

    uv run python -m app.evaluation.retrieval --embedding deterministic
    uv run python -m app.evaluation.retrieval --embedding local --reranker local
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.auth.principal import VerifiedIdentity, WorkspaceScope
from app.core.config import EmbeddingProviderKind, RerankerKind, Settings, get_settings
from app.db.base import new_id
from app.db.session import Database
from app.evaluation.metrics import mean_metrics, query_metrics, sum_metrics
from app.models.documents import Document, DocumentChunk, DocumentStatus, Source
from app.models.identity import AuthProvider
from app.models.jobs import EvaluationRun
from app.providers.base import EmbeddingProvider, Reranker
from app.providers.registry import build_embedding_provider, build_reranker
from app.rag.detect import MARKDOWN
from app.rag.ingestion import ingest_document
from app.rag.retrieval import RetrievalStrategy, Retriever
from app.rag.storage import FileStorage, storage_key
from app.services.identity import provision_principal

REPO_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = REPO_ROOT / "evals" / "datasets" / "retrieval" / "v1"
THRESHOLDS_FILE = REPO_ROOT / "evals" / "thresholds" / "retrieval-v1.json"
DATASET_VERSION = "retrieval-v1"
EVAL_IDENTITY = VerifiedIdentity(
    provider=AuthProvider.DEV, external_id="orbit-eval", display_name="ORBIT evaluation"
)


@dataclass(frozen=True)
class EvalQuery:
    id: str
    kind: str
    text: str
    passages: list[tuple[str, str]]


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def load_queries(dataset: Path = DATASET_DIR) -> list[EvalQuery]:
    queries = []
    for line in (dataset / "queries.jsonl").read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            passages = [(rel["doc"], rel["passage"]) for rel in row["relevant"]]
            queries.append(EvalQuery(row["id"], row["kind"], row["query"], passages))
    return queries


async def _ingest_corpus(
    session: AsyncSession,
    scope: WorkspaceScope,
    embedder: EmbeddingProvider,
    settings: Settings,
    storage: FileStorage,
    dataset: Path,
) -> dict[str, list[tuple[Any, str]]]:
    """Fresh ingest; returns doc filename → [(chunk_id, chunk_text)]."""
    # Fresh corpus in the dedicated evaluation workspace: sources first (they
    # reference documents), then documents (chunks cascade).
    await session.execute(delete(Source).where(Source.workspace_id == scope.workspace_id))
    await session.execute(delete(Document).where(Document.workspace_id == scope.workspace_id))
    await session.commit()
    names: dict[Any, str] = {}
    for path in sorted((dataset / "corpus").glob("*.md")):
        data = path.read_bytes()
        document_id = new_id()
        key = storage_key(scope.workspace_id, document_id)
        await storage.save(key, data)
        import hashlib

        session.add(
            Document(
                id=document_id,
                workspace_id=scope.workspace_id,
                uploaded_by=scope.user_id,
                title=path.stem.replace("-", " "),
                original_filename=path.name,
                media_type=MARKDOWN,
                size_bytes=len(data),
                content_sha256=hashlib.sha256(data).hexdigest(),
                storage_key=key,
                status=DocumentStatus.PENDING.value,
                metadata_={},
            )
        )
        await session.commit()
        await ingest_document(
            session,
            workspace_id=scope.workspace_id,
            document_id=document_id,
            storage=storage,
            embedder=embedder,
            settings=settings,
        )
        names[document_id] = path.name
    chunks: dict[str, list[tuple[Any, str]]] = {name: [] for name in names.values()}
    rows = await session.execute(
        select(DocumentChunk.id, DocumentChunk.document_id, DocumentChunk.text).where(
            DocumentChunk.workspace_id == scope.workspace_id
        )
    )
    for chunk_id, document_id, text in rows:
        chunks[names[document_id]].append((chunk_id, text))
    return chunks


async def evaluate(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    embedder: EmbeddingProvider,
    reranker: Reranker | None,
    *,
    strategies: list[RetrievalStrategy] | None = None,
    k: int = 5,
    dataset: Path = DATASET_DIR,
    thresholds_file: Path = THRESHOLDS_FILE,
    record: bool = True,
) -> dict[str, Any]:
    strategies = strategies or list(RetrievalStrategy)
    queries = load_queries(dataset)
    retriever = Retriever(embedder, reranker)
    started = datetime.now(UTC)
    with tempfile.TemporaryDirectory() as tmp:
        async with sessionmaker() as session:
            principal = await provision_principal(session, EVAL_IDENTITY)
            scope = principal.scope
            chunks = await _ingest_corpus(
                session, scope, embedder, settings, FileStorage(Path(tmp)), dataset
            )
            results: dict[str, Any] = {}
            for strategy in strategies:
                rows: list[dict[str, float]] = []
                by_kind: dict[str, list[dict[str, float]]] = {}
                first_relevant: dict[str, int | None] = {}
                strategy_started = time.perf_counter()
                for query in queries:
                    relevant = {
                        chunk_id
                        for doc, passage in query.passages
                        for chunk_id, text in chunks.get(doc, [])
                        if _norm(passage) in _norm(text)
                    }
                    hits = await retriever.search(
                        session, scope, query.text, k=k, strategy=strategy
                    )
                    flags = [h.chunk_id in relevant for h in hits]
                    row = query_metrics(flags, len(relevant), k)
                    rows.append(row)
                    by_kind.setdefault(query.kind, []).append(row)
                    first_relevant[query.id] = next(
                        (rank for rank, flag in enumerate(flags, start=1) if flag), None
                    )
                await session.commit()
                results[strategy.value] = {
                    "overall": mean_metrics(rows),
                    "by_kind": {kind: mean_metrics(r) for kind, r in sorted(by_kind.items())},
                    # Additive detail (does not change the metrics above): unrounded
                    # numerators, the first relevant rank per query, wall time.
                    "sums": sum_metrics(rows),
                    "first_relevant_rank": first_relevant,
                    "duration_ms": round((time.perf_counter() - strategy_started) * 1000, 1),
                }

        status, thresholds, failures = _gate(results, embedder, thresholds_file)
        report: dict[str, Any] = {
            "suite": "retrieval",
            "dataset_version": DATASET_VERSION,
            "queries": len(queries),
            "k": k,
            "embedding": f"{embedder.name}:{embedder.model}",
            "reranker": retriever.reranker_name,
            "status": status,
            "threshold_failures": failures,
            "results": results,
        }
        if not record:
            return report
        recorded = {
            strategy: {"overall": block["overall"], "by_kind": block["by_kind"]}
            for strategy, block in results.items()
        }
        async with sessionmaker() as session:
            session.add(
                EvaluationRun(
                    scope="system",
                    suite="retrieval",
                    dataset_version=DATASET_VERSION,
                    code_version=__version__,
                    generation_mode="deterministic",
                    status=status,
                    metrics={
                        "k": k,
                        "results": recorded,
                        "embedding": report["embedding"],
                        "reranker": report["reranker"],
                    },
                    thresholds=thresholds,
                    provider={"embedding": report["embedding"], "reranker": report["reranker"]},
                    started_at=started,
                    completed_at=datetime.now(UTC),
                )
            )
            await session.commit()
    return report


def _gate(
    results: dict[str, Any], embedder: EmbeddingProvider, thresholds_file: Path
) -> tuple[str, dict[str, Any], list[str]]:
    all_thresholds: dict[str, Any] = (
        json.loads(thresholds_file.read_text()) if thresholds_file.exists() else {}
    )
    thresholds: dict[str, Any] = all_thresholds.get(embedder.name, {})
    if not thresholds:
        return "skipped", {}, [f"no thresholds for embedding provider {embedder.name!r}"]
    failures = [
        f"{strategy} {metric} {results[strategy]['overall'][metric]:.3f} < {minimum}"
        for strategy, gates in thresholds.items()
        if strategy in results
        for metric, minimum in gates.items()
        if results[strategy]["overall"][metric] < minimum
    ]
    return ("failed" if failures else "passed"), thresholds, failures


def format_table(report: dict[str, Any]) -> str:
    k = report["k"]
    metrics = [f"hit@{k}", f"recall@{k}", f"precision@{k}", "mrr", f"ndcg@{k}"]
    lines = [
        f"Retrieval eval {report['dataset_version']} · {report['queries']} queries · "
        f"embedding {report['embedding']} · reranker {report['reranker']} · {report['status']}",
        "",
        "| Strategy | " + " | ".join(metrics) + " | MRR keyword | MRR semantic |",
        "|---|" + "---|" * (len(metrics) + 2),
    ]
    for strategy, result in report["results"].items():
        overall, kinds = result["overall"], result["by_kind"]
        cells = [f"{overall[m]:.3f}" for m in metrics]
        cells += [f"{kinds.get(kind, {}).get('mrr', 0):.3f}" for kind in ("keyword", "semantic")]
        lines.append(f"| {strategy} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


async def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--embedding", choices=[k.value for k in EmbeddingProviderKind])
    parser.add_argument("--reranker", choices=[k.value for k in RerankerKind])
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--output", type=Path, help="write the JSON report here")
    args = parser.parse_args()

    overrides: dict[str, Any] = {}
    if args.embedding:
        overrides["embedding_provider"] = EmbeddingProviderKind(args.embedding)
    if args.reranker:
        overrides["reranker_provider"] = RerankerKind(args.reranker)
        overrides["reranker_enabled"] = True
    settings = get_settings().model_copy(update=overrides)
    database = Database(settings)
    try:
        report = await evaluate(
            database.sessionmaker,
            settings,
            build_embedding_provider(settings),
            build_reranker(settings),
            k=args.k,
        )
    finally:
        await database.dispose()
    print(format_table(report))
    for failure in report["threshold_failures"]:
        print(f"  - {failure}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2))
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
