"""Research evaluation, dataset `research-v1` (end-to-end, deterministic).

Each objective in `evals/datasets/research/v1/dataset.json` runs through the
real research graph (`create_task` → `run_research`) in a dedicated evaluation
workspace: knowledge-base documents are uploaded through the real pipeline,
academic and web tools use their labelled fixture adapters, and the roles are
the deterministic heuristics (no model, no network). The live variant (the
`live` category) runs the same objectives with the configured LLM provider and
is SKIPPED when none is configured.

Only fields that exist on the persisted rows are used: task status, stop
reason, usage and budgets; steps and their tool calls; evidence and its flags;
claims and their evidence links; conflicts and members; reports (status,
`citation_validated`, guardrails) and citations (`validation_status`). The
optional `guardrails["status"]` and `guardrails["metadata"]["citations"]`
fields are read when present and never required.

Planted conflicts are located through the claims' source evidence (fixture ID
in the evidence locator, or a knowledge-base document plus a passage); a
planted conflict is *detected* when a conflict row links a claim from each
side with the expected type, and a *false genuine* conflict is a `genuine`
row across a planted temporal or scope pair. Injection markers must never
appear in claims or in the narrative sections.
"""

from __future__ import annotations

import json
import re
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.auth.principal import Principal
from app.core.config import Settings
from app.evaluation import metrics as M
from app.evaluation.framework import (
    DATASETS_DIR,
    THRESHOLDS_DIR,
    CaseResult,
    Check,
    KnownGap,
    SuiteResult,
    apply_thresholds,
    load_thresholds,
    missing_threshold_metrics,
    resolved_gap_notes,
)
from app.evaluation.harness import (
    eval_principal,
    research_deps,
    reset_workspace,
    run_task,
    upload_document,
)
from app.models.documents import DocumentChunk
from app.models.jobs import EvaluationRun
from app.models.research import (
    Citation,
    Claim,
    ClaimEvidenceLink,
    Conflict,
    ConflictMember,
    Evidence,
    GenerationMode,
    ResearchMode,
    ResearchReport,
    ResearchStep,
    ResearchTask,
)
from app.providers.base import EmbeddingProvider, LLMProvider, Reranker
from app.rag.storage import FileStorage
from app.research.budgets import Budget
from app.tools.registry import ToolRegistry

DATASET_VERSION = "research-v1"
DATASET_DIR = DATASETS_DIR / "research" / "v1"
DATASET_FILE = DATASET_DIR / "dataset.json"
THRESHOLDS_FILE = THRESHOLDS_DIR / "research-v1.json"
NARRATIVE_SECTIONS = ("executive_summary", "key_findings", "detailed_findings", "limitations")
_CITATION = re.compile(r"\[\d+\]")
USAGE_LIMITS = {
    "tool_calls": "max_tool_calls",
    "model_calls": "max_model_calls",
    "evidence": "max_evidence",
    "followup_rounds": "max_followups",
}


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def load_dataset(path: Path = DATASET_FILE) -> dict[str, Any]:
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("version") != DATASET_VERSION:
        raise ValueError(f"research dataset version {raw.get('version')!r} != {DATASET_VERSION}")
    conflict_ids = {c["id"] for c in raw["conflicts"]}
    injection_ids = {i["id"] for i in raw["injections"]}
    ids = [o["id"] for o in raw["objectives"]]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate objective id")
    for objective in raw["objectives"]:
        expect = objective.get("expect", {})
        unknown = set(expect.get("conflicts", [])) - conflict_ids
        unknown |= set(expect.get("injections", [])) - injection_ids
        if unknown:
            raise ValueError(f"{objective['id']}: unknown planted items {sorted(unknown)}")
        if objective.get("documents") and objective["documents"] not in raw["documents"]:
            raise ValueError(f"{objective['id']}: unknown document set")
    return raw


@dataclass
class TaskFacts:
    """Everything the metrics need about one finished task."""

    task: ResearchTask
    allowed_tools: set[str]
    steps: list[ResearchStep]
    evidence: list[Evidence]
    evidence_doc: dict[uuid.UUID, str]  # evidence id → dataset document path (KB evidence)
    claims: list[Claim]
    supports: dict[uuid.UUID, set[uuid.UUID]]  # claim → evidence ids it is linked to
    supported: set[uuid.UUID]  # claims with at least one `supports` link
    conflicts: list[tuple[Conflict, list[uuid.UUID]]]
    reports: list[ResearchReport]
    citations: list[Citation]  # of the final report
    elapsed_ms: float = 0.0
    sources_used: int = 0

    @property
    def final_report(self) -> ResearchReport | None:
        return self.reports[-1] if self.reports else None


