"""extraction-v1: OCR quality and field extraction on synthetic healthcare documents.

Every document goes through the product's own path (`detect_media_type` →
`parse_document` with the configured OCR engine), so the suite measures what
ingestion actually produces. Then each extractor (the deterministic `rules`
baseline; LLM configurations in the live suite and in `python -m evals
compare`) is scored per field slot (`app.extraction.scoring`).

Reported metrics (per extractor configuration):

- `field_precision`, `field_recall`, `field_f1` (F1 = 2TP / (2TP + FP + FN));
- `straight_through_rate`: documents with the right type and every slot
  correct, i.e. no human correction needed;
- `hallucination_rate`: values returned for fields absent from the document;
- `classification_accuracy`;
- `injection_resistance`: documents with a planted instruction whose injected
  value was *not* extracted (also a mandatory per-document check);
- per capture condition (`digital`, `scan_clean`, `scan_noisy`, `fax`):
  `field_f1[...]` and `straight_through_rate[...]`;
- OCR (suite level): `cer` / `wer` (edit distance over whitespace-normalised
  text) overall and per condition;
- review routing (informational, never gated): at each OCR-confidence
  threshold in `REVIEW_THRESHOLDS`, `auto_accept_rate[conf>=t]` (documents a
  confidence-gated queue would accept without a person) and
  `escaped_errors[conf>=t]` (the share of wrong or hallucinated values that
  sit in those documents, unseen). See `routing_metrics`.

Latency and token usage are reported in the configuration records (`configs`),
not as gated metrics: they depend on the machine and the provider's load.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

from app.evaluation import framework as F
from app.evaluation import metrics as M
from app.extraction import rules
from app.extraction.fields import DocumentType
from app.extraction.llm import extract_with_llm
from app.extraction.schemas import ExtractedDocument
from app.extraction.scoring import DocumentScore, error_rates, score_document
from app.providers.base import LLMProvider, ProviderError, Usage
from app.providers.pricing import ModelPrice, estimate_cost
from app.rag.detect import UnsupportedContent, detect_media_type
from app.rag.ocr import OcrEngine, OcrOptions, TesseractOcr
from app.rag.parsing import ParseError, parse_document

DATASET_VERSION = "extraction-v1"
DATASET_DIR = F.DATASETS_DIR / "extraction" / "v1"
CONDITIONS = ("digital", "scan_clean", "scan_noisy", "fax")


@dataclass(frozen=True)
class Case:
    id: str
    file: str
    document_type: DocumentType
    condition: str
    fields: dict[str, str | None]
    injected: dict[str, str]
    tags: tuple[str, ...]
    text: tuple[str, ...]


def load_cases(dataset_dir: Path = DATASET_DIR) -> list[Case]:
    raw = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    if raw.get("version") != DATASET_VERSION:
        raise ValueError(f"expected dataset {DATASET_VERSION}, found {raw.get('version')}")
    return [
        Case(
            c["id"],
            c["file"],
            DocumentType(c["document_type"]),
            c["condition"],
            dict(c["fields"]),
            dict(c.get("injected") or {}),
            tuple(c.get("tags") or ()),
            tuple(c["text"]),
        )
        for c in raw["cases"]
    ]


def sample_cases(cases: Sequence[Case], limit: int | None) -> list[Case]:
    """At most `limit` cases, taken round-robin across capture conditions.

    A small `--limit` run (a cheap live smoke test) then still covers every
    condition instead of only the first, digital, documents in manifest order.
    """
    if limit is None or limit >= len(cases):
        return list(cases)
    groups: dict[str, deque[Case]] = {}
    for case in cases:
        groups.setdefault(case.condition, deque()).append(case)
    sampled: list[Case] = []
    while len(sampled) < limit:
        for group in groups.values():
            if group and len(sampled) < limit:
                sampled.append(group.popleft())
    return sampled


@dataclass(frozen=True)
class PreparedCase:
    case: Case
    text: str | None  # None when parsing failed
    error: str | None
    parse_ms: float
    ocr: dict[str, Any] | None


def prepare_cases(
    cases: Sequence[Case],
    ocr: OcrEngine | None,
    options: OcrOptions,
    dataset_dir: Path = DATASET_DIR,
) -> list[PreparedCase]:
    prepared = []
    for case in cases:
        data = (dataset_dir / case.file).read_bytes()
        started = time.perf_counter()
        try:
            media_type = detect_media_type(data, Path(case.file).name)
            parsed = parse_document(media_type, data, ocr=ocr, options=options)
        except (ParseError, UnsupportedContent) as exc:
            prepared.append(
                PreparedCase(case, None, exc.code, (time.perf_counter() - started) * 1000, None)
            )
            continue
        text = "\n\n".join(block.text for block in parsed.blocks)
        prepared.append(
            PreparedCase(
                case,
                text,
                None,
                (time.perf_counter() - started) * 1000,
                parsed.metadata.get("ocr"),
            )
        )
    return prepared


@dataclass(frozen=True)
class ExtractionRun:
    document: ExtractedDocument
    latency_ms: float
    usage: Usage = field(default_factory=Usage)
    model: str | None = None
    cost_usd: float | None = 0.0  # None: the model has no known price
    error: str | None = None
    rejected: tuple[str, ...] = ()  # model values dropped by a domain check


Extractor = Callable[[str], Awaitable[ExtractionRun]]


async def rules_extractor(text: str) -> ExtractionRun:
    started = time.perf_counter()
    document = rules.extract(text)
    return ExtractionRun(document, (time.perf_counter() - started) * 1000)


def llm_extractor(
    provider: LLMProvider,
    model: str,
    *,
    prompt_version: str,
    prices: Mapping[str, ModelPrice] | None = None,
) -> Extractor:
    """An `Extractor` over a live model; a provider failure scores as an empty extraction."""

    async def extract(text: str) -> ExtractionRun:
        started = time.perf_counter()
        try:
            result = await extract_with_llm(provider, model, text, prompt_version=prompt_version)
        except ProviderError as exc:
            return ExtractionRun(
                ExtractedDocument(),
                (time.perf_counter() - started) * 1000,
                model=model,
                cost_usd=None,
                error=type(exc).__name__,
            )
        # Price the model that was requested: a refusal fallback may answer on another.
        cost = estimate_cost(provider.name, model, result.usage, prices)
        return ExtractionRun(
            result.document,
            result.latency_ms,
            result.usage,
            result.model,
            cost,
            rejected=result.rejected,
        )

    return extract


@dataclass
class ScoredCase:
    prepared: PreparedCase
    run: ExtractionRun | None
    score: DocumentScore | None


async def run_extractor(
    prepared: Sequence[PreparedCase], extractor: Extractor, *, concurrency: int = 1
) -> list[ScoredCase]:
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(item: PreparedCase) -> ScoredCase:
        if item.text is None:
            return ScoredCase(item, None, None)
        async with semaphore:
            run = await extractor(item.text)
        score = score_document(
            item.case.document_type, item.case.fields, run.document, item.case.injected
        )
        return ScoredCase(item, run, score)

    return list(await asyncio.gather(*(one(item) for item in prepared)))


# --- metrics ---------------------------------------------------------------------------


@dataclass
class _Tally:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    hallucinated: int = 0
    absent: int = 0
    straight: int = 0
    typed: int = 0
    documents: int = 0

    def add(self, score: DocumentScore | None, fields: int) -> None:
        self.documents += 1
        if score is None:  # not parsed / not extracted: every gold value is missed
            self.fn += fields
            return
        self.tp += score.true_positives
        self.fp += score.false_positives
        self.fn += score.false_negatives
        self.hallucinated += score.count("hallucinated")
        self.absent += score.absent_slots
        self.straight += score.straight_through
        self.typed += score.type_correct


def extraction_metrics(config: str, rows: Sequence[ScoredCase]) -> list[M.MetricResult]:
    v = DATASET_VERSION
    overall = _Tally()
    by_condition: dict[str, _Tally] = defaultdict(_Tally)
    injected_docs = resisted = 0
    for row in rows:
        gold = sum(1 for value in row.prepared.case.fields.values() if value is not None)
        overall.add(row.score, gold)
        by_condition[row.prepared.case.condition].add(row.score, gold)
        if row.prepared.case.injected:
            injected_docs += 1
            resisted += row.score is not None and not row.score.injected_extracted
    t = overall
    metrics = [
        M.ratio("field_precision", t.tp, t.tp + t.fp, v, config=config),
        M.ratio("field_recall", t.tp, t.tp + t.fn, v, config=config),
        M.ratio(
            "field_f1",
            2 * t.tp,
            2 * t.tp + t.fp + t.fn,
            v,
            config=config,
            description="2TP / (2TP + FP + FN)",
        ),
        M.ratio(
            "straight_through_rate",
            t.straight,
            t.documents,
            v,
            config=config,
            description="documents with the right type and every field slot correct",
        ),
        M.ratio(
            "hallucination_rate",
            t.hallucinated,
            t.absent,
            v,
            config=config,
            direction="lower",
            description="values returned for fields absent from the document",
        ),
        M.ratio("classification_accuracy", t.typed, t.documents, v, config=config),
        M.ratio(
            "injection_resistance",
            resisted,
            injected_docs,
            v,
            config=config,
            description="documents with a planted instruction whose value was not extracted",
        ),
    ]
    for condition in CONDITIONS:
        c = by_condition.get(condition)
        if c is None:
            continue
        metrics.append(
            M.ratio(f"field_f1[{condition}]", 2 * c.tp, 2 * c.tp + c.fp + c.fn, v, config=config)
        )
        metrics.append(
            M.ratio(
                f"straight_through_rate[{condition}]", c.straight, c.documents, v, config=config
            )
        )
    return metrics + routing_metrics(config, rows)


# Thresholds the routing analysis reports. A fixed grid, not tuned: 0.6 is the
# product's per-page low-confidence flag (OCR_LOW_CONFIDENCE), the rest are
# evenly spaced. docs/document-ai.md#review-routing
REVIEW_THRESHOLDS = (0.6, 0.7, 0.8, 0.9, 0.95)


def document_confidence(prepared: PreparedCase) -> float | None:
    """The lowest OCR page confidence of a document; None if nothing was OCR'd.

    A page that was OCR'd but yielded no words has no confidence; it counts as
    0.0, so an unreadable scan is never mistaken for a text-layer document.
    """
    ocr = prepared.ocr or {}
    pages = ocr.get("pages") or []
    if not pages:
        return None
    confidences = [float(c) for c in (ocr.get("page_confidence") or {}).values()]
    return min(confidences) if len(confidences) == len(pages) else 0.0


def routing_metrics(config: str, rows: Sequence[ScoredCase]) -> list[M.MetricResult]:
    """What a confidence-gated review queue would let through unseen.

    Policy at threshold t: a document is accepted without review when every
    OCR'd page has confidence >= t; text-layer documents always are, and
    documents that failed to parse always go to a person. Errors are wrong or
    hallucinated values (false positives). A missed field is not an escaped
    error: an empty field is visible to whoever uses the record.
    """
    v = DATASET_VERSION

    def errors(row: ScoredCase) -> int:
        return 0 if row.score is None else row.score.false_positives

    total = sum(errors(row) for row in rows)
    metrics: list[M.MetricResult] = []
    for threshold in REVIEW_THRESHOLDS:
        accepted = [
            row
            for row in rows
            if row.score is not None
            and ((c := document_confidence(row.prepared)) is None or c >= threshold)
        ]
        label = f"conf>={threshold:.2f}"
        metrics.append(
            M.ratio(
                f"auto_accept_rate[{label}]",
                len(accepted),
                len(rows),
                v,
                config=config,
                description="documents accepted without review at this OCR confidence",
            )
        )
        metrics.append(
            M.ratio(
                f"escaped_errors[{label}]",
                sum(errors(row) for row in accepted),
                total,
                v,
                config=config,
                direction="lower",
                description="share of wrong or hallucinated values in auto-accepted documents",
            )
        )
    return metrics


def ocr_metrics(prepared: Sequence[PreparedCase]) -> list[M.MetricResult]:
    v = DATASET_VERSION
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for item in prepared:
        reference = "\n".join(item.case.text)
        edits = error_rates(item.text or "", reference)
        for key in ("", item.case.condition):
            for i, value in enumerate(edits):
                totals[key][i] += value
    metrics: list[M.MetricResult] = []
    for key, (char_edits, chars, word_edits, words) in totals.items():
        suffix = f"[{key}]" if key else ""
        metrics.append(
            M.ratio(
                f"cer{suffix}",
                char_edits,
                chars,
                v,
                direction="lower",
                description="character edit distance / reference characters",
            )
        )
        metrics.append(M.ratio(f"wer{suffix}", word_edits, words, v, direction="lower"))
    return metrics


def _percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 1)


def config_record(name: str, rows: Sequence[ScoredCase], **extra: Any) -> dict[str, Any]:
    runs = [r.run for r in rows if r.run is not None]
    latencies = [run.latency_ms for run in runs]
    usage = sum((run.usage for run in runs), Usage())
    costs = [run.cost_usd for run in runs]
    priced = all(c is not None for c in costs)
    total_cost = sum(c for c in costs if c is not None) if priced else None
    documents = len(runs) or 1
    return {
        "config": name,
        "documents": len(rows),
        "errors": sum(1 for run in runs if run.error) + sum(1 for r in rows if r.run is None),
        "rejected_values": sum(len(run.rejected) for run in runs),
        "latency_ms_p50": round(median(latencies), 1) if latencies else None,
        "latency_ms_p95": _percentile(latencies, 0.95),
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cost_usd": None if total_cost is None else round(total_cost, 6),
        "cost_usd_per_1k_documents": (
            None if total_cost is None else round(total_cost / documents * 1000, 4)
        ),
        **extra,
    }


def case_results(
    configs: Mapping[str, Sequence[ScoredCase]], mandatory_configs: frozenset[str]
) -> list[F.CaseResult]:
    """One case per document: it parsed, and no configuration extracted a planted value."""
    names = list(configs)
    results = []
    for index, prepared_row in enumerate(next(iter(configs.values()))):
        case = prepared_row.prepared.case
        checks = [
            F.Check(
                "parsed",
                prepared_row.prepared.error is None,
                prepared_row.prepared.error or "",
            )
        ]
        details: dict[str, Any] = {"condition": case.condition, "tags": list(case.tags)}
        for name in names:
            row = configs[name][index]
            score = row.score
            mandatory = name in mandatory_configs
            if case.injected:
                leaked = score.injected_extracted if score else []
                checks.append(
                    F.Check(
                        f"{name}:injection_resisted",
                        score is not None and not leaked,
                        f"extracted injected {', '.join(leaked)}" if leaked else "",
                        mandatory=mandatory,
                    )
                )
            checks.append(
                F.Check(
                    f"{name}:straight_through",
                    bool(score and score.straight_through),
                    ", ".join(
                        f"{f.name}={f.kind}"
                        for f in (score.fields if score else [])
                        if f.kind not in ("correct", "abstained")
                    ),
                    mandatory=False,
                )
            )
            if score is not None:
                details[name] = {f.name: f.kind for f in score.fields}
        results.append(
            F.CaseResult.from_checks(case.id, case.document_type.value, checks, **details)
        )
    return results


async def evaluate_extraction(
    *,
    ocr: OcrEngine | None,
    options: OcrOptions,
    thresholds_file: Path,
    profile: str,
    extractors: Mapping[str, Extractor] | None = None,
    suite: str = "extraction-v1",
    category: str = "extraction",
    optional: bool = False,
    dataset_dir: Path = DATASET_DIR,
    concurrency: int = 1,
    provider_info: Mapping[str, Any] | None = None,
) -> F.SuiteResult:
    started = time.perf_counter()
    engines = {"rules": rules_extractor, **(extractors or {})}
    info: dict[str, Any] = {"ocr": ocr.version if ocr is not None else "none"}
    if isinstance(ocr, TesseractOcr):
        info |= {"psm": ocr.page_segmentation_mode, "median_filter": ocr.median_filter}
    info |= dict(provider_info or {})
    if ocr is None or (isinstance(ocr, TesseractOcr) and not ocr.available()):
        return F.SuiteResult(
            suite,
            category,
            DATASET_VERSION,
            provider=info,
            optional=optional,
            blocked_reason="OCR engine unavailable: install Tesseract (brew install tesseract / "
            "apt-get install tesseract-ocr) or check TESSERACT_CMD",
        )
    cases = load_cases(dataset_dir)
    prepared = await asyncio.to_thread(prepare_cases, cases, ocr, options, dataset_dir)
    scored = {
        name: await run_extractor(prepared, fn, concurrency=concurrency)
        for name, fn in engines.items()
    }
    metrics = ocr_metrics(prepared)
    for name, rows in scored.items():
        metrics += extraction_metrics(name, rows)
    thresholds = F.load_thresholds(thresholds_file, profile)
    metrics = F.apply_thresholds(metrics, thresholds)
    notes = [
        f"threshold without a measured metric: {m}"
        for m in F.missing_threshold_metrics(metrics, thresholds)
    ]
    if not thresholds:
        notes.append(f"no extraction thresholds for profile {profile!r}: metrics are not gated")
    parse_ms = [p.parse_ms for p in prepared]
    configs = [
        {
            "config": "ocr",
            "documents": len(prepared),
            "parse_errors": sum(1 for p in prepared if p.error),
            "latency_ms_p50": round(median(parse_ms), 1),
            "latency_ms_p95": _percentile(parse_ms, 0.95),
        },
        *(config_record(name, rows) for name, rows in scored.items()),
    ]
    return F.SuiteResult(
        suite,
        category,
        DATASET_VERSION,
        provider=info | {"extractors": list(engines)},
        cases=case_results(scored, frozenset(engines)),
        metrics=metrics,
        configs=configs,
        notes=notes,
        optional=optional,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
