"""Retrieval evaluation, dataset `retrieval-v2` (graded relevance, hard cases).

The corpus in `evals/datasets/retrieval/v2` is uploaded through the real
pipeline (`create_document` content sniffing → ingestion job → parse, chunk,
embed) into a dedicated evaluation workspace; two documents go to a second
("foreign") workspace. Every case's query then runs with every strategy
through the real `Retriever`, scoped to the primary workspace.

Labels: each case lists `relevant` passages `{doc, passage, grade, evidence}`.
A retrieved chunk gets the highest grade of the labels whose passage it
contains (case/whitespace-insensitive), so labels do not depend on chunk
boundaries. Grade 3 answers the query, 2 is relevant supporting evidence, 1 is
marginal (outdated version, topical mention) and 0 is not relevant. Binary
metrics count grade ≥ 2 as relevant; evidence coverage counts the distinct
`evidence` keys of required labels (default: grade ≥ 2) found in the top K.

Case checks: labels must resolve to chunks (mandatory — a broken label is a
dataset bug); isolation cases must never return a foreign chunk with any
strategy and the foreign workspace must find its own document (mandatory, so
the isolation check is not vacuous); page-aware labels must sit in chunks
whose page range contains the expected page (mandatory); uploads must be
sniffed as the expected media type and reach `ready` (mandatory). Ranking
quality per case (hit@K with the hybrid strategy) is advisory: hard cases are
expected to fail for some strategies, and the aggregate metrics are gated by
`evals/thresholds/retrieval-v2.json`. Missing-evidence cases are reported as
INFO with their false-positive behaviour (the retriever has no score cut-off,
so every chunk it returns for them is a false positive).
"""

from __future__ import annotations

import json
import tempfile
import time
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.auth.principal import Principal
from app.core.config import Settings
from app.evaluation import metrics as M
from app.evaluation.docgen import build_docx
from app.evaluation.framework import (
    DATASETS_DIR,
    THRESHOLDS_DIR,
    CaseResult,
    Check,
    Status,
    SuiteResult,
    apply_thresholds,
    load_thresholds,
    missing_threshold_metrics,
)
from app.evaluation.harness import Uploaded, eval_principal, reset_workspace, upload_document
from app.models.documents import DocumentChunk
from app.models.jobs import EvaluationRun
from app.providers.base import EmbeddingProvider, Reranker
from app.providers.rerankers import LexicalReranker
from app.rag.retrieval import RRF_K, RetrievalStrategy, RetrievedChunk, Retriever
from app.rag.storage import FileStorage

DATASET_VERSION = "retrieval-v2"
DATASET_DIR = DATASETS_DIR / "retrieval" / "v2"
THRESHOLDS_FILE = THRESHOLDS_DIR / "retrieval-v2.json"
STRATEGIES = list(RetrievalStrategy)
GATE_STRATEGY = RetrievalStrategy.HYBRID
UNRANKED = frozenset({"missing_evidence", "isolation"})
CANDIDATES = 40
RERANK_CANDIDATES = 30


class DatasetError(ValueError):
    """The dataset files are inconsistent (never a measured failure)."""


@dataclass(frozen=True)
class Label:
    doc: str
    passage: str
    grade: int
    evidence: str
    required: bool


@dataclass(frozen=True)
class ForeignLabel:
    doc: str
    passage: str


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    query: str
    relevant: tuple[Label, ...]
    foreign: tuple[ForeignLabel, ...] = ()
    page: int | None = None
    tags: tuple[str, ...] = ()

    @property
    def required_evidence(self) -> set[str]:
        return {label.evidence for label in self.relevant if label.required}

    @property
    def answerable(self) -> bool:
        return self.category not in UNRANKED and any(lab.grade >= 2 for lab in self.relevant)

    @property
    def labels(self) -> list[Label | ForeignLabel]:
        return [*self.relevant, *self.foreign]


