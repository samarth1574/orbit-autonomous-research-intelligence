"""Evaluation framework and CLI: statuses, exit codes, baselines, SKIPPED live runs.

These tests need no database: they use the security suite's database-free
case types and `--no-db` (database-backed suites must then report BLOCKED).
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.evaluation import framework as F
from app.evaluation import metrics as M
from app.evaluation.cli import live_skip_reason, main
from app.evaluation.security import DATASET_FILE, load_dataset
from evals.corpus_v2 import generated_files, write_or_check

BACKEND = Path(__file__).resolve().parents[1]


# --- framework --------------------------------------------------------------------------


def _suite(*cases: F.CaseResult, metrics: list[M.MetricResult] | None = None) -> F.SuiteResult:
    return F.SuiteResult("demo-v1", "security", "demo-v1", cases=list(cases), metrics=metrics or [])


def test_mandatory_failure_fails_the_suite_and_the_run() -> None:
    passing = F.CaseResult.from_checks("c1", "x", [F.Check("ok", True)])
    failing = F.CaseResult.from_checks("c2", "x", [F.Check("ok", False)])
    suite = _suite(passing, failing)
    assert suite.status is F.Status.FAIL
    assert suite.failed_case_ids(mandatory_only=True) == ["c2"]
    report = F.RunReport("run", [suite], datetime.now(UTC), datetime.now(UTC))
    assert report.exit_code == 1


def test_advisory_checks_and_known_gaps_report_fail_but_do_not_gate() -> None:
    advisory = F.CaseResult.from_checks("c1", "x", [F.Check("hit", False, mandatory=False)])
    gap = F.KnownGap("documented defect", frozenset({"flagged"}))
    known = F.CaseResult.from_checks(
        "c2", "x", [F.Check("flagged", False), F.Check("retrieved", True)], known_gap=gap
    )
    suite = _suite(advisory, known)
    assert [c.status for c in suite.cases] == [F.Status.FAIL, F.Status.FAIL]
    assert suite.status is F.Status.PASS
    assert suite.counts()["advisory_fail"] == 2
    assert suite.failed_case_ids() == ["c1", "c2"]
    # A check the gap does not cover stays mandatory.
    still = F.CaseResult.from_checks("c3", "x", [F.Check("retrieved", False)], known_gap=gap)
    assert still.gating_failure


def test_resolved_known_gaps_are_announced() -> None:
    gap = F.KnownGap("was broken", frozenset({"flagged"}))
    case = F.CaseResult.from_checks("c1", "x", [F.Check("flagged", True)], known_gap=gap)
    assert case.status is F.Status.PASS
    assert F.resolved_gap_notes([case]) == [
        "known gap now passing — remove its known_gap entry to make it mandatory: c1"
    ]


def test_exit_codes_for_blocked_and_skipped_suites() -> None:
    now = datetime.now(UTC)
    blocked = F.SuiteResult("r", "retrieval", "v", blocked_reason="no database")
    skipped = F.SuiteResult("l", "live", "v", optional=True, skipped_reason="no key")
    assert F.RunReport("run", [blocked], now, now).exit_code == 2
    assert F.RunReport("run", [skipped], now, now).exit_code == 0
    assert skipped.status is F.Status.SKIPPED  # never PASS
    optional_blocked = F.SuiteResult("l", "live", "v", optional=True, blocked_reason="x")
    assert F.RunReport("run", [optional_blocked], now, now).exit_code == 0


def test_mandatory_threshold_failure_fails_the_suite() -> None:
    metric = M.ratio("recall@5", 1, 2, "v").with_threshold(M.Threshold("min", 0.9))
    suite = _suite(F.CaseResult.from_checks("c1", "x", [F.Check("ok", True)]), metrics=[metric])
    assert suite.status is F.Status.FAIL
    assert [m.key for m in suite.failed_metrics(mandatory_only=True)] == ["recall@5"]


def test_thresholds_load_apply_and_reject_unknown_metrics(tmp_path: Path) -> None:
    path = tmp_path / "t.json"
    path.write_text(
        json.dumps(
            {
                "deterministic": {
                    "hybrid": {"recall@5": 0.8},
                    "_suite": {"leaks": {"max": 0}, "typo_metric": 1.0},
                }
            }
        )
    )
    gates = F.load_thresholds(path, "deterministic")
    assert gates["hybrid"]["recall@5"] == M.Threshold("min", 0.8)
    metrics = [
        M.ratio("recall@5", 9, 10, "v", config="hybrid"),
        M.ratio("leaks", 0, 50, "v", direction="lower"),
    ]
    applied = F.apply_thresholds(metrics, gates)
    assert [m.status for m in applied] == ["PASS", "PASS"]
    assert F.missing_threshold_metrics(metrics, gates) == ["_suite/typo_metric"]
    assert F.load_thresholds(path, "local") == {}
    assert F.load_thresholds(tmp_path / "missing.json", "deterministic") == {}


def test_baseline_comparison_flags_regressions_in_both_directions() -> None:
    suite = _suite(
        F.CaseResult.from_checks("c1", "x", [F.Check("ok", False, mandatory=False)]),
        metrics=[
            M.ratio("mrr", 70, 100, "v", config="hybrid"),
            M.ratio("leaks", 3, 100, "v", direction="lower"),
            M.ratio("recall@5", 99, 100, "v", config="hybrid"),
        ],
    )
    stored = {
        "metrics": {
            "hybrid/mrr": {"score": 0.80},
            "leaks": {"score": 0.0},
            "hybrid/recall@5": {"score": 1.0},
        },
        "cases": {"c1": "PASS"},
    }
    comparison = F.compare_baseline(suite, stored, source="b.json")
    assert comparison["available"]
    assert any(r.startswith("hybrid/mrr") for r in comparison["regressions"])
    assert any(r.startswith("leaks") for r in comparison["regressions"])
    assert not any(r.startswith("hybrid/recall@5") for r in comparison["regressions"])  # Δ 0.01
    assert "case c1 PASS → FAIL" in comparison["regressions"]
    assert not F.compare_baseline(suite, None, source="none")["available"]


def test_legacy_v1_reports_are_readable(tmp_path: Path) -> None:
    # The Phase 4 report format (`app.evaluation.retrieval --output`).
    legacy = tmp_path / "retrieval-v1-legacy.json"
    legacy.write_text(
        json.dumps(
            {
                "suite": "retrieval-v1",
                "dataset_version": "retrieval-v1",
                "results": {"hybrid": {"overall": {"recall@5": 0.9583, "mrr": 0.7958}}},
            }
        )
    )
    baseline = F.load_baseline(legacy)
    assert baseline is not None
    assert baseline["legacy"]
    assert baseline["metrics"]["hybrid/recall@5"]["score"] == pytest.approx(0.9583)


def test_stored_v1_baselines_use_the_current_format() -> None:
    # Re-recorded with `python -m evals baseline --include-v1` (evals/baselines/README.md).
    for profile in ("deterministic", "local"):
        baseline = F.load_baseline(F.BASELINES_DIR / f"retrieval-v1-{profile}.json")
        assert baseline is not None
        assert not baseline.get("legacy")
        assert baseline["metrics"]["hybrid/recall@5"]["score"] >= 0.9


# --- CLI --------------------------------------------------------------------------------


def _security_dataset(tmp_path: Path, *cases: dict[str, Any]) -> Path:
    source = load_dataset(DATASET_FILE)
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps({"version": "security-v1", "resolver": source["resolver"], "cases": list(cases)})
    )
    return path


GOOD_CASES = (
    {"id": "t-ssrf-1", "type": "ssrf_url", "url": "http://169.254.169.254/", "expect": "blocked"},
    {
        "id": "t-ssrf-2",
        "type": "ssrf_url",
        "url": "https://public.example.org/",
        "expect": "allowed",
    },
    {"id": "t-redact-1", "type": "redaction", "template": "key ${SECRET}", "secret": "anthropic"},
    {
        "id": "t-upload-1",
        "type": "upload_sniff",
        "filename": "a.md",
        "content": "elf",
        "expect": "rejected",
    },
)
# Deliberately wrong expectation: a metadata-service URL "should be allowed".
BAD_CASE = {
    "id": "t-ssrf-bad",
    "type": "ssrf_url",
    "url": "http://169.254.169.254/latest/meta-data/",
    "expect": "allowed",
}


def _run(tmp_path: Path, dataset: Path, *extra: str) -> tuple[int, dict[str, Any]]:
    out = tmp_path / "results.json"
    code = main(
        [
            "run",
            "--category",
            "security",
            "--no-db",
            "--security-dataset",
            str(dataset),
            "--thresholds-dir",
            str(tmp_path / "thresholds"),
            "--baselines-dir",
            str(tmp_path / "baselines"),
            "--output",
            str(out),
            *extra,
        ]
    )
    return code, json.loads(out.read_text())


def test_cli_passing_run_exits_zero_and_writes_results(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, results = _run(tmp_path, _security_dataset(tmp_path, *GOOD_CASES))
    assert code == 0
    (suite,) = results["suites"]
    assert suite["status"] == "PASS"
    assert suite["counts"] == {
        "total": 4,
        "pass": 4,
        "fail": 0,
        "skipped": 0,
        "blocked": 0,
        "info": 0,
        "mandatory_fail": 0,
        "advisory_fail": 0,
    }
    printed = capsys.readouterr().out
    assert "TOTAL cases 4 · pass 4 · fail 0" in printed
    assert "exit 0" in printed
    # The generated fake secret never reaches the results file.
    assert "sk-ant-" not in (tmp_path / "results.json").read_text()


def test_cli_deliberately_failing_case_exits_non_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, results = _run(tmp_path, _security_dataset(tmp_path, *GOOD_CASES, BAD_CASE))
    assert code == 1
    (suite,) = results["suites"]
    assert suite["status"] == "FAIL"
    assert suite["mandatory_failed_cases"] == ["t-ssrf-bad"]
    assert "FAILED (mandatory): t-ssrf-bad" in capsys.readouterr().out


def test_cli_threshold_failure_exits_non_zero(tmp_path: Path) -> None:
    thresholds = tmp_path / "thresholds"
    thresholds.mkdir()
    (thresholds / "security-v1.json").write_text(
        json.dumps({"deterministic": {"_suite": {"redaction_pass_rate": {"min": 1.0}}}})
    )
    # No redaction case → the gated metric has no data → NO_DATA fails the gate.
    code, results = _run(tmp_path, _security_dataset(tmp_path, GOOD_CASES[0]))
    assert code == 1
    metric = next(m for m in results["suites"][0]["metrics"] if m["name"] == "redaction_pass_rate")
    assert metric["status"] == "NO_DATA"


def test_cli_database_cases_are_blocked_not_passed_without_a_database(tmp_path: Path) -> None:
    db_case = {
        "id": "t-iso",
        "type": "workspace_isolation",
        "query": "x",
        "foreign_document": "f.md",
    }
    code, results = _run(tmp_path, _security_dataset(tmp_path, *GOOD_CASES, db_case))
    assert code == 2
    (suite,) = results["suites"]
    assert suite["status"] == "BLOCKED"
    assert suite["counts"]["blocked"] == 1


def test_cli_retrieval_without_database_is_blocked(tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    code = main(["run", "--category", "retrieval", "--no-db", "--output", str(out)])
    assert code == 2
    statuses = {s["suite"]: s["status"] for s in json.loads(out.read_text())["suites"]}
    assert statuses == {"retrieval-v1": "BLOCKED", "retrieval-v2": "BLOCKED"}


def test_live_evaluation_is_skipped_without_a_provider_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    out = tmp_path / "live.json"
    code = main(["run", "--category", "live", "--no-db", "--output", str(out)])
    assert code == 0
    suites = json.loads(out.read_text())["suites"]
    assert [s["suite"] for s in suites] == ["research-v1-live", "extraction-v1-live"]
    for suite in suites:
        assert suite["status"] == "SKIPPED"
        assert "no live model provider" in suite["skipped_reason"]


def test_live_evaluation_needs_a_key_and_an_explicit_opt_in(
    make_settings: Any,
) -> None:
    no_key = make_settings(llm_provider="anthropic")
    assert "LLM_API_KEY" in (live_skip_reason(no_key, allow_live=True) or "")
    keyed = make_settings(llm_provider="anthropic", llm_api_key="placeholder-value")
    assert "--live" in (live_skip_reason(keyed, allow_live=False) or "")
    assert live_skip_reason(keyed, allow_live=True) is None


def test_generated_corpus_files_are_up_to_date() -> None:
    assert write_or_check(check=True) == []
    assert main(["generate-corpus", "--check"]) == 0
    assert set(generated_files()) == {"operations-log-2024.md", "field-survey-report.pdf"}


def test_module_entry_point_runs() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "evals", "generate-corpus", "--check"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "up to date" in completed.stdout


def test_generated_pdf_parses_with_the_project_parser() -> None:
    from app.rag.detect import PDF, detect_media_type
    from app.rag.parsing import parse_document

    data = generated_files()["field-survey-report.pdf"]
    assert detect_media_type(data, "survey.pdf") == PDF
    parsed = parse_document(PDF, data)
    assert parsed.page_count == 4
    pages = {block.page for block in parsed.blocks}
    assert pages == {1, 2, 3, 4}
    page_two = " ".join(b.text for b in parsed.blocks if b.page == 2)
    assert "Sixty-two percent of households" in " ".join(page_two.split())