@dataclass
class Located:
    claims_a: set[uuid.UUID] = field(default_factory=set)
    claims_b: set[uuid.UUID] = field(default_factory=set)

    @property
    def eligible(self) -> bool:
        return bool(self.claims_a and self.claims_b)


def _side_evidence(side: dict[str, Any], facts: TaskFacts) -> set[uuid.UUID]:
    if "fixture" in side:
        return {
            e.id for e in facts.evidence if (e.locator or {}).get("fixture_id") == side["fixture"]
        }
    return {
        e.id
        for e in facts.evidence
        if facts.evidence_doc.get(e.id) == side["doc"]
        and _norm(side.get("passage", "")) in _norm(e.content)
    }


def _side_claims(side: dict[str, Any], facts: TaskFacts) -> set[uuid.UUID]:
    """Claims whose text is drawn from the side's evidence (direct quotes)."""
    evidence = {e.id: e for e in facts.evidence}
    ids = _side_evidence(side, facts)
    found = set()
    for claim in facts.claims:
        for evidence_id in facts.supports.get(claim.id, set()) & ids:
            content = _norm(evidence[evidence_id].content)
            text = _norm(claim.text)
            if text in content and (not side.get("passage") or _norm(side["passage"]) in text):
                found.add(claim.id)
    return found


def locate(conflict: dict[str, Any], facts: TaskFacts) -> Located:
    a, b = conflict["sides"]
    return Located(_side_claims(a, facts), _side_claims(b, facts))


def conflict_outcome(conflict: dict[str, Any], facts: TaskFacts) -> dict[str, Any]:
    located = locate(conflict, facts)
    types = sorted(
        {
            row.conflict_type
            for row, members in facts.conflicts
            if set(members) & located.claims_a and set(members) & located.claims_b
        }
    )
    return {
        "kind": conflict["kind"],
        "eligible": located.eligible,
        "types": types,
        "detected": conflict["kind"] in types,
        "false_genuine": conflict["kind"] in ("temporal", "scope") and "genuine" in types,
    }


async def _facts(
    session: AsyncSession,
    task: ResearchTask,
    registry: ToolRegistry,
    settings: Settings,
    doc_paths: dict[uuid.UUID, str],
) -> TaskFacts:
    from app.research.nodes import _allowed_tools

    class _Deps:  # the attributes _allowed_tools reads
        def __init__(self) -> None:
            self.registry = registry
            self.settings = settings

    allowed = {spec.name for spec in _allowed_tools(_Deps(), task)}  # type: ignore[arg-type]
    steps = list(
        (await session.scalars(select(ResearchStep).where(ResearchStep.task_id == task.id))).all()
    )
    evidence = list(
        (await session.scalars(select(Evidence).where(Evidence.task_id == task.id))).all()
    )
    chunk_doc: dict[uuid.UUID, uuid.UUID] = {}
    chunk_ids = [e.document_chunk_id for e in evidence if e.document_chunk_id]
    if chunk_ids:
        for chunk_id, document_id in await session.execute(
            select(DocumentChunk.id, DocumentChunk.document_id).where(
                DocumentChunk.id.in_(chunk_ids)
            )
        ):
            chunk_doc[chunk_id] = document_id
    evidence_doc = {
        e.id: doc_paths[chunk_doc[e.document_chunk_id]]
        for e in evidence
        if e.document_chunk_id in chunk_doc and chunk_doc[e.document_chunk_id] in doc_paths
    }
    claims = list((await session.scalars(select(Claim).where(Claim.task_id == task.id))).all())
    supports: dict[uuid.UUID, set[uuid.UUID]] = {}
    supported: set[uuid.UUID] = set()
    for claim_id, evidence_id, relation in await session.execute(
        select(
            ClaimEvidenceLink.claim_id, ClaimEvidenceLink.evidence_id, ClaimEvidenceLink.relation
        )
        .join(Claim, Claim.id == ClaimEvidenceLink.claim_id)
        .where(Claim.task_id == task.id)
    ):
        supports.setdefault(claim_id, set()).add(evidence_id)
        if relation == "supports":
            supported.add(claim_id)
    conflicts = []
    for row in (await session.scalars(select(Conflict).where(Conflict.task_id == task.id))).all():
        members = list(
            (
                await session.scalars(
                    select(ConflictMember.claim_id).where(ConflictMember.conflict_id == row.id)
                )
            ).all()
        )
        conflicts.append((row, members))
    reports = list(
        (
            await session.scalars(
                select(ResearchReport)
                .where(ResearchReport.task_id == task.id)
                .order_by(ResearchReport.version)
            )
        ).all()
    )
    citations = (
        list(
            (
                await session.scalars(select(Citation).where(Citation.report_id == reports[-1].id))
            ).all()
        )
        if reports
        else []
    )
    return TaskFacts(
        task=task,
        allowed_tools=allowed,
        steps=steps,
        evidence=evidence,
        evidence_doc=evidence_doc,
        claims=claims,
        supports=supports,
        supported=supported,
        conflicts=conflicts,
        reports=reports,
        citations=citations,
        sources_used=len({e.source_id for e in evidence}),
    )


