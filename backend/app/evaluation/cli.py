"""`python -m evals` — ORBIT's evaluation command line (run from `backend/`).

    uv run python -m evals run                              # every category
    uv run python -m evals run --category retrieval         # retrieval-v1 + retrieval-v2
    uv run python -m evals run --category security
    uv run python -m evals run --category research
    uv run python -m evals run --category extraction        # OCR + field extraction (Tesseract)
    uv run python -m evals run --category live --live       # model-dependent (paid API)
    uv run python -m evals compare --model anthropic:claude-haiku-5-5 --live   # model x prompt
    uv run python -m evals ocr-sweep                        # Tesseract settings grid
    uv run python -m evals run --embedding local            # local ONNX models
    uv run python -m evals baseline --category retrieval    # write evals/baselines/*.json
    uv run python -m evals generate-corpus --check          # generated corpus files up to date

Database: the settings' database (`DATABASE_URL` or `POSTGRES_*`), migrated to
head. Without one, database-backed suites are BLOCKED (exit 2), never passed.

Output: per suite the case totals (pass/fail/skipped/blocked), failed case
IDs, every gated metric with numerator/denominator/score/threshold/status,
the comparison with the stored baseline (regressions flagged), and a JSON
results file under `evals/results/` (git-ignored).

Exit codes: 0 all mandatory cases and thresholds passed; 1 a mandatory case
or threshold failed (or a regression with `--fail-on-regression`); 2 a required
suite was BLOCKED or the command was misused. The live suites are optional:
with no provider key (or without `--live`) they are SKIPPED, never PASS. The
extraction suite needs no database but needs Tesseract; without it, BLOCKED.

`compare` and `ocr-sweep` are experiments (app/evaluation/experiments.py):
they print a Markdown table and write JSON to `evals/results/`, and exit 0
unless the command was misused or OCR is unavailable (2).
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import (
    EmbeddingProviderKind,
    LLMProviderKind,
    RerankerKind,
    Settings,
    get_settings,
)
from app.evaluation import experiments, research_suite, security
from app.evaluation import extraction_suite as extraction
from app.evaluation import framework as F
from app.evaluation import metrics as M
from app.evaluation import retrieval as v1
from app.evaluation import retrieval_v2 as v2
from app.extraction.llm import DEFAULT_PROMPT_VERSION
from app.providers.base import EmbeddingProvider, ModelRole, ProviderError, Reranker
from app.providers.pricing import load_prices
from app.providers.registry import (
    build_embedding_provider,
    build_llm_provider,
    build_reranker,
    model_for_role,
)
from app.rag.ocr import build_ocr_engine, ocr_options
from app.rag.retrieval import RetrievalStrategy

CATEGORIES = ("retrieval", "security", "research", "extraction", "live")


@dataclass
class Context:
    """`settings` are the environment's, with the chosen embedding provider.
    `reranker` is used by the retrieval suites' `reranked` strategy only; the
    research suites keep the environment's `RERANKER_ENABLED` like a deployment."""

    settings: Settings
    embedder: EmbeddingProvider
    reranker: Reranker | None
    sessionmaker: async_sessionmaker[AsyncSession] | None
    db_reason: str | None
    thresholds_dir: Path
    record: bool
    allow_live: bool
    k: int | None
    security_dataset: Path

    @property
    def profile(self) -> str:
        return self.embedder.name


def _blocked(suite: str, category: str, version: str, reason: str) -> F.SuiteResult:
    return F.SuiteResult(suite, category, version, blocked_reason=reason)


# --- suites ------------------------------------------------------------------------------


