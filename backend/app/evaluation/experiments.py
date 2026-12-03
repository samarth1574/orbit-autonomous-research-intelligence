"""Experiments over the extraction-v1 corpus: model/prompt comparison and an OCR sweep.

`compare` runs the same OCR output through several extractor configurations
- the `rules` baseline and every requested `provider:model` × prompt version
(× effort, for Claude models) - and tabulates accuracy, latency, tokens and
estimated cost side by side. OCR runs once, so every configuration sees the
identical text and differences come from the extractor alone. Paid calls run
only with `--live` and an API key; otherwise those rows are SKIPPED with the
reason, never filled in.

`ocr_sweep` measures Tesseract settings (page segmentation mode × median
filter) with the deterministic rules extractor: character error rate and
field F1 per capture condition, and parse time. It is how the defaults in
`Settings` were chosen (docs/document-ai.md).
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from app.core.config import LLMProviderKind, Settings
from app.evaluation import extraction_suite as X
from app.evaluation import framework as F
from app.extraction.llm import PROMPT_VERSIONS
from app.providers.anthropic_provider import AnthropicProvider, Effort, supports_effort
from app.providers.base import LLMProvider, ProviderError
from app.providers.pricing import BUILTIN_PRICES, ModelPrice, price_key
from app.providers.registry import build_llm_provider, retry_policy
from app.rag.ocr import TesseractOcr, ocr_options

# Standard per-provider key variables, used when the provider is not the one
# configured in LLM_PROVIDER / LLM_API_KEY (so two providers can be compared).
_KEY_VARIABLES = {
    LLMProviderKind.ANTHROPIC: "ANTHROPIC_API_KEY",
    LLMProviderKind.OPENAI: "OPENAI_API_KEY",
}
_EFFORTS: tuple[Effort, ...] = ("low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True)
class ModelSpec:
    provider: LLMProviderKind
    model: str

    @classmethod
    def parse(cls, raw: str) -> ModelSpec:
        provider, sep, model = raw.partition(":")
        if not sep or not model:
            raise ValueError(f"expected provider:model, got {raw!r}")
        try:
            kind = LLMProviderKind(provider)
        except ValueError as exc:
            raise ValueError(f"unknown provider {provider!r}") from exc
        if kind is LLMProviderKind.DETERMINISTIC:
            raise ValueError(
                "the deterministic provider has no models; the rules row is always run"
            )
        return cls(kind, model)

    @property
    def label(self) -> str:
        return f"{self.provider.value}:{self.model}"


@dataclass
class Row:
    config: str
    status: str  # PASS (measured) | SKIPPED | BLOCKED
    reason: str | None = None
    metrics: dict[str, float | None] = field(default_factory=dict)
    record: dict[str, Any] = field(default_factory=dict)


def api_key_for(settings: Settings, kind: LLMProviderKind) -> str | None:
    if settings.llm_provider is kind and settings.llm_api_key is not None:
        value = settings.llm_api_key.get_secret_value().strip()
        if value:
            return value
    variable = _KEY_VARIABLES.get(kind)
    value = os.environ.get(variable, "").strip() if variable else ""
    return value or None


def build_provider(settings: Settings, spec: ModelSpec, effort: Effort | None) -> LLMProvider:
    key = api_key_for(settings, spec.provider)
    if key is None:
        variable = _KEY_VARIABLES.get(spec.provider, "LLM_API_KEY")
        raise ProviderError(f"no API key: set {variable} (or LLM_API_KEY with LLM_PROVIDER)")
    if spec.provider is LLMProviderKind.ANTHROPIC:
        return AnthropicProvider(
            api_key=key,
            base_url=settings.llm_base_url if settings.llm_provider is spec.provider else None,
            timeout_seconds=settings.llm_timeout_seconds,
            retry_policy=retry_policy(settings),
            effort=effort,
        )
    update: dict[str, Any] = {
        "llm_provider": spec.provider,
        "llm_model": spec.model,
        "llm_api_key": SecretStr(key),
    }
    if settings.llm_provider is not spec.provider:
        update["llm_base_url"] = None  # a base URL belongs to the configured provider only
    provider = build_llm_provider(settings.model_copy(update=update))
    if provider is None:  # pragma: no cover - deterministic specs are rejected in parse
        raise ProviderError("no provider")
    return provider


_TABLE_METRICS = (
    "field_f1",
    "field_precision",
    "field_recall",
    "straight_through_rate",
    "hallucination_rate",
    "injection_resistance",
    "field_f1[digital]",
    "field_f1[scan_clean]",
    "field_f1[scan_noisy]",
    "field_f1[fax]",
)


def _scores(metrics: Sequence[Any]) -> dict[str, float | None]:
    return {m.name: (None if m.score is None else round(m.score, 6)) for m in metrics}


async def compare(
    settings: Settings,
    *,
    models: Sequence[ModelSpec],
    prompts: Sequence[str],
    efforts: Sequence[Effort | None],
    allow_live: bool,
    concurrency: int,
    prices: Mapping[str, ModelPrice] | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    ocr = TesseractOcr(
        command=settings.tesseract_cmd,
        languages=settings.ocr_languages,
        page_segmentation_mode=settings.ocr_page_segmentation_mode,
        timeout_seconds=settings.ocr_timeout_seconds,
        median_filter=settings.ocr_median_filter,
    )
    started = datetime.now(UTC)
    base: dict[str, Any] = {
        "command": "compare",
        "started_at": started.isoformat(timespec="seconds"),
        "git_sha": F.git_sha(),
        "dataset_version": X.DATASET_VERSION,
        "ocr": {
            "engine": ocr.version,
            "psm": ocr.page_segmentation_mode,
            "median_filter": ocr.median_filter,
        },
    }
    if not ocr.available():
        return base | {"status": "BLOCKED", "reason": "Tesseract is not installed", "rows": []}
    cases = X.sample_cases(X.load_cases(), limit)
    prepared = X.prepare_cases(cases, ocr, ocr_options(settings))
    rows: list[Row] = []

    rules_rows = await X.run_extractor(prepared, X.rules_extractor)
    rows.append(
        Row(
            "rules",
            "PASS",
            metrics=_scores(X.extraction_metrics("rules", rules_rows)),
            record=X.config_record("rules", rules_rows, model=None, prompt=None, effort=None),
        )
    )
    for spec in models:
        for prompt in prompts:
            for effort in efforts:
                if effort is not None and not (
                    spec.provider is LLMProviderKind.ANTHROPIC and supports_effort(spec.model)
                ):
                    continue
                label = f"{spec.label} · {prompt}" + (f" · effort={effort}" if effort else "")
                if not allow_live:
                    rows.append(Row(label, "SKIPPED", "pass --live to call the paid API"))
                    continue
                if api_key_for(settings, spec.provider) is None:
                    variable = _KEY_VARIABLES.get(spec.provider, "LLM_API_KEY")
                    rows.append(Row(label, "SKIPPED", f"no API key ({variable} is not set)"))
                    continue
                try:
                    provider = build_provider(settings, spec, effort)
                except ProviderError as exc:
                    rows.append(Row(label, "BLOCKED", type(exc).__name__))
                    continue
                extractor = X.llm_extractor(
                    provider, spec.model, prompt_version=prompt, prices=prices
                )
                scored = await X.run_extractor(prepared, extractor, concurrency=concurrency)
                record = X.config_record(
                    label, scored, model=spec.label, prompt=prompt, effort=effort
                )
                rows.append(
                    Row(
                        label,
                        "PASS",
                        metrics=_scores(X.extraction_metrics(label, scored)),
                        record=record,
                    )
                )
    priced = {
        key: {"input": p.input_per_mtok, "output": p.output_per_mtok, "source": p.source}
        for key, p in {**BUILTIN_PRICES, **(prices or {})}.items()
        if any(key == price_key(s.provider.value, s.model) for s in models)
    }
    return base | {
        "status": "PASS",
        "documents": len(prepared),
        "parse_errors": sum(1 for p in prepared if p.error),
        "prices": priced,
        "concurrency": concurrency,
        "rows": [row.__dict__ for row in rows],
        "completed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def format_comparison(report: Mapping[str, Any]) -> str:
    """A Markdown table of the comparison (also printed by the CLI)."""
    if report.get("status") == "BLOCKED":
        return f"BLOCKED: {report.get('reason')}"
    ocr = report["ocr"]
    lines = [
        f"Extraction comparison · {report['dataset_version']} · {report['documents']} documents"
        f" · OCR {ocr['engine']} (psm {ocr['psm']}, median {ocr['median_filter']})"
        f" · git {report['git_sha']}",
        "",
        "| Configuration | Field F1 | Precision | Recall | Straight-through | Hallucination |"
        " Injection resisted | F1 digital | F1 clean scan | F1 noisy | F1 fax | p50 ms | p95 ms |"
        " Tokens/doc (in/out) | $ / 1k docs | Errors |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["rows"]:
        if row["status"] != "PASS":
            lines.append(f"| {row['config']} | {row['status']}: {row['reason']} |" + " |" * 14)
            continue
        m, r = row["metrics"], row["record"]
        docs = max(1, r["documents"])
        tokens = (
            f"{r['input_tokens'] // docs}/{r['output_tokens'] // docs}"
            if r["input_tokens"]
            else "0/0"
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    row["config"],
                    *(_fmt(m.get(name)) for name in _TABLE_METRICS),
                    _fmt(r["latency_ms_p50"], 1),
                    _fmt(r["latency_ms_p95"], 1),
                    tokens,
                    _fmt(r["cost_usd_per_1k_documents"], 2),
                    str(r["errors"]),
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append(
        "Costs are estimates: provider-reported tokens × list prices (app/providers/pricing.py);"
        " — means unpriced. Latency is wall time per extraction call"
        f" (concurrency {report['concurrency']})."
    )
    return "\n".join(lines)


async def ocr_sweep(
    settings: Settings,
    *,
    modes: Sequence[int] = (3, 4, 6),
    medians: Sequence[int] = (0, 3, 5),
) -> dict[str, Any]:
    cases = X.load_cases()
    rows = []
    for psm in modes:
        for median_filter in medians:
            ocr = TesseractOcr(
                command=settings.tesseract_cmd,
                languages=settings.ocr_languages,
                page_segmentation_mode=psm,
                timeout_seconds=settings.ocr_timeout_seconds,
                median_filter=median_filter,
            )
            if not ocr.available():
                return {"status": "BLOCKED", "reason": "Tesseract is not installed", "rows": []}
            prepared = X.prepare_cases(cases, ocr, ocr_options(settings))
            scored = await X.run_extractor(prepared, X.rules_extractor)
            metrics = _scores([*X.ocr_metrics(prepared), *X.extraction_metrics("rules", scored)])
            scanned = [p.parse_ms for p in prepared if p.case.condition != "digital"]
            rows.append(
                {
                    "psm": psm,
                    "median_filter": median_filter,
                    "metrics": metrics,
                    "ms_per_scanned_page": round(sum(scanned) / max(1, len(scanned)), 1),
                }
            )
    return {
        "status": "PASS",
        "dataset_version": X.DATASET_VERSION,
        "engine": TesseractOcr(command=settings.tesseract_cmd).version,
        "git_sha": F.git_sha(),
        "rows": rows,
    }


def format_sweep(report: Mapping[str, Any]) -> str:
    if report.get("status") == "BLOCKED":
        return f"BLOCKED: {report.get('reason')}"
    lines = [
        f"OCR sweep · {report['dataset_version']} · {report['engine']} · rules extractor"
        f" · git {report['git_sha']}",
        "",
        "| PSM | Median | CER clean | CER noisy | CER fax | F1 clean | F1 noisy | F1 fax |"
        " F1 all | ms / scanned page |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["rows"]:
        m = row["metrics"]
        lines.append(
            f"| {row['psm']} | {row['median_filter'] or 'off'} | "
            + " | ".join(
                _fmt(m.get(name))
                for name in (
                    "cer[scan_clean]",
                    "cer[scan_noisy]",
                    "cer[fax]",
                    "field_f1[scan_clean]",
                    "field_f1[scan_noisy]",
                    "field_f1[fax]",
                    "field_f1",
                )
            )
            + f" | {row['ms_per_scanned_page']} |"
        )
    return "\n".join(lines)


EFFORT_CHOICES = _EFFORTS
PROMPT_CHOICES = PROMPT_VERSIONS