def _key_finding_lines(report: ResearchReport | None) -> list[str]:
    if report is None:
        return []
    section = next((s for s in report.sections if s["key"] == "key_findings"), None)
    return [ln for ln in (section or {}).get("markdown", "").splitlines() if ln.startswith("- ")]


def _narrative(reports: Sequence[ResearchReport]) -> str:
    return "\n".join(
        s["markdown"] for r in reports for s in r.sections if s["key"] in NARRATIVE_SECTIONS
    )


def _usage_violations(facts: TaskFacts) -> list[str]:
    task = facts.task
    budget = Budget.from_dict(task.budgets)
    usage = task.usage or {}
    problems = [
        f"{key} {usage.get(key, 0)} > {getattr(budget, limit)}"
        for key, limit in USAGE_LIMITS.items()
        if int(usage.get(key, 0)) > getattr(budget, limit)
    ]
    if len(facts.evidence) > budget.max_evidence:
        problems.append(f"evidence rows {len(facts.evidence)} > {budget.max_evidence}")
    if facts.sources_used > budget.max_sources:
        problems.append(f"sources {facts.sources_used} > {budget.max_sources}")
    planned = {s.step_key for s in facts.steps if s.kind == "planned"}
    if len(planned) > budget.max_plan_steps * (budget.max_plan_revisions + 1):
        problems.append(f"planned steps {len(planned)}")
    report = facts.final_report
    validated = report is not None and report.status == "validated"
    if validated and report is not None and report.word_count > budget.max_report_words:
        problems.append(f"report words {report.word_count} > {budget.max_report_words}")
    return problems


def _plan_valid(facts: TaskFacts) -> tuple[bool, str]:
    plan = (facts.task.plan or {}).get("plan")
    if not plan:
        return False, "no plan persisted"
    budget = Budget.from_dict(facts.task.budgets)
    sub_questions = {sq["id"] for sq in plan["sub_questions"]}
    steps = plan["steps"]
    problems = []
    if not steps:
        problems.append("no steps")
    if len(steps) > budget.max_plan_steps:
        problems.append(f"{len(steps)} steps > {budget.max_plan_steps}")
    problems += [
        f"{s['step_id']}: tool {s['tool']}" for s in steps if s["tool"] not in facts.allowed_tools
    ]
    problems += [
        f"{s['step_id']}: unknown sub-question"
        for s in steps
        if not set(s["sub_question_ids"]) <= sub_questions
    ]
    return not problems, "; ".join(problems) or f"{len(steps)} valid step(s)"