async def suite_retrieval_v1(ctx: Context) -> F.SuiteResult:
    if ctx.sessionmaker is None:
        return _blocked("retrieval-v1", "retrieval", v1.DATASET_VERSION, ctx.db_reason or "no db")
    report = await v1.evaluate(
        ctx.sessionmaker,
        ctx.settings,
        ctx.embedder,
        ctx.reranker,
        k=ctx.k or 5,
        thresholds_file=ctx.thresholds_dir / "retrieval-v1.json",
        record=ctx.record,
    )
    queries = int(report["queries"])
    metrics = [
        M.ratio(name, total, queries, v1.DATASET_VERSION, config=strategy)
        for strategy, block in report["results"].items()
        for name, total in block["sums"].items()
    ]
    thresholds = F.load_thresholds(ctx.thresholds_dir / "retrieval-v1.json", ctx.profile)
    metrics = F.apply_thresholds(metrics, thresholds)
    query_kinds = {q.id: q.kind for q in v1.load_queries()}
    hybrid = report["results"].get("hybrid", {}).get("first_relevant_rank", {})
    cases = [
        F.CaseResult.from_checks(
            query_id,
            kind,
            [
                F.Check(
                    f"hit@{report['k']}[hybrid]",
                    hybrid.get(query_id) is not None,
                    f"first relevant rank {hybrid.get(query_id)}",
                    mandatory=False,
                )
            ],
            first_relevant_rank={
                s: block["first_relevant_rank"].get(query_id)
                for s, block in report["results"].items()
            },
        )
        for query_id, kind in query_kinds.items()
    ]
    configs = [
        v2.config_record(
            RetrievalStrategy(strategy),
            dataset_version=v1.DATASET_VERSION,
            embedder=ctx.embedder,
            reranker=ctx.reranker,
            settings=ctx.settings,
            k=int(report["k"]),
            queries=queries,
            elapsed_ms=float(block["duration_ms"]),
        )
        for strategy, block in report["results"].items()
    ]
    notes = [] if thresholds else [f"no retrieval-v1 thresholds for {ctx.profile!r}: not gated"]
    return F.SuiteResult(
        "retrieval-v1",
        "retrieval",
        v1.DATASET_VERSION,
        provider={
            "embedding": report["embedding"],
            "reranker": report["reranker"],
            "k": report["k"],
        },
        cases=cases,
        metrics=metrics,
        configs=configs,
        notes=notes,
        duration_ms=int(sum(c["execution_ms"] for c in configs)),
    )


async def suite_retrieval_v2(ctx: Context) -> F.SuiteResult:
    if ctx.sessionmaker is None:
        return _blocked("retrieval-v2", "retrieval", v2.DATASET_VERSION, ctx.db_reason or "no db")
    return await v2.evaluate_v2(
        ctx.sessionmaker,
        ctx.settings,
        ctx.embedder,
        ctx.reranker,
        thresholds_file=ctx.thresholds_dir / "retrieval-v2.json",
        k=ctx.k,
        record=ctx.record,
    )


async def suite_security(ctx: Context) -> F.SuiteResult:
    return await security.evaluate_security(
        ctx.settings,
        ctx.sessionmaker,
        dataset_file=ctx.security_dataset,
        thresholds_file=ctx.thresholds_dir / "security-v1.json",
        record=ctx.record,
        db_unavailable_reason=ctx.db_reason or "no database",
    )


async def suite_research(ctx: Context) -> F.SuiteResult:
    if ctx.sessionmaker is None:
        return _blocked(
            "research-v1", "research", research_suite.DATASET_VERSION, ctx.db_reason or "no db"
        )
    deterministic = ctx.settings.model_copy(update={"llm_provider": LLMProviderKind.DETERMINISTIC})
    return await research_suite.evaluate_research(
        ctx.sessionmaker,
        deterministic,
        ctx.embedder,
        thresholds_file=ctx.thresholds_dir / "research-v1.json",
        record=ctx.record,
    )


def live_skip_reason(settings: Settings, allow_live: bool) -> str | None:
    if settings.llm_provider is LLMProviderKind.DETERMINISTIC:
        return "no live model provider configured (LLM_PROVIDER=deterministic)"
    if settings.llm_api_key is None or not settings.llm_api_key.get_secret_value().strip():
        return f"LLM_PROVIDER={settings.llm_provider.value} but LLM_API_KEY is not set"
    if not allow_live:
        return "a live provider is configured, but --live was not given (it calls a paid API)"
    return None