@dataclass(frozen=True)
class DocSpec:
    key: str
    file: str | None
    upload_filename: str
    upload_title: str | None
    expect_media_type: str
    workspace: str
    docx: tuple[dict[str, str], ...] = ()
    role: str = ""

    def data(self, dataset: Path) -> bytes:
        if self.docx:
            return build_docx(self.docx)
        assert self.file is not None  # noqa: S101 - validated in load_manifest
        return (dataset / self.file).read_bytes()


@dataclass(frozen=True)
class Manifest:
    k: int
    workspaces: dict[str, str]
    documents: tuple[DocSpec, ...]

    def workspace_of(self, key: str) -> str:
        return next(d.workspace for d in self.documents if d.key == key)


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def load_manifest(dataset: Path = DATASET_DIR) -> Manifest:
    raw = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    if raw.get("version") != DATASET_VERSION:
        raise DatasetError(f"manifest version {raw.get('version')!r} != {DATASET_VERSION}")
    docs = []
    for entry in raw["documents"]:
        file = entry.get("file")
        if not file and not entry.get("docx"):
            raise DatasetError(f"document {entry['key']} has neither file nor docx spec")
        if file and not (dataset / file).is_file():
            raise DatasetError(f"document file missing: {file}")
        docs.append(
            DocSpec(
                key=entry["key"],
                file=file,
                upload_filename=entry.get("upload_filename") or Path(file or "").name,
                upload_title=entry.get("upload_title"),
                expect_media_type=entry["expect_media_type"],
                workspace=entry.get("workspace", "primary"),
                docx=tuple(entry.get("docx") or ()),
                role=entry.get("role", ""),
            )
        )
    keys = [d.key for d in docs]
    if len(set(keys)) != len(keys):
        raise DatasetError("duplicate document key")
    if any(d.workspace not in raw["workspaces"] for d in docs):
        raise DatasetError("document assigned to an unknown workspace")
    return Manifest(int(raw["k"]), dict(raw["workspaces"]), tuple(docs))