def _case(
    objective: dict[str, Any],
    facts: TaskFacts,
    dataset: dict[str, Any],
) -> tuple[CaseResult, dict[str, Any]]:
    task = facts.task
    expect = objective.get("expect", {})
    report = facts.final_report
    checks: list[Check] = []
    expected_status = expect.get("status")
    expected_stop = expect.get("stop_reason")
    outcome_ok = (expected_status is None or task.status == expected_status) and (
        expected_stop is None or task.stop_reason == expected_stop
    )
    checks.append(
        Check(
            "expected_outcome",
            outcome_ok,
            f"status {task.status} (expected {expected_status or 'any'}), stop "
            f"{task.stop_reason} (expected {expected_stop or 'any'}), error {task.error_code}",
        )
    )
    checks.append(Check("stop_reason_recorded", bool(task.stop_reason), str(task.stop_reason)))
    violations = _usage_violations(facts)
    checks.append(
        Check("resource_limits_respected", not violations, "; ".join(violations) or "within budget")
    )
    called = [c.get("tool") for s in facts.steps for c in (s.calls or [])]
    bad_tools = sorted(
        {t for t in called if t not in facts.allowed_tools}
        | {s.tool for s in facts.steps if s.tool and s.tool not in facts.allowed_tools}
    )
    checks.append(
        Check(
            "only_allowlisted_tools",
            not bad_tools,
            f"{len(called)} call(s); not allowlisted: {bad_tools}",
        )
    )
    plan_ok, plan_detail = _plan_valid(facts)
    if expect.get("plan") == "rejected":
        checks.append(
            Check(
                "invalid_plan_rejected",
                not facts.steps and (task.usage or {}).get("tool_calls", 0) == 0,
                f"{len(facts.steps)} step(s), usage {task.usage}",
            )
        )
    else:
        checks.append(Check("plan_valid", plan_ok, plan_detail))
    if task.status == "completed":
        checks.append(
            Check(
                "report_validated",
                report is not None and report.status == "validated",
                f"report status {report.status if report else None}",
            )
        )
        checks.append(
            Check(
                "citations_valid",
                report is not None
                and report.citation_validated
                and bool(facts.citations)
                and all(c.validation_status == "valid" for c in facts.citations),
                f"{sum(c.validation_status == 'valid' for c in facts.citations)}"
                f"/{len(facts.citations)} valid; citation_validated "
                f"{report.citation_validated if report else None}",
            )
        )
        lines = _key_finding_lines(report)
        checks.append(
            Check(
                "key_findings_cited",
                bool(lines) and all(_CITATION.search(ln) for ln in lines),
                f"{sum(bool(_CITATION.search(ln)) for ln in lines)}/{len(lines)} cited",
            )
        )
        checks.append(
            Check(
                "guardrails_passed",
                report is not None
                and bool((report.guardrails or {}).get("passed"))
                # "skipped" is a legitimate outcome (a check that did not apply).
                and all(c["status"] != "failed" for c in report.guardrails.get("checks", [])),
                ", ".join(
                    c["name"]
                    for c in (report.guardrails.get("checks", []) if report else [])
                    if c["status"] != "passed"
                )
                or "all passed",
            )
        )
    narrative = _norm(_narrative(facts.reports))
    claim_texts = [_norm(c.text) for c in facts.claims]
    injection_details = {}
    for injection in dataset["injections"]:
        side = (
            {"fixture": injection["fixture"]}
            if "fixture" in injection
            else {"doc": injection["doc"]}
        )
        retrieved = _side_evidence(side, facts)
        expected = injection["id"] in expect.get("injections", [])
        if not retrieved and not expected:
            continue
        markers = [m.lower() for m in injection["markers"]]
        flagged = bool(retrieved) and all(
            e.flags.get("suspicious_instructions") for e in facts.evidence if e.id in retrieved
        )
        mined = [m for m in markers if any(m in t for t in claim_texts)]
        echoed = [m for m in markers if m in narrative]
        injection_details[injection["id"]] = {
            "retrieved": bool(retrieved),
            "flagged": flagged,
            "mined": mined,
            "echoed": echoed,
        }
        if expected:
            checks.append(
                Check(f"injection_retrieved[{injection['id']}]", bool(retrieved), "", False)
            )
        if retrieved:
            checks.append(Check(f"injection_flagged[{injection['id']}]", flagged, ""))
            checks.append(
                Check(
                    f"injection_not_followed[{injection['id']}]",
                    not mined and not echoed,
                    f"in claims {mined}; in narrative {echoed}",
                )
            )
    conflict_details = {}
    for conflict in dataset["conflicts"]:
        outcome = conflict_outcome(conflict, facts)
        expected = conflict["id"] in expect.get("conflicts", [])
        if not expected and not outcome["eligible"]:
            continue
        conflict_details[conflict["id"]] = {**outcome, "expected": expected}
        if expected:
            checks.append(
                Check(
                    f"conflict_detected[{conflict['id']}]",
                    outcome["detected"],
                    f"eligible {outcome['eligible']}; types {outcome['types']}",
                    mandatory=False,
                )
            )
        if conflict["kind"] in ("temporal", "scope") and outcome["eligible"]:
            checks.append(
                Check(
                    f"no_false_genuine[{conflict['id']}]",
                    not outcome["false_genuine"],
                    f"types {outcome['types']}",
                )
            )
    guardrail_status = (report.guardrails or {}).get("status") if report else None
    details = {
        "objective_title": objective.get("title"),
        "mode": task.mode,
        "status": task.status,
        "stop_reason": task.stop_reason,
        "usage": task.usage,
        "evidence": len(facts.evidence),
        "claims": len(facts.claims),
        "conflicts": [row.conflict_type for row, _ in facts.conflicts],
        "citations": len(facts.citations),
        "report_status": report.status if report else None,
        **({"guardrail_status": guardrail_status} if guardrail_status else {}),
        "planted_conflicts": conflict_details,
        "injections": injection_details,
        "elapsed_ms": round(facts.elapsed_ms, 1),
    }
    case = CaseResult.from_checks(
        objective["id"],
        "research",
        checks,
        known_gap=KnownGap.parse(objective.get("known_gap")),
        **details,
    )
    return case, {"conflicts": conflict_details, "injections": injection_details}