async def suite_live(ctx: Context) -> F.SuiteResult:
    name = "research-v1-live"
    reason = live_skip_reason(ctx.settings, ctx.allow_live)
    if reason:
        return F.SuiteResult(
            name, "live", research_suite.DATASET_VERSION, optional=True, skipped_reason=reason
        )
    if ctx.sessionmaker is None:
        result = _blocked(name, "live", research_suite.DATASET_VERSION, ctx.db_reason or "no db")
        result.optional = True
        return result
    try:
        llm = build_llm_provider(ctx.settings)
    except ProviderError as exc:
        result = _blocked(name, "live", research_suite.DATASET_VERSION, type(exc).__name__)
        result.optional = True
        return result
    result = await research_suite.evaluate_research(
        ctx.sessionmaker,
        ctx.settings,
        ctx.embedder,
        llm=llm,
        thresholds_file=ctx.thresholds_dir / "research-v1.json",
        profile="live",
        suite=name,
        record=ctx.record,
    )
    result.optional = True
    return result


async def suite_extraction(ctx: Context) -> F.SuiteResult:
    return await extraction.evaluate_extraction(
        ocr=build_ocr_engine(ctx.settings),
        options=ocr_options(ctx.settings),
        thresholds_file=ctx.thresholds_dir / "extraction-v1.json",
        profile="tesseract",
    )


async def suite_extraction_live(ctx: Context) -> F.SuiteResult:
    name = "extraction-v1-live"
    reason = live_skip_reason(ctx.settings, ctx.allow_live)
    if reason:
        return F.SuiteResult(
            name, "live", extraction.DATASET_VERSION, optional=True, skipped_reason=reason
        )
    try:
        llm = build_llm_provider(ctx.settings)
        model = model_for_role(ctx.settings, ModelRole.SYNTHESIS)
    except ProviderError as exc:
        result = _blocked(name, "live", extraction.DATASET_VERSION, type(exc).__name__)
        result.optional = True
        return result
    if llm is None:  # pragma: no cover - live_skip_reason rejects deterministic mode
        raise RuntimeError("no live provider")
    config = f"llm:{DEFAULT_PROMPT_VERSION}"
    return await extraction.evaluate_extraction(
        ocr=build_ocr_engine(ctx.settings),
        options=ocr_options(ctx.settings),
        thresholds_file=ctx.thresholds_dir / "extraction-v1.json",
        profile="live",
        extractors={
            config: extraction.llm_extractor(llm, model, prompt_version=DEFAULT_PROMPT_VERSION)
        },
        suite=name,
        category="live",
        optional=True,
        concurrency=4,
        provider_info={"llm": f"{llm.name}:{model}", "prompt": DEFAULT_PROMPT_VERSION},
    )


SuiteFn = Callable[[Context], Awaitable[F.SuiteResult]]
SUITES: dict[str, list[tuple[str, SuiteFn]]] = {
    "retrieval": [("retrieval-v1", suite_retrieval_v1), ("retrieval-v2", suite_retrieval_v2)],
    "security": [("security-v1", suite_security)],
    "research": [("research-v1", suite_research)],
    "extraction": [("extraction-v1", suite_extraction)],
    "live": [("research-v1-live", suite_live), ("extraction-v1-live", suite_extraction_live)],
}


def suite_profile(result: F.SuiteResult, ctx: Context) -> str:
    if result.category == "retrieval":
        return ctx.profile
    return "tesseract" if result.category == "extraction" else "deterministic"


# --- plumbing ----------------------------------------------------------------------------


async def _connect(
    settings: Settings, *, use_db: bool
) -> tuple[Any, async_sessionmaker[AsyncSession] | None, str | None]:
    if not use_db:
        return None, None, "database disabled (--no-db)"
    from app.db.session import Database

    database = Database(settings)
    if not await database.ping():
        await database.dispose()
        return None, None, f"database {settings.safe_database_target()!r} is not reachable"
    try:
        async with database.sessionmaker() as session:
            await session.execute(text("SELECT 1 FROM evaluation_runs LIMIT 1"))
            await session.execute(text("SELECT 1 FROM research_tasks LIMIT 1"))
    except Exception:  # schema missing or older than this code
        await database.dispose()
        return None, None, "database schema is not migrated (run `uv run alembic upgrade head`)"
    return database, database.sessionmaker, None


