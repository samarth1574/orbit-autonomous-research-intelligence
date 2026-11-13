"""Result model shared by every evaluation suite, plus thresholds and baselines.

A suite produces `CaseResult`s (stable case IDs, PASS/FAIL/SKIPPED/BLOCKED/INFO)
and `MetricResult`s (numerator, denominator, score, threshold, status, dataset
version). Exit status rules (`RunReport.exit_code`):

- 1 when any **mandatory** case fails or any **mandatory** threshold fails
  (a threshold with no data fails too);
- 2 when a required suite is BLOCKED (it could not run, e.g. no database);
- 0 otherwise. Advisory cases and thresholds (documented known gaps) are
  reported as FAIL but do not change the exit code. Optional suites (the live,
  model-dependent evaluation) may be SKIPPED; SKIPPED is never reported as PASS.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.evaluation.metrics import MetricResult, Threshold

REPO_ROOT = Path(__file__).resolve().parents[3]
EVALS_DIR = REPO_ROOT / "evals"
DATASETS_DIR = EVALS_DIR / "datasets"
THRESHOLDS_DIR = EVALS_DIR / "thresholds"
BASELINES_DIR = EVALS_DIR / "baselines"
RESULTS_DIR = EVALS_DIR / "results"

# Absolute score change that counts as a regression against the stored baseline.
REGRESSION_TOLERANCE = 0.02


class Status(StrEnum):
    PASS = "PASS"  # noqa: S105 - a status name, not a password
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"
    INFO = "INFO"


@dataclass(frozen=True)
class Check:
    """One assertion inside a case. Only failing `mandatory` checks gate a run."""

    name: str
    passed: bool
    detail: str = ""
    mandatory: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "mandatory": self.mandatory,
            **({"detail": self.detail} if self.detail else {}),
        }


@dataclass(frozen=True)
class KnownGap:
    """A measured, documented defect: the named checks (all, if empty) are
    evaluated and reported but do not gate the run until the defect is fixed."""

    reason: str
    checks: frozenset[str] = frozenset()

    @classmethod
    def parse(cls, raw: Any) -> KnownGap | None:
        if raw is None:
            return None
        if isinstance(raw, str):
            return cls(raw)
        if not isinstance(raw, Mapping) or not raw.get("reason"):
            raise ValueError(f"known_gap needs a reason: {raw!r}")
        return cls(str(raw["reason"]), frozenset(raw.get("checks") or ()))

    def covers(self, check: str) -> bool:
        return not self.checks or check in self.checks


@dataclass
class CaseResult:
    """A dataset case. FAIL when any check fails; it gates the run only when a
    failing check is mandatory (checks covered by a known gap are not)."""

    id: str
    category: str
    status: Status
    checks: list[Check] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    known_gap: str | None = None
    gap_resolved: bool = False  # every check the known gap covers now passes

    @classmethod
    def from_checks(
        cls,
        case_id: str,
        category: str,
        checks: Sequence[Check],
        *,
        known_gap: KnownGap | None = None,
        **details: Any,
    ) -> CaseResult:
        if not checks:
            raise ValueError(f"case {case_id} has no checks")
        final = list(checks)
        resolved = False
        if known_gap is not None:
            covered = [c for c in final if known_gap.covers(c.name)]
            resolved = bool(covered) and all(c.passed for c in covered)
            final = [
                Check(c.name, c.passed, c.detail, mandatory=False)
                if known_gap.covers(c.name)
                else c
                for c in final
            ]
        status = Status.PASS if all(c.passed for c in final) else Status.FAIL
        return cls(
            case_id,
            category,
            status,
            final,
            dict(details),
            known_gap.reason if known_gap else None,
            resolved,
        )

    @property
    def mandatory(self) -> bool:
        return any(c.mandatory for c in self.checks)

    @property
    def gating_failure(self) -> bool:
        return self.status is Status.FAIL and any(c.mandatory and not c.passed for c in self.checks)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "status": self.status.value,
            "mandatory": self.mandatory,
            "gating_failure": self.gating_failure,
            **({"known_gap": self.known_gap} if self.known_gap else {}),
            "checks": [c.as_dict() for c in self.checks],
            **({"details": self.details} if self.details else {}),
        }


@dataclass
class SuiteResult:
    suite: str  # e.g. "retrieval-v2"
    category: str  # retrieval | security | research | live
    dataset_version: str
    provider: dict[str, Any] = field(default_factory=dict)
    cases: list[CaseResult] = field(default_factory=list)
    metrics: list[MetricResult] = field(default_factory=list)
    configs: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    optional: bool = False
    blocked_reason: str | None = None
    skipped_reason: str | None = None
    duration_ms: int = 0
    baseline: dict[str, Any] | None = None  # comparison, filled in by `compare_baseline`

    @property
    def status(self) -> Status:
        if self.blocked_reason:
            return Status.BLOCKED
        if self.skipped_reason:
            return Status.SKIPPED
        if any(c.gating_failure for c in self.cases) or any(m.gating_failure for m in self.metrics):
            return Status.FAIL
        return Status.PASS

    def counts(self) -> dict[str, int]:
        tally = Counter(c.status.value for c in self.cases)
        return {
            "total": len(self.cases),
            "pass": tally.get("PASS", 0),
            "fail": tally.get("FAIL", 0),
            "skipped": tally.get("SKIPPED", 0),
            "blocked": tally.get("BLOCKED", 0),
            "info": tally.get("INFO", 0),
            "mandatory_fail": sum(c.gating_failure for c in self.cases),
            "advisory_fail": sum(
                c.status is Status.FAIL and not c.gating_failure for c in self.cases
            ),
        }

    def failed_case_ids(self, *, mandatory_only: bool = False) -> list[str]:
        return [
            c.id
            for c in self.cases
            if c.status is Status.FAIL and (c.gating_failure or not mandatory_only)
        ]

    def failed_metrics(self, *, mandatory_only: bool = False) -> list[MetricResult]:
        return [
            m
            for m in self.metrics
            if m.threshold is not None
            and m.status in ("FAIL", "NO_DATA")
            and (m.threshold.gate == "mandatory" or not mandatory_only)
        ]

    def metric(self, name: str, config: str = "") -> MetricResult:
        for m in self.metrics:
            if m.name == name and m.config == config:
                return m
        raise KeyError(f"{config}/{name}" if config else name)

    def as_dict(self) -> dict[str, Any]:
        return {
            "suite": self.suite,
            "category": self.category,
            "dataset_version": self.dataset_version,
            "status": self.status.value,
            "optional": self.optional,
            **({"blocked_reason": self.blocked_reason} if self.blocked_reason else {}),
            **({"skipped_reason": self.skipped_reason} if self.skipped_reason else {}),
            "provider": self.provider,
            "duration_ms": self.duration_ms,
            "counts": self.counts(),
            "failed_cases": self.failed_case_ids(),
            "mandatory_failed_cases": self.failed_case_ids(mandatory_only=True),
            "metrics": [m.as_dict() for m in self.metrics],
            "configs": self.configs,
            "cases": [c.as_dict() for c in self.cases],
            "notes": self.notes,
            **({"baseline": self.baseline} if self.baseline is not None else {}),
        }


@dataclass
class RunReport:
    command: str
    suites: list[SuiteResult]
    started_at: datetime
    completed_at: datetime
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        if any(s.status is Status.FAIL for s in self.suites):
            return 1
        if any(s.status is Status.BLOCKED and not s.optional for s in self.suites):
            return 2
        return 0

    @property
    def regressions(self) -> list[str]:
        return [
            f"{s.suite}: {r}"
            for s in self.suites
            if s.baseline
            for r in s.baseline.get("regressions", [])
        ]

    def as_dict(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat(),
            "git_sha": git_sha(),
            "options": self.options,
            "exit_code": self.exit_code,
            "regressions": self.regressions,
            "suites": [s.as_dict() for s in self.suites],
        }


# --- thresholds --------------------------------------------------------------------


def load_thresholds(path: Path, profile: str) -> dict[str, dict[str, Threshold]]:
    """`{config: {metric: Threshold}}` for `profile` (e.g. the embedding provider).

    Suite-level metrics live under the config key `"_suite"`. Missing file or
    profile → empty (the caller reports metrics as INFO, never PASS).
    """
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    section = raw.get(profile) or {}
    parsed: dict[str, dict[str, Threshold]] = {}
    for config, gates in section.items():
        if config.startswith("_comment") or not isinstance(gates, Mapping):
            continue
        parsed[config] = {
            metric: Threshold.parse(value)
            for metric, value in gates.items()
            if not metric.startswith("_")
        }
    return parsed


def apply_thresholds(
    metrics: Sequence[MetricResult], thresholds: Mapping[str, Mapping[str, Threshold]]
) -> list[MetricResult]:
    result = []
    for m in metrics:
        gates = thresholds.get(m.config or "_suite", {})
        result.append(m.with_threshold(gates.get(m.name)))
    return result


def missing_threshold_metrics(
    metrics: Sequence[MetricResult], thresholds: Mapping[str, Mapping[str, Threshold]]
) -> list[str]:
    """Threshold keys that no measured metric matched (a typo must not pass silently)."""
    measured = {(m.config or "_suite", m.name) for m in metrics}
    return [
        f"{config}/{name}"
        for config, gates in thresholds.items()
        for name in gates
        if (config, name) not in measured
    ]


# --- baselines ---------------------------------------------------------------------


def baseline_path(suite: str, profile: str) -> Path:
    return BASELINES_DIR / f"{suite}-{profile}.json"


def baseline_payload(result: SuiteResult) -> dict[str, Any]:
    return {
        "suite": result.suite,
        "category": result.category,
        "dataset_version": result.dataset_version,
        "provider": result.provider,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": git_sha(),
        "status": result.status.value,
        "counts": result.counts(),
        "metrics": {
            m.key: {
                "score": None if m.score is None else round(m.score, 4),
                "numerator": round(m.numerator, 6),
                "denominator": m.denominator,
                "direction": m.direction,
            }
            for m in result.metrics
        },
        "configs": result.configs,
        "cases": {c.id: c.status.value for c in result.cases},
    }


def _legacy_v1_metrics(raw: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Scores from a retrieval-v1 report (`app.evaluation.retrieval` format)."""
    metrics: dict[str, dict[str, Any]] = {}
    for strategy, block in (raw.get("results") or {}).items():
        for name, score in (block.get("overall") or {}).items():
            metrics[f"{strategy}/{name}"] = {"score": score, "direction": "higher"}
    return metrics