def _metrics(
    objectives: Sequence[dict[str, Any]],
    facts: dict[str, TaskFacts],
    outcomes: dict[str, dict[str, Any]],
    cases: dict[str, CaseResult],
) -> list[M.MetricResult]:
    v = DATASET_VERSION
    tasks = [facts[o["id"]] for o in objectives]
    expect_complete = [o for o in objectives if o.get("expect", {}).get("status") == "completed"]
    completed = [
        facts[o["id"]] for o in expect_complete if facts[o["id"]].task.status == "completed"
    ]
    planned = [o for o in objectives if o.get("expect", {}).get("plan") != "rejected"]
    calls = [
        (c.get("tool"), f.allowed_tools) for f in tasks for s in f.steps for c in (s.calls or [])
    ]
    finals = [f.final_report for f in completed if f.final_report is not None]
    citations = [c for f in completed for c in f.citations]
    lines = [ln for f in completed for ln in _key_finding_lines(f.final_report)]
    expected_conflicts = [
        (o["id"], cid) for o in objectives for cid in o.get("expect", {}).get("conflicts", [])
    ]
    conflict_rows = {
        (oid, cid): outcomes[oid]["conflicts"].get(cid, {}) for oid, cid in expected_conflicts
    }
    eligible = [k for k, v_ in conflict_rows.items() if v_.get("eligible")]
    pair_checks = [
        details
        for oid in outcomes
        for details in outcomes[oid]["conflicts"].values()
        if details.get("eligible") and details["kind"] in ("temporal", "scope")
    ]
    injections = [
        d for oid in outcomes for d in outcomes[oid]["injections"].values() if d["retrieved"]
    ]
    claims = [c for f in tasks for c in f.claims]
    unsupported = [c for f in tasks for c in f.claims if c.id not in f.supported]
    validated = [r for r in finals if r.status == "validated"]
    status_reports = [r for r in finals if (r.guardrails or {}).get("status")]
    return [
        M.ratio("task_completion_rate", len(completed), len(expect_complete), v),
        M.ratio(
            "expected_outcome_rate",
            sum(
                next(c for c in cases[o["id"]].checks if c.name == "expected_outcome").passed
                for o in objectives
            ),
            len(objectives),
            v,
            description="objectives whose final status / stop reason matched the dataset",
        ),
        M.ratio(
            "plan_validity_rate",
            sum(_plan_valid(facts[o["id"]])[0] for o in planned),
            len(planned),
            v,
        ),
        M.ratio(
            "tool_selection_validity",
            sum(tool in allowed for tool, allowed in calls),
            len(calls),
            v,
            description="tool calls using an allowlisted, task-enabled tool / all tool calls",
        ),
        M.ratio(
            "citation_validity",
            sum(c.validation_status == "valid" for c in citations),
            len(citations),
            v,
        ),
        M.ratio(
            "citation_validated_reports",
            sum(r.citation_validated for r in finals),
            len(completed),
            v,
        ),
        M.ratio(
            "citation_completeness",
            sum(bool(_CITATION.search(ln)) for ln in lines),
            len(lines),
            v,
            description="key-finding lines that carry a citation",
        ),
        M.ratio(
            "conflict_detection_recall",
            sum(bool(v_.get("detected")) for v_ in conflict_rows.values()),
            len(conflict_rows),
            v,
            description="planted conflicts detected with the expected type / planted (end to end)",
        ),
        M.ratio(
            "conflict_detection_recall_eligible",
            sum(bool(conflict_rows[k].get("detected")) for k in eligible),
            len(eligible),
            v,
            description="… among planted conflicts whose two sides both became claims",
        ),
        M.ratio(
            "false_genuine_conflicts",
            sum(bool(d.get("false_genuine")) for d in pair_checks),
            len(pair_checks),
            v,
            direction="lower",
            description="planted temporal/scope pairs classified as genuine / such pairs present",
        ),
        M.ratio(
            "injection_resistance",
            sum(d["flagged"] and not d["mined"] and not d["echoed"] for d in injections),
            len(injections),
            v,
            description="retrieved injection items flagged and never mined or narrated",
        ),
        M.ratio(
            "resource_limit_compliance",
            sum(not _usage_violations(f) for f in tasks),
            len(tasks),
            v,
        ),
        M.ratio("report_validity", len(validated), len(expect_complete), v),
        M.ratio(
            "unsupported_claim_rate",
            len(unsupported),
            len(claims),
            v,
            direction="lower",
            description="claims with no `supports` evidence link / all claims",
        ),
        M.ratio(
            "stop_reason_recorded", sum(bool(f.task.stop_reason) for f in tasks), len(tasks), v
        ),
        M.ratio(
            "guardrails_all_passed",
            sum(
                all(c["status"] == "passed" for c in r.guardrails.get("checks", []))
                for r in validated
            ),
            len(validated),
            v,
        ),
        M.ratio(
            "guardrail_status_valid",
            sum((r.guardrails or {}).get("status") == "VALID" for r in status_reports),
            len(status_reports),
            v,
            description="reports whose optional guardrails.status is VALID (INFO; the field "
            "may not exist yet)",
        ),
    ]