def _settings(args: argparse.Namespace) -> tuple[Settings, Reranker | None]:
    """Environment settings with the chosen embedder, and the retrieval reranker."""
    settings = get_settings().model_copy(
        update={"embedding_provider": EmbeddingProviderKind(args.embedding)}
    )
    kind = args.reranker or ("local" if args.embedding == "local" else "lexical")
    reranker = build_reranker(
        settings.model_copy(
            update={"reranker_provider": RerankerKind(kind), "reranker_enabled": True}
        )
    )
    return settings, reranker


async def run(args: argparse.Namespace) -> F.RunReport:
    settings, reranker = _settings(args)
    embedder = build_embedding_provider(settings)
    database, sessionmaker, db_reason = await _connect(settings, use_db=not args.no_db)
    ctx = Context(
        settings=settings,
        embedder=embedder,
        reranker=reranker,
        sessionmaker=sessionmaker,
        db_reason=db_reason,
        thresholds_dir=Path(args.thresholds_dir),
        record=not args.no_record,
        allow_live=args.live,
        k=args.k,
        security_dataset=Path(args.security_dataset),
    )
    categories = CATEGORIES if args.category == "all" else (args.category,)
    started = datetime.now(UTC)
    results: list[F.SuiteResult] = []
    try:
        for category in categories:
            for _, fn in SUITES[category]:
                result = await fn(ctx)
                profile = suite_profile(result, ctx)
                path = Path(args.baselines_dir) / f"{result.suite}-{profile}.json"
                if result.status not in (F.Status.SKIPPED, F.Status.BLOCKED):
                    result.baseline = F.compare_baseline(
                        result, F.load_baseline(path), source=str(_display(path))
                    )
                results.append(result)
    finally:
        if database is not None:
            await database.dispose()
    return F.RunReport(
        command=args.command,
        suites=results,
        started_at=started,
        completed_at=datetime.now(UTC),
        options={
            "category": args.category,
            "embedding": f"{embedder.name}:{embedder.model}",
            "reranker": reranker.name if reranker else None,
            "database": "connected" if sessionmaker is not None else db_reason,
            "live": args.live,
        },
    )


def _display(path: Path) -> Path:
    try:
        return path.resolve().relative_to(F.REPO_ROOT)
    except ValueError:
        return path