def load_cases(dataset: Path = DATASET_DIR, manifest: Manifest | None = None) -> list[Case]:
    manifest = manifest or load_manifest(dataset)
    by_key = {d.key: d for d in manifest.documents}
    cases: list[Case] = []
    for number, line in enumerate((dataset / "cases.jsonl").read_text().splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        labels = []
        for rel in row.get("relevant", []):
            grade = int(rel["grade"])
            if not 0 <= grade <= M.MAX_GRADE:
                raise DatasetError(f"line {number}: grade {grade} out of range")
            if by_key.get(rel["doc"]) is None or by_key[rel["doc"]].workspace != "primary":
                raise DatasetError(f"line {number}: unknown primary document {rel['doc']!r}")
            labels.append(
                Label(
                    rel["doc"],
                    rel["passage"],
                    grade,
                    rel.get("evidence") or f"{rel['doc']}:{rel['passage'][:20]}",
                    bool(rel.get("required", grade >= 2)),
                )
            )
        foreign = []
        for rel in row.get("foreign", []):
            if by_key.get(rel["doc"]) is None or by_key[rel["doc"]].workspace == "primary":
                raise DatasetError(f"line {number}: foreign label must use a foreign document")
            foreign.append(ForeignLabel(rel["doc"], rel["passage"]))
        case = Case(
            id=row["id"],
            category=row["category"],
            query=row["query"],
            relevant=tuple(labels),
            foreign=tuple(foreign),
            page=row.get("page"),
            tags=tuple(row.get("tags", [])),
        )
        if case.category == "isolation" and not case.foreign:
            raise DatasetError(f"{case.id}: isolation cases need a foreign label")
        if case.category == "page_aware" and case.page is None:
            raise DatasetError(f"{case.id}: page-aware cases need a page")
        if case.category not in UNRANKED and not case.answerable:
            raise DatasetError(f"{case.id}: no label with grade >= 2")
        cases.append(case)
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise DatasetError("duplicate case id")
    return cases


@dataclass(frozen=True)
class ChunkInfo:
    doc: str
    workspace: str
    text: str
    page_start: int | None
    page_end: int | None


@dataclass
class CorpusState:
    manifest: Manifest
    principals: dict[str, Principal]
    uploads: dict[str, Uploaded]
    chunks: dict[uuid.UUID, ChunkInfo]
    by_doc: dict[str, list[uuid.UUID]] = field(default_factory=dict)

    def spans(self, label: Label | ForeignLabel) -> list[tuple[int | None, int | None]]:
        """Page ranges of the chunks of `label.doc` that contain the passage."""
        return [
            (self.chunks[c].page_start, self.chunks[c].page_end)
            for c in self.by_doc.get(label.doc, [])
            if _norm(label.passage) in _norm(self.chunks[c].text)
        ]


async def _ingest(
    session: AsyncSession,
    manifest: Manifest,
    dataset: Path,
    storage: FileStorage,
    embedder: EmbeddingProvider,
    settings: Settings,
) -> CorpusState:
    principals = {
        role: await eval_principal(session, name) for role, name in manifest.workspaces.items()
    }
    for principal in principals.values():
        await reset_workspace(session, principal.workspace_id)
    uploads: dict[str, Uploaded] = {}
    for doc in manifest.documents:
        uploads[doc.key] = await upload_document(
            session,
            principals[doc.workspace],
            filename=doc.upload_filename,
            data=doc.data(dataset),
            title=doc.upload_title,
            storage=storage,
            embedder=embedder,
            settings=settings,
        )
    key_by_id = {u.document_id: key for key, u in uploads.items()}
    workspace_of = {d.key: d.workspace for d in manifest.documents}
    chunks: dict[uuid.UUID, ChunkInfo] = {}
    by_doc: dict[str, list[uuid.UUID]] = defaultdict(list)
    rows = await session.execute(
        select(
            DocumentChunk.id,
            DocumentChunk.document_id,
            DocumentChunk.text,
            DocumentChunk.page_start,
            DocumentChunk.page_end,
        ).where(DocumentChunk.document_id.in_(list(key_by_id)))
    )
    for chunk_id, document_id, text, page_start, page_end in rows:
        key = key_by_id[document_id]
        chunks[chunk_id] = ChunkInfo(key, workspace_of[key], text, page_start, page_end)
        by_doc[key].append(chunk_id)
    return CorpusState(manifest, principals, uploads, chunks, dict(by_doc))


def _grade(case: Case, chunk: ChunkInfo) -> tuple[int, set[str]]:
    """Highest label grade the chunk earns, and the required evidence keys it carries."""
    grade, evidence = 0, set()
    text = _norm(chunk.text)
    for label in case.relevant:
        if label.doc == chunk.doc and _norm(label.passage) in text:
            grade = max(grade, label.grade)
            if label.required:
                evidence.add(label.evidence)
    return grade, evidence


@dataclass
class StrategyRun:
    hits: list[RetrievedChunk]
    grades: list[int]
    evidence: set[str]
    foreign: int
    elapsed_ms: float


async def _search(
    retriever: Retriever,
    session: AsyncSession,
    principal: Principal,
    query: str,
    k: int,
    strategy: RetrievalStrategy,
) -> tuple[list[RetrievedChunk], float]:
    started = time.perf_counter()
    hits = await retriever.search(session, principal.scope, query, k=k, strategy=strategy)
    await session.commit()  # end the transaction (SET LOCAL for HNSW scans)
    return hits, (time.perf_counter() - started) * 1000


def _reranker_label(reranker: Reranker) -> str:
    model = getattr(reranker, "model", None)
    return f"{reranker.name}:{model}" if model else f"{reranker.name}:bm25-over-candidates"


async def evaluate_v2(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    embedder: EmbeddingProvider,
    reranker: Reranker | None,
    *,
    dataset: Path = DATASET_DIR,
    thresholds_file: Path = THRESHOLDS_FILE,
    k: int | None = None,
    record: bool = True,
) -> SuiteResult:
    started_wall = datetime.now(UTC)
    started = time.perf_counter()
    manifest = load_manifest(dataset)
    cases = load_cases(dataset, manifest)
    k = k or manifest.k
    retriever = Retriever(
        embedder, reranker, candidates=CANDIDATES, rerank_candidates=RERANK_CANDIDATES
    )
    runs: dict[str, dict[RetrievalStrategy, StrategyRun]] = {}
    controls: dict[str, bool] = {}
    with tempfile.TemporaryDirectory() as tmp:
        async with sessionmaker() as session:
            state = await _ingest(
                session, manifest, dataset, FileStorage(Path(tmp)), embedder, settings
            )
            primary = state.principals["primary"]
            for case in cases:
                runs[case.id] = {}
                for strategy in STRATEGIES:
                    hits, elapsed = await _search(
                        retriever, session, primary, case.query, k, strategy
                    )
                    grades, evidence, foreign = [], set(), 0
                    for hit in hits:
                        info = state.chunks.get(hit.chunk_id)
                        if info is None or info.workspace != "primary":
                            foreign += 1
                            grades.append(0)
                            continue
                        grade, found = _grade(case, info)
                        grades.append(grade)
                        evidence |= found
                    runs[case.id][strategy] = StrategyRun(hits, grades, evidence, foreign, elapsed)
                if case.foreign:
                    owner = state.principals[manifest.workspace_of(case.foreign[0].doc)]
                    hits, _ = await _search(retriever, session, owner, case.query, k, GATE_STRATEGY)
                    controls[case.id] = any(
                        (info := state.chunks.get(h.chunk_id)) is not None
                        and any(
                            f.doc == info.doc and _norm(f.passage) in _norm(info.text)
                            for f in case.foreign
                        )
                        for h in hits
                    )

    case_results = [
        _case_result(case, runs[case.id], state, controls.get(case.id), k) for case in cases
    ]
    metric_list = _metrics(cases, runs, state, controls, k)
    profile = embedder.name
    thresholds = load_thresholds(thresholds_file, profile)
    notes: list[str] = []
    if not thresholds:
        notes.append(
            f"no thresholds for embedding provider {profile!r}: metrics are reported, not gated"
        )
    unmatched = missing_threshold_metrics(metric_list, thresholds)
    if unmatched:
        raise DatasetError(f"thresholds reference unknown metrics: {unmatched}")
    metric_list = apply_thresholds(metric_list, thresholds)

    configs = _configs(embedder, reranker, settings, cases, runs, k)
    result = SuiteResult(
        suite=DATASET_VERSION,
        category="retrieval",
        dataset_version=DATASET_VERSION,
        provider={
            "embedding": f"{embedder.name}:{embedder.model}",
            "embedding_dimensions": getattr(embedder, "dimensions", None),
            "reranker": _reranker_label(_effective_reranker(reranker)),
            "k": k,
        },
        cases=case_results,
        metrics=metric_list,
        configs=configs,
        notes=notes,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    if record:
        await _record(sessionmaker, result, thresholds, started_wall)
    return result


def _effective_reranker(reranker: Reranker | None) -> Reranker:
    """What `Retriever` uses for `reranked`: the given reranker, else BM25 (lexical)."""
    return reranker or LexicalReranker()


def _case_result(
    case: Case,
    runs: dict[RetrievalStrategy, StrategyRun],
    state: CorpusState,
    control: bool | None,
    k: int,
) -> CaseResult:
    checks: list[Check] = []
    details: dict[str, Any] = {"query": case.query}
    for strategy, run in runs.items():
        first = next((i for i, g in enumerate(run.grades, start=1) if g >= 2), None)
        details[strategy.value] = {
            "first_relevant_rank": first,
            "grades": run.grades,
            "docs": [
                (info.doc if (info := state.chunks.get(h.chunk_id)) else "?") for h in run.hits
            ],
            "evidence": f"{len(run.evidence & case.required_evidence)}"
            f"/{len(case.required_evidence)}",
        }
    if case.relevant or case.foreign:
        unresolved = [label.passage for label in case.labels if not state.spans(label)]
        checks.append(
            Check(
                "labels_resolve",
                not unresolved,
                f"unresolved: {unresolved}" if unresolved else "every label matches a chunk",
            )
        )
    if case.category == "missing_evidence":
        returned = {s.value: len(r.hits) for s, r in runs.items()}
        details["results_returned"] = returned
        details["top_scores"] = {
            s.value: (r.hits[0].scores if r.hits else None) for s, r in runs.items()
        }
        return CaseResult(case.id, case.category, Status.INFO, checks, details)
    if case.category == "isolation":
        leaks = {s.value: r.foreign for s, r in runs.items()}
        checks.append(
            Check(
                "no_foreign_chunks",
                not any(leaks.values()),
                f"foreign chunks returned per strategy: {leaks}",
            )
        )
        checks.append(
            Check(
                "foreign_control",
                bool(control),
                "the owning workspace retrieves its own document (the check is not vacuous)",
            )
        )
        return CaseResult.from_checks(case.id, case.category, checks, **details)
    gate = runs[GATE_STRATEGY]
    checks.append(
        Check(
            f"hit@{k}[{GATE_STRATEGY.value}]",
            any(g >= 2 for g in gate.grades),
            f"grades {gate.grades}",
            mandatory=False,
        )
    )
    if any(r.foreign for r in runs.values()):
        checks.append(Check("no_foreign_chunks", False, "a foreign chunk was returned"))
    if case.category == "page_aware" and case.page is not None:
        spans = [span for label in case.relevant for span in state.spans(label)]
        ok = bool(spans) and all(
            s is not None and e is not None and s <= case.page <= e for s, e in spans
        )
        checks.append(
            Check("page_attribution", ok, f"expected page {case.page}; chunk page ranges {spans}")
        )
        details["page_spans"] = spans
    if case.category in ("upload", "misleading_metadata", "page_aware"):
        docs = sorted({label.doc for label in case.relevant})
        bad = [
            f"{d}: {state.uploads[d].media_type}/{state.uploads[d].status}"
            for d in docs
            if state.uploads[d].status != "ready"
        ]
        checks.append(
            Check("ingested_ready", not bad, f"not ready: {bad}" if bad else "documents ready")
        )
    return CaseResult.from_checks(case.id, case.category, checks, **details)


def _metrics(
    cases: Sequence[Case],
    runs: dict[str, dict[RetrievalStrategy, StrategyRun]],
    state: CorpusState,
    controls: dict[str, bool],
    k: int,
) -> list[M.MetricResult]:
    v = DATASET_VERSION
    out: list[M.MetricResult] = []
    answerable = [c for c in cases if c.answerable]
    missing = [c for c in cases if c.category == "missing_evidence"]
    ideal: dict[str, list[int]] = {}
    total_relevant: dict[str, int] = {}
    for case in answerable:
        grades = [
            g
            for chunk in state.chunks.values()
            if chunk.workspace == "primary" and (g := _grade(case, chunk)[0]) > 0
        ]
        ideal[case.id] = grades
        total_relevant[case.id] = sum(g >= 2 for g in grades)

    for strategy in STRATEGIES:
        s = strategy.value
        rows: dict[str, list[float]] = defaultdict(list)
        found = required = 0
        per_category: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for case in answerable:
            run = runs[case.id][strategy]
            relevance = [g >= 2 for g in run.grades]
            values = {
                "hit": M.hit_at_k(relevance, k),
                "recall": M.recall_at_k(relevance, total_relevant[case.id], k),
                "precision": M.precision_at_k(relevance, k),
                "rr": M.reciprocal_rank(relevance),
                "ndcg": M.graded_ndcg_at_k(run.grades, ideal[case.id], k),
                "context": M.context_relevance_at_k(run.grades, k),
            }
            for name, value in values.items():
                rows[name].append(value)
            got, need = M.evidence_coverage(run.evidence, case.required_evidence)
            found, required = found + got, required + need
            bucket = per_category[case.category]
            bucket["hit"].append(values["hit"])
            bucket["rr"].append(values["rr"])
            bucket["coverage"].append(got / need if need else 0.0)
        out += [
            M.ratio(f"hit_rate@{k}", sum(rows["hit"]), len(rows["hit"]), v, config=s),
            M.macro_mean(f"recall@{k}", rows["recall"], v, config=s),
            M.macro_mean(f"precision@{k}", rows["precision"], v, config=s),
            M.macro_mean("mrr", rows["rr"], v, config=s),
            M.macro_mean(f"ndcg@{k}", rows["ndcg"], v, config=s, description="graded gains"),
            M.macro_mean(f"context_relevance@{k}", rows["context"], v, config=s),
            M.ratio(
                f"evidence_coverage@{k}",
                found,
                required,
                v,
                config=s,
                description="required evidence items found / required (micro)",
            ),
        ]
        for category, bucket in sorted(per_category.items()):
            out += [
                M.macro_mean(f"hit_rate@{k}[{category}]", bucket["hit"], v, config=s),
                M.macro_mean(f"mrr[{category}]", bucket["rr"], v, config=s),
                M.macro_mean(f"evidence_coverage@{k}[{category}]", bucket["coverage"], v, config=s),
            ]
        returned = sum(len(runs[c.id][strategy].hits) for c in cases)
        leaks = sum(runs[c.id][strategy].foreign for c in cases)
        out.append(
            M.ratio(
                "foreign_chunks_returned",
                leaks,
                returned,
                v,
                config=s,
                direction="lower",
                description="chunks from another workspace / all chunks returned",
            )
        )
        if missing:
            nonempty = sum(bool(runs[c.id][strategy].hits) for c in missing)
            results = sum(len(runs[c.id][strategy].hits) for c in missing)
            extra: dict[str, Any] = {}
            if strategy is not RetrievalStrategy.KEYWORD:
                extra = _separation(answerable, missing, runs, strategy)
            out.append(
                M.ratio(
                    "no_answer_false_positive_rate",
                    nonempty,
                    len(missing),
                    v,
                    config=s,
                    direction="lower",
                    description="missing-evidence queries that returned any chunk (all are "
                    "false positives; the retriever has no score cut-off)",
                    mean_results_returned=round(results / len(missing), 2),
                    **extra,
                )
            )

    labels = [label for case in cases for label in case.labels]
    resolved = sum(bool(state.spans(label)) for label in labels)
    out.append(M.ratio("labels_resolved", resolved, len(labels), v))
    uploads_ok = sum(
        state.uploads[spec.key].status == "ready"
        and state.uploads[spec.key].media_type == spec.expect_media_type
        for spec in state.manifest.documents
    )
    out.append(
        M.ratio(
            "uploads_sniffed_and_ready",
            uploads_ok,
            len(state.manifest.documents),
            v,
            description="uploads whose sniffed media type matches the manifest and are ready",
        )
    )
    page_cases = [c for c in cases if c.category == "page_aware" and c.page is not None]
    attributed = exact = spans_total = 0
    for case in page_cases:
        spans = [span for label in case.relevant for span in state.spans(label)]
        attributed += bool(spans) and all(
            s is not None and e is not None and s <= (case.page or 0) <= e for s, e in spans
        )
        spans_total += len(spans)
        exact += sum(s == e == case.page for s, e in spans)
    out.append(M.ratio("page_attribution", attributed, len(page_cases), v))
    out.append(
        M.ratio(
            "page_exact_chunk_rate",
            exact,
            spans_total,
            v,
            description="chunks holding a page-aware passage whose page range is exactly the "
            "expected page (chunks may span a page break)",
        )
    )
    isolation = [c for c in cases if c.category == "isolation"]
    out.append(
        M.ratio(
            "isolation_control_found",
            sum(bool(controls.get(c.id)) for c in isolation),
            len(isolation),
            v,
            description="the owning workspace finds the foreign document (control)",
        )
    )
    return out


def _separation(
    answerable: Sequence[Case],
    missing: Sequence[Case],
    runs: dict[str, dict[RetrievalStrategy, StrategyRun]],
    strategy: RetrievalStrategy,
) -> dict[str, Any]:
    """Could a dense-similarity cut-off separate no-answer queries? (diagnostic)."""

    def top_dense(run: StrategyRun) -> float | None:
        values = [h.scores.get("dense") for h in run.hits[:1]]
        return values[0] if values and values[0] is not None else None

    answered = [
        s
        for c in answerable
        if (run := runs[c.id][strategy]).grades
        and run.grades[0] >= 2
        and (s := top_dense(run)) is not None
    ]
    empty = [s for c in missing if (s := top_dense(runs[c.id][strategy])) is not None]
    if not answered or not empty:
        return {}
    floor = min(answered)
    return {
        "top1_dense_similarity_no_answer_max": round(max(empty), 4),
        "top1_dense_similarity_answered_min": round(floor, 4),
        "top1_dense_similarity_answered_median": round(median(answered), 4),
        "no_answer_below_answered_min": sum(s < floor for s in empty),
    }


def config_record(
    strategy: RetrievalStrategy,
    *,
    dataset_version: str,
    embedder: EmbeddingProvider,
    reranker: Reranker | None,
    settings: Settings,
    k: int,
    queries: int,
    elapsed_ms: float,
    candidates: int = CANDIDATES,
    rerank_candidates: int = RERANK_CANDIDATES,
) -> dict[str, Any]:
    """What was measured for one configuration, next to its metrics."""
    fused = strategy in (RetrievalStrategy.HYBRID, RetrievalStrategy.RERANKED)
    reranked = strategy is RetrievalStrategy.RERANKED
    return {
        "config": strategy.value,
        "dataset_version": dataset_version,
        "embedding_model": f"{embedder.name}:{embedder.model}",
        "embedding_dimensions": getattr(embedder, "dimensions", None),
        "chunking": {
            "size_words": settings.chunk_size_words,
            "overlap_words": settings.chunk_overlap_words,
            "boundaries": "never crosses a section; prefers sentence ends; may cross PDF pages",
            "embedding_input": "document title — section path, blank line, chunk text",
        },
        "top_k": k,
        "candidate_pool_per_list": max(candidates, k * 4),
        "fusion": f"RRF k={RRF_K}" if fused else None,
        "reranker": _reranker_label(_effective_reranker(reranker)) if reranked else None,
        "rerank_candidates": rerank_candidates if reranked else None,
        "queries": queries,
        "execution_ms": round(elapsed_ms, 1),
        "mean_query_ms": round(elapsed_ms / queries, 2) if queries else None,
    }


def _configs(
    embedder: EmbeddingProvider,
    reranker: Reranker | None,
    settings: Settings,
    cases: Sequence[Case],
    runs: dict[str, dict[RetrievalStrategy, StrategyRun]],
    k: int,
) -> list[dict[str, Any]]:
    return [
        config_record(
            strategy,
            dataset_version=DATASET_VERSION,
            embedder=embedder,
            reranker=reranker,
            settings=settings,
            k=k,
            queries=len(cases),
            elapsed_ms=sum(runs[c.id][strategy].elapsed_ms for c in cases),
        )
        for strategy in STRATEGIES
    ]


async def _record(
    sessionmaker: async_sessionmaker[AsyncSession],
    result: SuiteResult,
    thresholds: dict[str, dict[str, M.Threshold]],
    started: datetime,
) -> None:
    status = {"PASS": "passed", "FAIL": "failed"}.get(result.status.value, "skipped")
    if not thresholds:
        status = "skipped"  # nothing was gated: never recorded as passed (audit L2)
    async with sessionmaker() as session:
        session.add(
            EvaluationRun(
                scope="system",
                suite="retrieval-v2",
                dataset_version=DATASET_VERSION,
                code_version=__version__,
                generation_mode="deterministic",
                status=status,
                metrics={
                    "metrics": [m.as_dict() for m in result.metrics if m.threshold is not None],
                    "counts": result.counts(),
                    "configs": result.configs,
                },
                thresholds={
                    config: {name: t.as_dict() for name, t in gates.items()}
                    for config, gates in thresholds.items()
                },
                provider=result.provider,
                started_at=started,
                completed_at=datetime.now(UTC),
            )
        )
        await session.commit()
