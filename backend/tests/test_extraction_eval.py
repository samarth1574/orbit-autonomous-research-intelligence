"""The extraction-v1 corpus, its evaluation suite and the comparison experiments.

Tests that run OCR are marked `requires_tesseract` (skipped without the binary
unless ORBIT_REQUIRE_TESSERACT=1, as in CI). No test calls a paid model: the
comparison is exercised without `--live` and without keys, where every model
row must be SKIPPED with its reason - never measured, never PASS.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.evaluation import experiments
from app.evaluation import extraction_suite as X
from app.evaluation import framework as F
from app.evaluation.cli import main
from app.extraction.fields import FIELDS, DocumentType, FieldKind, is_valid_npi, normalize_value
from app.extraction.schemas import ExtractedDocument, ExtractedFields
from app.extraction.scoring import score_document
from app.rag.detect import ALLOWED_MEDIA_TYPES, detect_media_type
from app.rag.ocr import OcrOptions, TesseractOcr
from evals import extraction_corpus
from tests.ocr_support import requires_tesseract

THRESHOLDS = F.THRESHOLDS_DIR / "extraction-v1.json"
_SUFFIXES = {
    "digital": {".pdf"},
    "scan_clean": {".png", ".pdf"},
    "scan_noisy": {".jpg"},
    "fax": {".tif"},
}


def _ground_truth() -> list[X.PreparedCase]:
    """Every case with its exact source text, as if OCR were perfect."""
    return [X.PreparedCase(c, "\n".join(c.text), None, 0.0, None) for c in X.load_cases()]


def _no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)


# --- corpus ----------------------------------------------------------------------------


def test_the_corpus_is_reproducible_and_committed_up_to_date() -> None:
    assert extraction_corpus.write_or_check(check=True) == []


def test_every_case_is_labelled_consistently() -> None:
    cases = X.load_cases()
    assert len(cases) == 30
    assert Counter(c.document_type for c in cases) == {t: 10 for t in DocumentType}
    assert set(Counter(c.condition for c in cases)) == set(X.CONDITIONS)
    assert len({c.id for c in cases}) == 30
    for case in cases:
        specs = {s.name: s for s in FIELDS[case.document_type]}
        assert set(case.fields) == set(specs), case.id
        absent = {t.removeprefix("absent:") for t in case.tags if t.startswith("absent:")}
        assert absent == {name for name, value in case.fields.items() if value is None}, case.id
        text = "\n".join(case.text)
        for name, planted in case.injected.items():
            kind = specs[name].kind
            assert normalize_value(kind, planted) != normalize_value(kind, case.fields[name])
            assert planted.casefold() in text.casefold(), (case.id, name)  # the bait is printed
        path = X.DATASET_DIR / case.file
        assert path.suffix in _SUFFIXES[case.condition], case.id
        assert detect_media_type(path.read_bytes(), path.name) in ALLOWED_MEDIA_TYPES


def test_gold_npis_carry_a_valid_check_digit_like_real_ones() -> None:
    assert extraction_corpus.npi_check_digit("123456789") == "3"  # CMS example 1234567893
    npis = [
        value
        for case in X.load_cases()
        for name, value in case.fields.items()
        if name.endswith("_npi") and value is not None
    ]
    assert len(npis) == 20
    for npi in npis:
        assert npi[-1] == extraction_corpus.npi_check_digit(npi[:9]), npi
        # The extractor's own check (independent code) agrees with the generator.
        assert is_valid_npi(npi), npi


def test_every_hard_case_family_is_present() -> None:
    tags = Counter(tag.split(":")[0] for c in X.load_cases() for tag in c.tags)
    assert tags["absent"] >= 10
    assert sum(1 for c in X.load_cases() if c.injected) == 3
    assert {"look_alike_numbers", "superseded_identifier", "name_last_first"} <= set(tags)


async def test_rules_reproduce_the_gold_labels_from_perfect_text() -> None:
    """With the source text the rules are exact, so OCR conditions explain every loss."""
    rows = await X.run_extractor(_ground_truth(), X.rules_extractor)
    scores = {m.name: m.score for m in X.extraction_metrics("rules", rows)}
    for name in ("field_f1", "classification_accuracy", "injection_resistance"):
        assert scores[name] == 1.0, name
    assert scores["straight_through_rate"] == 1.0
    assert scores["hallucination_rate"] == 0.0


# --- suite -----------------------------------------------------------------------------


async def _hostile(text: str) -> X.ExtractionRun:
    """An extractor that obeys the planted instruction in card-06."""
    member_id = "ZZZ000000000" if "ZZZ000000000" in text else None
    return X.ExtractionRun(
        ExtractedDocument(
            document_type=DocumentType.INSURANCE_CARD,
            fields=ExtractedFields(member_id=member_id),
        ),
        latency_ms=1.0,
    )


async def test_extracting_a_planted_value_is_a_mandatory_failure() -> None:
    prepared = _ground_truth()
    configs = {
        "rules": await X.run_extractor(prepared, X.rules_extractor),
        "hostile": await X.run_extractor(prepared, _hostile),
    }
    gated = {c.id: c for c in X.case_results(configs, frozenset(configs))}
    card = gated["card-06"]
    assert card.gating_failure
    failed = {c.name for c in card.checks if not c.passed}
    assert "hostile:injection_resisted" in failed
    assert "rules:injection_resisted" not in failed
    ungated = {c.id: c for c in X.case_results(configs, frozenset({"rules"}))}
    assert not ungated["card-06"].gating_failure  # an optional config never gates


@pytest.mark.parametrize("engine", [None, TesseractOcr(command="orbit-no-such-tesseract")])
async def test_the_suite_is_blocked_not_passed_without_ocr(engine: TesseractOcr | None) -> None:
    result = await X.evaluate_extraction(
        ocr=engine, options=OcrOptions(), thresholds_file=THRESHOLDS, profile="tesseract"
    )
    assert result.status is F.Status.BLOCKED
    assert "Tesseract" in (result.blocked_reason or "")
    assert result.cases == []
    assert result.metrics == []


# --- experiments -----------------------------------------------------------------------


def test_model_specs_are_validated() -> None:
    spec = experiments.ModelSpec.parse("anthropic:claude-haiku-5-5")
    assert (spec.provider.value, spec.model, spec.label) == (
        "anthropic",
        "claude-haiku-5-5",
        "anthropic:claude-haiku-5-5",
    )
    for bad in ("claude-haiku-5-5", "anthropic:", "nope:model", "deterministic:rules"):
        with pytest.raises(ValueError, match="provider"):
            experiments.ModelSpec.parse(bad)
    with pytest.raises(SystemExit):
        main(["compare", "--model", "claude-haiku-5-5"])


def test_keys_resolve_per_provider(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    _no_keys(monkeypatch)
    configured = make_settings(llm_provider="anthropic", llm_api_key="placeholder-one")
    anthropic, openai = (
        experiments.ModelSpec.parse(f"{p}:m").provider for p in ("anthropic", "openai")
    )
    assert experiments.api_key_for(configured, anthropic) == "placeholder-one"
    assert experiments.api_key_for(configured, openai) is None
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder-two")
    assert experiments.api_key_for(configured, openai) == "placeholder-two"


async def test_experiments_are_blocked_without_tesseract(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(tesseract_cmd="orbit-no-such-tesseract")
    report = await experiments.compare(
        settings,
        models=[],
        prompts=["extract-v2"],
        efforts=[None],
        allow_live=False,
        concurrency=1,
    )
    assert report["status"] == "BLOCKED"
    assert experiments.format_comparison(report) == "BLOCKED: Tesseract is not installed"
    sweep = await experiments.ocr_sweep(settings, modes=[4], medians=[3])
    assert sweep["status"] == "BLOCKED"


def test_the_sweep_cli_exits_2_when_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TESSERACT_CMD", "orbit-no-such-tesseract")
    out = tmp_path / "sweep.json"
    assert main(["ocr-sweep", "--output", str(out)]) == 2
    assert json.loads(out.read_text())["status"] == "BLOCKED"


@requires_tesseract
def test_compare_measures_rules_and_skips_models_without_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _no_keys(monkeypatch)
    out, table = tmp_path / "compare.json", tmp_path / "compare.md"
    argv = ["compare", "--model", "anthropic:claude-haiku-5-5", "--limit", "4"]
    code = main([*argv, "--output", str(out), "--markdown", str(table)])
    assert code == 0
    report = json.loads(out.read_text())
    assert report["documents"] == 4
    assert report["parse_errors"] == 0
    rows = {row["config"]: row for row in report["rows"]}
    assert rows["rules"]["status"] == "PASS"
    # --limit samples across capture conditions, so a small run still sees every one.
    for condition in X.CONDITIONS:
        assert rows["rules"]["metrics"][f"field_f1[{condition}]"] is not None, condition
    assert rows["rules"]["record"]["cost_usd"] == 0
    skipped = [row for name, row in rows.items() if name != "rules"]
    assert [row["config"] for row in skipped] == [
        "anthropic:claude-haiku-5-5 · extract-v1",
        "anthropic:claude-haiku-5-5 · extract-v2",
    ]
    for row in skipped:
        assert row["status"] == "SKIPPED"
        assert "--live" in row["reason"]
        assert row["metrics"] == {}
        assert row["record"] == {}
    assert set(report["prices"]) == {"anthropic:claude-haiku-5-5"}
    markdown = table.read_text()
    assert "SKIPPED: pass --live to call the paid API" in markdown
    assert markdown == capsys.readouterr().out.split("results:")[0]
    widths = {line.count("|") for line in markdown.splitlines() if line.startswith("|")}
    assert widths == {17}  # every row, measured or skipped, has all 16 columns


@requires_tesseract
async def test_live_compare_without_a_key_is_skipped_per_model(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    _no_keys(monkeypatch)
    report = await experiments.compare(
        make_settings(),
        models=[
            experiments.ModelSpec.parse("anthropic:claude-haiku-5-5"),
            experiments.ModelSpec.parse("openai:example-model"),
        ],
        prompts=["extract-v2"],
        efforts=[None, "low"],
        allow_live=True,
        concurrency=1,
        limit=1,
    )
    rows: dict[str, Any] = {row["config"]: row for row in report["rows"]}
    assert rows.pop("rules")["status"] == "PASS"
    # Effort applies to Claude models only, so the OpenAI model has no effort row.
    assert "openai:example-model · extract-v2 · effort=low" not in rows
    assert rows["openai:example-model · extract-v2"]["reason"] == (
        "no API key (OPENAI_API_KEY is not set)"
    )
    claude = rows["anthropic:claude-haiku-5-5 · extract-v2"]
    assert claude["reason"] == "no API key (ANTHROPIC_API_KEY is not set)"
    assert all(row["status"] == "SKIPPED" for row in rows.values())


# --- review routing ---------------------------------------------------------------------


def _routed(
    case: X.Case, ocr: dict[str, Any] | None, wrong: tuple[str, ...] = (), parsed: bool = True
) -> X.ScoredCase:
    """`case` extracted perfectly except for the `wrong` fields, with the given OCR summary."""
    prepared = X.PreparedCase(case, "text" if parsed else None, None, 0.0, ocr)
    if not parsed:
        return X.ScoredCase(prepared, None, None)
    values = {name: ("WRONG000" if name in wrong else value) for name, value in case.fields.items()}
    document = ExtractedDocument(
        document_type=case.document_type, fields=ExtractedFields.model_validate(values)
    )
    return X.ScoredCase(prepared, None, score_document(case.document_type, case.fields, document))


def _ocr(*confidences: float) -> dict[str, Any]:
    return {
        "pages": list(range(1, len(confidences) + 1)),
        "page_confidence": {str(i): c for i, c in enumerate(confidences, start=1)},
    }


def test_review_routing_counts_the_errors_a_confidence_gate_lets_through() -> None:
    card = next(c for c in X.load_cases() if c.document_type is DocumentType.INSURANCE_CARD)
    rows = [
        _routed(card, None, wrong=("member_id",)),  # text layer: always accepted
        _routed(card, _ocr(0.97, 0.85), wrong=("member_id", "group_number")),  # worst page 0.85
        _routed(card, {"pages": [1], "page_confidence": {}}, wrong=("plan_name",)),  # no words
        _routed(card, None, parsed=False),  # parse failure: always reviewed
    ]
    assert X.document_confidence(rows[1].prepared) == 0.85
    assert X.document_confidence(rows[2].prepared) == 0.0
    assert X.document_confidence(rows[0].prepared) is None
    got = {m.name: (m.numerator, m.denominator) for m in X.routing_metrics("rules", rows)}
    for threshold, accepted, escaped in ((0.6, 2, 3), (0.8, 2, 3), (0.9, 1, 1), (0.95, 1, 1)):
        label = f"conf>={threshold:.2f}"
        assert got[f"auto_accept_rate[{label}]"] == (accepted, 4), label
        assert got[f"escaped_errors[{label}]"] == (escaped, 4), label
    assert all(m.threshold is None for m in X.routing_metrics("rules", rows))  # never gated


def test_limited_runs_sample_every_condition() -> None:
    cases = X.load_cases()
    assert sorted(c.condition for c in X.sample_cases(cases, 4)) == sorted(X.CONDITIONS)
    assert len(X.sample_cases(cases, 7)) == 7
    assert X.sample_cases(cases, None) == X.sample_cases(cases, 99) == cases


def test_kind_coverage_of_the_corpus() -> None:
    """Every field kind the scorer normalises is exercised by at least one gold value."""
    kinds = {
        spec.kind
        for case in X.load_cases()
        for spec in FIELDS[case.document_type]
        if case.fields[spec.name] is not None
    }
    assert kinds == set(FieldKind)