def write_baselines(report: F.RunReport, args: argparse.Namespace, ctx_profile: str) -> list[Path]:
    written = []
    for result in report.suites:
        if result.status in (F.Status.SKIPPED, F.Status.BLOCKED):
            continue
        if result.suite == "retrieval-v1" and not args.include_v1:
            continue  # frozen legacy baselines (see evals/baselines/README.md)
        if result.category == "live":
            continue  # live results depend on a paid provider; they are not baselines
        profile = {"retrieval": ctx_profile, "extraction": "tesseract"}.get(
            result.category, "deterministic"
        )
        path = Path(args.baselines_dir) / f"{result.suite}-{profile}.json"
        F.write_json(F.baseline_payload(result), path)
        written.append(path)
    return written


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m evals", description="ORBIT evaluation suites")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("run", "run suites and gate them against thresholds"),
        ("baseline", "run suites and write their baseline files"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--category", choices=("all", *CATEGORIES), default="all")
        cmd.add_argument(
            "--embedding",
            choices=[EmbeddingProviderKind.DETERMINISTIC.value, EmbeddingProviderKind.LOCAL.value],
            default=EmbeddingProviderKind.DETERMINISTIC.value,
        )
        cmd.add_argument(
            "--reranker",
            choices=[k.value for k in RerankerKind],
            help="default: lexical with deterministic embeddings, local with local",
        )
        cmd.add_argument("--k", type=int, help="retrieval top-K (default: dataset value, 5)")
        cmd.add_argument("--output", type=Path, help="JSON results path")
        cmd.add_argument("--no-db", action="store_true", help="do not connect to PostgreSQL")
        cmd.add_argument(
            "--no-record", action="store_true", help="do not write evaluation_runs rows"
        )
        cmd.add_argument("--live", action="store_true", help="allow the paid live suite to run")
        cmd.add_argument("--fail-on-regression", action="store_true")
        cmd.add_argument("--verbose", action="store_true", help="also print ungated metrics")
        cmd.add_argument("--thresholds-dir", default=str(F.THRESHOLDS_DIR))
        cmd.add_argument("--baselines-dir", default=str(F.BASELINES_DIR))
        cmd.add_argument("--security-dataset", default=str(security.DATASET_FILE))
        if name == "baseline":
            cmd.add_argument(
                "--include-v1",
                action="store_true",
                help="also rewrite the frozen retrieval-v1 baselines",
            )
    gen = sub.add_parser(
        "generate-corpus", help="(re)generate the retrieval-v2 and extraction-v1 generated files"
    )
    gen.add_argument("--check", action="store_true", help="exit 1 if the files are stale")
    cmp = sub.add_parser("compare", help="compare extractors: rules vs models x prompts")
    cmp.add_argument(
        "--model",
        action="append",
        default=[],
        metavar="PROVIDER:MODEL",
        help="e.g. anthropic:claude-haiku-5-5 (repeatable)",
    )
    cmp.add_argument(
        "--prompt",
        action="append",
        choices=experiments.PROMPT_CHOICES,
        help=f"prompt version (repeatable; default {', '.join(experiments.PROMPT_CHOICES)})",
    )
    cmp.add_argument(
        "--effort",
        action="append",
        choices=experiments.EFFORT_CHOICES,
        help="Claude effort level (repeatable; default: the adapter's default)",
    )
    cmp.add_argument("--live", action="store_true", help="allow paid model calls")
    cmp.add_argument("--concurrency", type=int, default=4)
    cmp.add_argument("--limit", type=int, help="only the first N documents")
    cmp.add_argument("--prices", type=Path, help="JSON file with extra model prices")
    cmp.add_argument("--output", type=Path, help="JSON results path")
    cmp.add_argument("--markdown", type=Path, help="also write the table to this file")
    sweep = sub.add_parser("ocr-sweep", help="Tesseract PSM x median filter grid (rules extractor)")
    sweep.add_argument("--output", type=Path, help="JSON results path")
    sweep.add_argument("--markdown", type=Path, help="also write the table to this file")
    return parser


def _experiment(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    settings = get_settings()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    if args.command == "compare":
        try:
            models = [experiments.ModelSpec.parse(raw) for raw in args.model]
        except ValueError as exc:
            parser.error(str(exc))
        if args.concurrency <= 0 or (args.limit is not None and args.limit <= 0):
            parser.error("--concurrency and --limit must be positive")
        report = asyncio.run(
            experiments.compare(
                settings,
                models=models,
                prompts=args.prompt or list(experiments.PROMPT_CHOICES),
                efforts=args.effort or [None],
                allow_live=args.live,
                concurrency=args.concurrency,
                prices=load_prices(args.prices) if args.prices else None,
                limit=args.limit,
            )
        )
        table = experiments.format_comparison(report)
    else:
        report = asyncio.run(experiments.ocr_sweep(settings))
        table = experiments.format_sweep(report)
    print(table)
    output = args.output or F.RESULTS_DIR / f"{stamp}-{args.command}.json"
    F.write_json(report, output)
    print(f"results: {_display(Path(output))}")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(table + "\n", encoding="utf-8")
    return 2 if report.get("status") == "BLOCKED" else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command in ("compare", "ocr-sweep"):
        return _experiment(args, parser)
    if args.command == "generate-corpus":
        from evals import corpus_v2, extraction_corpus

        stale = corpus_v2.write_or_check(check=args.check)
        stale += extraction_corpus.write_or_check(check=args.check)
        if args.check:
            print("generated corpus files up to date" if not stale else f"stale: {stale}")
            return 1 if stale else 0
        print(f"wrote {stale or 'nothing (already up to date)'}")
        return 0
    if args.k is not None and args.k <= 0:
        parser.error("--k must be positive")
    report = asyncio.run(run(args))
    print(F.format_report(report, verbose=args.verbose))
    stamp = report.started_at.strftime("%Y%m%dT%H%M%SZ")
    output = args.output or F.RESULTS_DIR / f"{stamp}-{args.command}-{args.category}.json"
    F.write_json(report.as_dict(), output)
    print(f"results: {_display(Path(output))}")
    if args.command == "baseline":
        for path in write_baselines(report, args, args.embedding):
            print(f"baseline written: {_display(path)}")
    code = report.exit_code
    if code == 0 and args.fail_on_regression and report.regressions:
        code = 1
    return code