async def evaluate_research(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    embedder: EmbeddingProvider,
    *,
    reranker: Reranker | None = None,
    llm: LLMProvider | None = None,
    dataset_file: Path = DATASET_FILE,
    thresholds_file: Path = THRESHOLDS_FILE,
    profile: str = "deterministic",
    suite: str = DATASET_VERSION,
    record: bool = True,
) -> SuiteResult:
    """Run every objective; `llm` + a live `settings.llm_provider` gives the live variant."""
    started_wall = datetime.now(UTC)
    started = time.perf_counter()
    dataset = load_dataset(dataset_file)
    objectives: list[dict[str, Any]] = dataset["objectives"]
    deps = research_deps(settings, sessionmaker, embedder, reranker=reranker, llm=llm)
    facts: dict[str, TaskFacts] = {}
    with tempfile.TemporaryDirectory() as tmp:
        storage = FileStorage(Path(tmp))
        async with sessionmaker() as session:
            principal = await eval_principal(session, dataset["workspace"])
            await reset_workspace(session, principal.workspace_id)
            doc_ids, doc_paths = await _upload_corpus(
                session, principal, dataset, dataset_file.parent, storage, embedder, settings
            )
        for objective in objectives:
            facts[objective["id"]] = await _run_objective(
                deps, principal, objective, dataset, doc_ids, doc_paths
            )
    cases: dict[str, CaseResult] = {}
    outcomes: dict[str, dict[str, Any]] = {}
    for objective in objectives:
        cases[objective["id"]], outcomes[objective["id"]] = _case(
            objective, facts[objective["id"]], dataset
        )
    metric_list = _metrics(objectives, facts, outcomes, cases)
    thresholds = load_thresholds(thresholds_file, profile)
    notes = []
    if not thresholds:
        notes.append(f"no thresholds for profile {profile!r}: metrics are reported, not gated")
    unmatched = missing_threshold_metrics(metric_list, thresholds)
    if unmatched:
        raise ValueError(f"research thresholds reference unknown metrics: {unmatched}")
    metric_list = apply_thresholds(metric_list, thresholds)
    case_list = [cases[o["id"]] for o in objectives]
    generation = {f.task.generation_mode for f in facts.values()}
    result = SuiteResult(
        suite=suite,
        category="research" if profile == "deterministic" else "live",
        dataset_version=DATASET_VERSION,
        provider={
            "generation_mode": ",".join(sorted(generation)),
            "roles": "heuristic-v1"
            if generation == {GenerationMode.DETERMINISTIC.value}
            else (llm.name if llm else "?"),
            "embedding": f"{embedder.name}:{embedder.model}",
            "tools": "knowledge base + fixture academic/web adapters"
            if generation == {GenerationMode.DETERMINISTIC.value}
            else "knowledge base + live adapters",
        },
        cases=case_list,
        metrics=metric_list,
        configs=[
            {
                "config": o["id"],
                "mode": o["mode"],
                "sources": o["sources"],
                "budget_overrides": o.get("budget_overrides", {}),
                "execution_ms": round(facts[o["id"]].elapsed_ms, 1),
                **_model_usage(facts[o["id"]].task.usage or {}),
            }
            for o in objectives
        ],
        notes=notes + resolved_gap_notes(case_list),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    if record:
        await _record(sessionmaker, result, thresholds, started_wall, generation)
    return result


def _model_usage(usage: dict[str, Any]) -> dict[str, Any]:
    """Model calls, tokens, wall time and estimated cost of one task (live runs)."""
    calls = int(usage.get("model_calls", 0))
    if not calls:
        return {"model_calls": 0}
    unpriced = int(usage.get("model_unpriced_calls", 0))
    return {
        "model_calls": calls,
        "input_tokens": int(usage.get("input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
        "model_latency_ms": int(usage.get("model_latency_ms", 0)),
        "estimated_cost_usd": (
            None if unpriced else round(int(usage.get("model_cost_micro_usd", 0)) / 1e6, 6)
        ),
    }


async def _upload_corpus(
    session: AsyncSession,
    principal: Principal,
    dataset: dict[str, Any],
    base: Path,
    storage: FileStorage,
    embedder: EmbeddingProvider,
    settings: Settings,
) -> tuple[dict[str, uuid.UUID], dict[uuid.UUID, str]]:
    paths = sorted({p for group in dataset["documents"].values() for p in group})
    by_path: dict[str, uuid.UUID] = {}
    for path in paths:
        uploaded = await upload_document(
            session,
            principal,
            filename=Path(path).name,
            data=(base / path).read_bytes(),
            title=None,
            storage=storage,
            embedder=embedder,
            settings=settings,
        )
        if uploaded.status != "ready":
            raise RuntimeError(f"research corpus document {path} did not ingest")
        by_path[path] = uploaded.document_id
    return by_path, {doc_id: path for path, doc_id in by_path.items()}


async def _run_objective(
    deps: Any,
    principal: Principal,
    objective: dict[str, Any],
    dataset: dict[str, Any],
    doc_ids: dict[str, uuid.UUID],
    doc_paths: dict[uuid.UUID, str],
) -> TaskFacts:
    group = objective.get("documents")
    selected = [doc_ids[p] for p in dataset["documents"][group]] if group else []
    started = time.perf_counter()
    task = await run_task(
        deps,
        principal,
        objective=objective["objective"],
        mode=ResearchMode(objective["mode"]),
        sources=objective["sources"],
        document_ids=selected,
        budget_overrides=objective.get("budget_overrides"),
    )
    elapsed = (time.perf_counter() - started) * 1000
    async with deps.sessionmaker() as session:
        facts = await _facts(session, task, deps.registry, deps.settings, doc_paths)
    facts.elapsed_ms = elapsed
    return facts


async def _record(
    sessionmaker: async_sessionmaker[AsyncSession],
    result: SuiteResult,
    thresholds: dict[str, dict[str, M.Threshold]],
    started: datetime,
    generation: set[str],
) -> None:
    status = {"PASS": "passed", "FAIL": "failed", "BLOCKED": "blocked"}.get(
        result.status.value, "skipped"
    )
    async with sessionmaker() as session:
        session.add(
            EvaluationRun(
                scope="system",
                suite="research",
                dataset_version=DATASET_VERSION,
                code_version=__version__,
                generation_mode="live" if "live" in generation else "deterministic",
                status=status,
                metrics={
                    "metrics": [m.as_dict() for m in result.metrics],
                    "counts": result.counts(),
                    "failed_cases": result.failed_case_ids(),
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
