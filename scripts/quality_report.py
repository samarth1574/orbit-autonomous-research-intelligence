#!/usr/bin/env python3
"""Run every quality gate and write release/final-quality-report.json.

Each entry records the exact command, its exit code, duration and the summary
line parsed from its own output; nothing is inferred or hand-written. Optional
gates whose prerequisites are missing are recorded as "skipped" with the
reason, never as passed. Output is scrubbed of anything that looks like a
credential before it is written.

Usage (from the repository root, with the dev database running):

    eval "$(scripts/dev-postgres.sh env)"
    python3 scripts/quality_report.py            # writes release/final-quality-report.json
    python3 scripts/quality_report.py --e2e      # also run the Playwright suite via scripts/e2e-stack.sh
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
OUT = ROOT / "release" / "final-quality-report.json"
TAIL = 25  # lines of output kept per gate (scrubbed)

_SECRET = re.compile(
    r"(postgres(?:ql)?(?:\+\w+)?://[^\s]+|sk-[A-Za-z0-9_-]{16,}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"
    r"|(?i:(?:password|secret|token|api[_-]?key)\s*[=:]\s*\S+))"
)


def scrub(text: str) -> str:
    return _SECRET.sub("[REDACTED]", text)


def uv() -> str:
    found = shutil.which("uv") or os.environ.get("UV_BIN")
    if not found:
        sys.exit("uv not found: put it on PATH or set UV_BIN")
    return found


def run(name: str, command: list[str], cwd: Path, parse: str | None = None) -> dict[str, Any]:
    started = time.monotonic()
    proc = subprocess.run(  # noqa: S603 - fixed argument lists, no shell
        command, cwd=cwd, capture_output=True, text=True, env=os.environ.copy(), check=False
    )
    output = scrub(proc.stdout + proc.stderr)
    entry: dict[str, Any] = {
        "name": name,
        "command": " ".join(command),
        "cwd": str(cwd.relative_to(ROOT)),
        "exit_code": proc.returncode,
        "status": "passed" if proc.returncode == 0 else "failed",
        "duration_seconds": round(time.monotonic() - started, 1),
        "output_tail": output.strip().splitlines()[-TAIL:],
    }
    if parse == "pytest":
        entry["summary"] = _pytest_summary(output)
    elif parse == "vitest":
        entry["summary"] = _vitest_summary(output)
    print(f"[{entry['status']:>7}] {name} ({entry['duration_seconds']}s)", file=sys.stderr)
    return entry


def skipped(name: str, reason: str) -> dict[str, Any]:
    print(f"[skipped] {name}: {reason}", file=sys.stderr)
    return {"name": name, "status": "skipped", "reason": reason}


def _pytest_summary(output: str) -> dict[str, int]:
    line = next(
        (ln for ln in reversed(output.splitlines()) if re.search(r"\d+ (passed|failed)", ln)), ""
    )
    return {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|skipped|errors?|deselected)", line)}


def _vitest_summary(output: str) -> dict[str, int]:
    tests = next((ln for ln in output.splitlines() if ln.strip().startswith("Tests")), "")
    return {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|skipped)", tests)}


def git(*args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False  # noqa: S607
    ).stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--e2e", action="store_true", help="also run the Playwright suite")
    args = parser.parse_args()
    py = uv()
    db = bool(os.environ.get("ORBIT_TEST_DATABASE_URL"))
    gates: list[dict[str, Any]] = [
        run("secrets scan", ["bash", "scripts/scan-secrets.sh"], ROOT),
        run("backend lint (ruff)", [py, "run", "--frozen", "ruff", "check", "."], BACKEND),
        run("backend format (ruff)", [py, "run", "--frozen", "ruff", "format", "--check", "."], BACKEND),
        run("backend types (mypy strict)", [py, "run", "--frozen", "mypy"], BACKEND),
        run(
            "backend tests incl. PostgreSQL (pytest)",
            [py, "run", "--frozen", "pytest", "-q", "-rs"],
            BACKEND,
            parse="pytest",
        )
        if db
        else skipped("backend tests incl. PostgreSQL (pytest)", "ORBIT_TEST_DATABASE_URL not set"),
    ]
    if db:
        db_only = run(
            "PostgreSQL integration tests not skipped",
            [py, "run", "--frozen", "pytest", "-q", "-m", "db", "-rs"],
            BACKEND,
            parse="pytest",
        )
        if db_only["summary"].get("skipped"):
            db_only["status"] = "failed"
        gates.append(db_only)
    evals = BACKEND / "evals" / "__main__.py"
    gates.append(
        run("evaluation suites (python -m evals run)", [py, "run", "--frozen", "python", "-m", "evals", "run"], BACKEND)
        if evals.exists() and db
        else skipped("evaluation suites (python -m evals run)", "evals CLI or database not available")
    )
    pnpm = shutil.which("pnpm")
    if pnpm:
        gates += [
            run("frontend types (tsc)", [pnpm, "typecheck"], FRONTEND),
            run("frontend lint (eslint)", [pnpm, "lint"], FRONTEND),
            run("frontend tests (vitest)", [pnpm, "test"], FRONTEND, parse="vitest"),
            run("frontend build (vite)", [pnpm, "build"], FRONTEND),
        ]
        # The E2E script builds the web app with its own settings, starts API + worker
        # + web, runs Playwright and stops everything; it runs after the plain frontend
        # build so neither overwrites the other's `dist/`.
        gates.append(
            run(
                "browser E2E (playwright, scripts/e2e-stack.sh run)",
                ["bash", "scripts/e2e-stack.sh", "run"],
                ROOT,
            )
            if args.e2e
            else skipped("browser E2E (playwright)", "not requested (--e2e) in this run")
        )
    else:
        gates.append(skipped("frontend gates", "pnpm not found"))
    gates.append(
        run("docker compose config", ["docker", "compose", "config", "--quiet"], ROOT)
        if shutil.which("docker")
        else skipped("containers", "docker is not installed on this machine; containers are built in CI")
    )
    for name, reason in (
        ("live LLM research", "no provider API key configured"),
        ("live Clerk sign-in", "no Clerk instance configured"),
        ("live Brave search", "no Brave API key configured"),
        ("production deployment", "no hosting credentials"),
    ):
        gates.append({"name": name, "status": "blocked", "reason": reason})

    mandatory = [g for g in gates if g["status"] in ("passed", "failed")]
    report = {
        "schema_version": "orbit-quality-report-v1",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "git": {"commit": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
                "dirty": bool(git("status", "--porcelain"))},
        "environment": {"python": sys.version.split()[0], "platform": sys.platform},
        "result": "passed" if all(g["status"] == "passed" for g in mandatory) else "failed",
        "counts": {s: sum(g["status"] == s for g in gates) for s in ("passed", "failed", "skipped", "blocked")},
        "gates": gates,
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {report['result']} {report['counts']}", file=sys.stderr)
    return 0 if report["result"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