def load_baseline(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if "metrics" not in raw and "results" in raw:  # legacy retrieval-v1 report
        return {
            "suite": "retrieval-v1",
            "metrics": _legacy_v1_metrics(raw),
            "cases": {},
            "legacy": True,
        }
    return raw


def compare_baseline(
    result: SuiteResult, baseline: Mapping[str, Any] | None, *, source: str
) -> dict[str, Any]:
    """Per-metric deltas against the stored baseline; regressions are flagged."""
    if baseline is None:
        return {"source": source, "available": False, "regressions": [], "deltas": {}}
    stored: Mapping[str, Any] = baseline.get("metrics") or {}
    deltas: dict[str, dict[str, Any]] = {}
    regressions: list[str] = []
    for m in result.metrics:
        before = stored.get(m.key)
        if not before or before.get("score") is None or m.score is None:
            continue
        delta = round(m.score - float(before["score"]), 4)
        worse = (
            delta < -REGRESSION_TOLERANCE
            if m.direction == "higher"
            else delta > (REGRESSION_TOLERANCE)
        )
        deltas[m.key] = {"baseline": before["score"], "current": round(m.score, 4), "delta": delta}
        if worse:
            regressions.append(f"{m.key} {before['score']} → {m.score:.4f} (Δ {delta:+.4f})")
    stored_cases: Mapping[str, str] = baseline.get("cases") or {}
    for case in result.cases:
        if stored_cases.get(case.id) == "PASS" and case.status is Status.FAIL:
            regressions.append(f"case {case.id} PASS → FAIL")
    return {
        "source": source,
        "available": True,
        "legacy_format": bool(baseline.get("legacy")),
        "generated_at": baseline.get("generated_at"),
        "deltas": deltas,
        "regressions": regressions,
    }


# --- output ------------------------------------------------------------------------


def git_sha() -> str:
    env = os.environ.get("ORBIT_GIT_SHA")
    if env:
        return env
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - git from PATH
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


def _fmt(value: float | None) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "—"
    return f"{value:.3f}"


def format_metric(m: MetricResult) -> str:
    threshold = m.threshold.describe() if m.threshold else "no threshold"
    num = f"{m.numerator:g}" if float(m.numerator).is_integer() else f"{m.numerator:.3f}"
    return (
        f"  [{m.status:<7}] {m.key:<44} {_fmt(m.score):>6}  ({num}/{m.denominator})"
        f"  threshold {threshold}"
    )


def format_suite(result: SuiteResult, *, verbose: bool = False) -> str:
    counts = result.counts()
    lines = [
        f"== {result.suite} [{result.status.value}] dataset {result.dataset_version}"
        f" · {result.duration_ms} ms",
    ]
    if result.provider:
        lines.append("   provider: " + ", ".join(f"{k}={v}" for k, v in result.provider.items()))
    if result.blocked_reason:
        lines.append(f"   BLOCKED: {result.blocked_reason}")
    if result.skipped_reason:
        lines.append(f"   SKIPPED: {result.skipped_reason}")
    if result.cases:
        lines.append(
            f"   cases: total {counts['total']} · pass {counts['pass']} · fail {counts['fail']}"
            f" (mandatory {counts['mandatory_fail']}, advisory {counts['advisory_fail']})"
            f" · skipped {counts['skipped']} · blocked {counts['blocked']} · info {counts['info']}"
        )
    mandatory = result.failed_case_ids(mandatory_only=True)
    advisory = [c for c in result.cases if c.status is Status.FAIL and not c.gating_failure]
    if mandatory:
        lines.append("   FAILED (mandatory): " + ", ".join(mandatory))
    if advisory:
        lines.append("   failed (advisory / known gap): " + ", ".join(c.id for c in advisory))
    for metric in result.failed_metrics(mandatory_only=True):
        lines.append(f"   THRESHOLD FAILED: {metric.key} ({metric.status})")
    shown = [m for m in result.metrics if verbose or m.threshold is not None]
    if shown:
        lines.append("   metrics:")
        lines += [format_metric(m) for m in shown]
    hidden = len(result.metrics) - len(shown)
    if hidden:
        lines.append(f"   (+{hidden} informational metrics in the JSON results; --verbose)")
    if result.baseline is not None:
        if not result.baseline.get("available"):
            lines.append(f"   baseline: none at {result.baseline['source']}")
        elif result.baseline["regressions"]:
            lines.append("   REGRESSIONS vs baseline:")
            lines += [f"     - {r}" for r in result.baseline["regressions"]]
        else:
            lines.append(
                f"   baseline: no regressions vs {result.baseline['source']}"
                f" ({len(result.baseline['deltas'])} metrics compared)"
            )
    lines += [f"   note: {n}" for n in result.notes]
    return "\n".join(lines)


def format_report(report: RunReport, *, verbose: bool = False) -> str:
    lines = [format_suite(s, verbose=verbose) for s in report.suites]
    totals = Counter[str]()
    for s in report.suites:
        totals.update({k: v for k, v in s.counts().items()})
    summary = (
        f"TOTAL cases {totals['total']} · pass {totals['pass']} · fail {totals['fail']}"
        f" (mandatory {totals['mandatory_fail']}) · skipped {totals['skipped']}"
        f" · blocked {totals['blocked']} · suites "
        + ", ".join(f"{s.suite}={s.status.value}" for s in report.suites)
        + f" → exit {report.exit_code}"
    )
    return "\n\n".join([*lines, summary])


def resolved_gap_notes(cases: Iterable[CaseResult]) -> list[str]:
    return [
        f"known gap now passing — remove its known_gap entry to make it mandatory: {c.id}"
        for c in cases
        if c.known_gap and c.gap_resolved
    ]


def write_json(data: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=False, default=str) + "\n")


def merge_notes(*groups: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(n for group in groups for n in group))
