"""Read models and commands for the research API. Every function is scoped;
foreign and unknown IDs raise the same `404 not_found`."""

from __future__ import annotations

import json
import uuid
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import WorkspaceScope
from app.core.config import LLMProviderKind, Settings
from app.core.errors import AppError, ErrorCode
from app.db.pagination import encode_cursor, paginate
from app.models.documents import Source
from app.models.jobs import EvaluationRun, Job, JobStatus
from app.models.research import (
    Citation,
    Claim,
    ClaimEvidenceLink,
    Conflict,
    ConflictMember,
    Evidence,
    ProvenanceEdge,
    ProvenanceNode,
    ResearchReport,
    ResearchStep,
    ResearchTask,
    TaskStatus,
    Verification,
)
from app.research.events import emit
from app.research.reporting import quality_summary
from app.schemas import research as S

TERMINAL = {TaskStatus.COMPLETED.value, TaskStatus.FAILED.value, TaskStatus.CANCELLED.value}
SAFE_ERRORS = {
    "plan_invalid": "No executable research plan could be produced.",
    "provider_unavailable": "The model provider was unavailable.",
    "model_budget_exhausted": "The model-call budget was exhausted.",
    "runtime_exceeded": "The runtime budget was exhausted.",
    "guardrail_failed": "The report failed its guardrail checks.",
    "worker_lost": "The research worker stopped unexpectedly.",
    "input_rejected": "The objective was rejected.",
    "no_report": "No report was produced.",
}


# Stable termination codes (brief Part 4.7) for every stop reason the graph records.
_TERMINATION_CODES = {
    "completion_criteria_met": "COMPLETION_CRITERIA_MET",
    "no_new_evidence": "NO_NEW_EVIDENCE",
    "budget_exhausted:max_tool_calls": "TOOL_LIMIT",
    "budget_exhausted:max_model_calls": "MODEL_CALL_LIMIT",
    "budget_exhausted:max_sources": "SOURCE_LIMIT",
    "budget_exhausted:max_evidence": "EVIDENCE_LIMIT",
    "budget_exhausted:max_followups": "FOLLOWUP_LIMIT",
    "runtime_exceeded": "RUNTIME_LIMIT",
    "plan_invalid": "PLAN_INVALID",
    "guardrail_failed": "GUARDRAIL_BLOCKED",
    "cancelled": "CANCELLED",
    "provider_unavailable": "PROVIDER_UNAVAILABLE",
    "input_rejected": "INPUT_REJECTED",
    "worker_lost": "WORKER_LOST",
    "internal_error": "INTERNAL_ERROR",
}


def termination(task: ResearchTask) -> S.Termination | None:
    reason = task.stop_reason or (task.error_code if task.status == "failed" else None)
    if reason is None:
        return None
    code = _TERMINATION_CODES.get(reason, "UNKNOWN")
    if code == "GUARDRAIL_BLOCKED" and task.budgets and _report_too_long(task):
        code = "REPORT_LIMIT"
    limit = reason.split(":", 1)[1] if reason.startswith("budget_exhausted:") else None
    if code == "RUNTIME_LIMIT":
        limit = "max_runtime_seconds"
    elif code == "REPORT_LIMIT":
        limit = "max_report_words"
    terminal = task.status in ("completed", "failed", "cancelled")
    return S.Termination(code=code, stop_reason=reason, limit=limit, terminal=terminal)


def _report_too_long(task: ResearchTask) -> bool:
    failed = (task.metrics or {}).get("guardrails_failed") or []
    return "length" in failed


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404)


def _conflict(issue: str, message: str) -> AppError:
    return AppError(ErrorCode.CONFLICT, 409, message, [{"field": "", "issue": issue}])


async def get_task(
    session: AsyncSession, scope: WorkspaceScope, task_id: uuid.UUID
) -> ResearchTask:
    task = await session.scalar(
        select(ResearchTask).where(
            ResearchTask.workspace_id == scope.workspace_id, ResearchTask.id == task_id
        )
    )
    if task is None:
        raise _not_found()
    return task


async def _live_counts(session: AsyncSession, task: ResearchTask) -> S.TaskCounts:
    if task.status in TERMINAL and task.metrics and "counts" in task.metrics:
        return S.TaskCounts(**task.metrics["counts"])

    async def count(stmt: Any) -> int:
        return int(await session.scalar(stmt) or 0)

    return S.TaskCounts(
        sources=await count(
            select(func.count(func.distinct(Evidence.source_id))).where(Evidence.task_id == task.id)
        ),
        evidence=await count(
            select(func.count()).select_from(Evidence).where(Evidence.task_id == task.id)
        ),
        claims=await count(select(func.count()).select_from(Claim).where(Claim.task_id == task.id)),
        verified_claims=await count(
            select(func.count())
            .select_from(Claim)
            .where(Claim.task_id == task.id, Claim.verification_status == "verified")
        ),
        conflicts=await count(
            select(func.count()).select_from(Conflict).where(Conflict.task_id == task.id)
        ),
    )


async def summary(session: AsyncSession, task: ResearchTask) -> S.TaskSummary:
    # model_validate checks the CHECK-constrained text columns at runtime.
    return S.TaskSummary.model_validate(
        {
            "id": task.id,
            "title": task.title,
            "objective": task.objective,
            "mode": task.mode,
            "status": task.status,
            "phase": task.phase if task.status in ("running", "cancelling") else None,
            "generation_mode": task.generation_mode,
            "stop_reason": task.stop_reason,
            "counts": await _live_counts(session, task),
            "created_at": task.created_at,
            "started_at": task.started_at,
            "completed_at": task.completed_at,
        }
    )


async def list_tasks(
    session: AsyncSession,
    scope: WorkspaceScope,
    *,
    statuses: list[str],
    modes: list[str],
    query: str | None,
    created_after: datetime | None,
    created_before: datetime | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[S.TaskSummary], str | None]:
    stmt = select(ResearchTask).where(ResearchTask.workspace_id == scope.workspace_id)
    if statuses:
        stmt = stmt.where(ResearchTask.status.in_(statuses))
    if modes:
        stmt = stmt.where(ResearchTask.mode.in_(modes))
    if query:
        stmt = stmt.where(
            ResearchTask.objective_tsv.op("@@")(func.websearch_to_tsquery("english", query))
        )
    if created_after:
        stmt = stmt.where(ResearchTask.created_at >= created_after)
    if created_before:
        stmt = stmt.where(ResearchTask.created_at < created_before)
    rows = list(
        (
            await session.scalars(
                paginate(stmt, ResearchTask.created_at, ResearchTask.id, cursor, limit)
            )
        ).all()
    )
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor(rows[-1].created_at, rows[-1].id)
    return [await summary(session, t) for t in rows], next_cursor


async def detail(session: AsyncSession, task: ResearchTask) -> S.TaskDetail:
    base = await summary(session, task)
    steps = (
        await session.scalars(
            select(ResearchStep)
            .where(ResearchStep.task_id == task.id)
            .order_by(ResearchStep.ordinal)
        )
    ).all()
    plan = None
    if task.plan:
        raw = task.plan["plan"]
        plan = S.PlanView(
            version=task.plan["version"],
            title=raw["title"],
            sub_questions=[S.PlanSubQuestion(**sq) for sq in raw["sub_questions"]],
            completion_criteria=raw.get("completion_criteria", []),
            required_source_categories=raw.get("required_source_categories", []),
        )
    gaps = [
        S.GapView(**{k: g.get(k) for k in S.GapView.model_fields})
        for g in (task.analysis or {}).get("gaps", [])
    ]
    analysis = {
        k: v for k, v in (task.analysis or {}).items() if k in ("objective", "coverage", "stopping")
    }
    error = (
        S.SafeError(
            code=task.error_code, message=SAFE_ERRORS.get(task.error_code, "Research failed.")
        )
        if task.error_code
        else None
    )
    return S.TaskDetail(
        **base.model_dump(),
        termination=termination(task),
        budgets=task.budgets,
        budget_usage=task.usage or {},
        options=task.options,
        plan=plan,
        steps=[S.StepView.model_validate(s, from_attributes=True) for s in steps],
        gaps=gaps,
        analysis=analysis or None,
        last_event_seq=task.event_seq,
        error=error,
    )


def _source_view(src: Source) -> S.SourceView:
    return S.SourceView(
        id=src.id,
        kind=src.kind,
        title=src.title,
        url=src.url,
        publisher=src.publisher,
        published_at=src.published_at,
        availability=src.availability,
        quality=src.quality,
    )


def _evidence_item(ev: Evidence, src: Source) -> S.EvidenceItem:
    return S.EvidenceItem(
        id=ev.id,
        label=ev.label,
        evidence_type=ev.evidence_type,
        content=ev.content,
        locator=ev.locator,
        retrieved_at=ev.retrieved_at,
        step_id=ev.step_id,
        flags=ev.flags,
        source=_source_view(src),
    )


def _evidence_join() -> Any:
    return and_(Source.workspace_id == Evidence.workspace_id, Source.id == Evidence.source_id)


async def evidence_page(
    session: AsyncSession, task: ResearchTask, limit: int, cursor: str | None
) -> S.EvidencePage:
    stmt = (
        select(Evidence, Source).join(Source, _evidence_join()).where(Evidence.task_id == task.id)
    )
    rows = list(
        (
            await session.execute(paginate(stmt, Evidence.retrieved_at, Evidence.id, cursor, limit))
        ).all()
    )
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor(rows[-1][0].retrieved_at, rows[-1][0].id)
    return S.EvidencePage(items=[_evidence_item(e, s) for e, s in rows], next_cursor=next_cursor)


async def evidence_item(
    session: AsyncSession, task: ResearchTask, evidence_id: uuid.UUID
) -> S.EvidenceItem:
    row = (
        await session.execute(
            select(Evidence, Source)
            .join(Source, _evidence_join())
            .where(
                Evidence.task_id == task.id,
                Evidence.workspace_id == task.workspace_id,
                Evidence.id == evidence_id,
            )
        )
    ).first()
    if row is None:
        raise _not_found()
    return _evidence_item(row[0], row[1])


async def claims_page(
    session: AsyncSession, task: ResearchTask, limit: int, cursor: str | None
) -> S.ClaimPage:
    rows = list(
        (
            await session.scalars(
                paginate(
                    select(Claim).where(Claim.task_id == task.id),
                    Claim.created_at,
                    Claim.id,
                    cursor,
                    limit,
                )
            )
        ).all()
    )
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor(rows[-1].created_at, rows[-1].id)
    counts = (
        dict(
            (
                await session.execute(
                    select(ClaimEvidenceLink.claim_id, func.count())
                    .where(ClaimEvidenceLink.claim_id.in_([c.id for c in rows]))
                    .group_by(ClaimEvidenceLink.claim_id)
                )
            ).all()
        )
        if rows
        else {}
    )
    return S.ClaimPage(
        items=[_claim_summary(c, counts.get(c.id, 0)) for c in rows], next_cursor=next_cursor
    )


def _claim_summary(claim: Claim, evidence_count: int) -> S.ClaimSummary:
    return S.ClaimSummary.model_validate(
        {
            "id": claim.id,
            "text": claim.text,
            "claim_type": claim.claim_type,
            "importance": claim.importance,
            "verification_status": claim.verification_status,
            "confidence": claim.confidence,
            "sub_question_ids": claim.sub_question_ids,
            "evidence_count": evidence_count,
        }
    )


async def claim_detail(
    session: AsyncSession, task: ResearchTask, claim_id: uuid.UUID
) -> S.ClaimDetail:
    claim = await session.scalar(
        select(Claim).where(
            Claim.task_id == task.id, Claim.id == claim_id, Claim.workspace_id == task.workspace_id
        )
    )
    if claim is None:
        raise _not_found()
    links = (
        await session.execute(
            select(ClaimEvidenceLink, Evidence, Source)
            .join(Evidence, Evidence.id == ClaimEvidenceLink.evidence_id)
            .join(Source, _evidence_join())
            .where(ClaimEvidenceLink.claim_id == claim.id)
        )
    ).all()
    verifications = (
        await session.scalars(
            select(Verification)
            .where(Verification.claim_id == claim.id)
            .order_by(Verification.created_at.desc())
        )
    ).all()
    conflicts = (
        await session.scalars(
            select(Conflict)
            .join(ConflictMember, ConflictMember.conflict_id == Conflict.id)
            .where(ConflictMember.claim_id == claim.id)
        )
    ).all()
    report = await _latest_report(session, task)
    labels: list[int] = []
    if report is not None:
        evidence_ids = [ev.id for _, ev, _ in links]
        labels = (
            sorted(
                (
                    await session.scalars(
                        select(Citation.label).where(
                            Citation.report_id == report.id, Citation.evidence_id.in_(evidence_ids)
                        )
                    )
                ).all()
            )
            if evidence_ids
            else []
        )
    path = await _provenance_path(session, task, claim.id)
    return S.ClaimDetail(
        **_claim_summary(claim, len(links)).model_dump(),
        scope=claim.scope,
        quantity=claim.quantity,
        evidence=[
            S.ClaimEvidence(
                relation=link.relation,
                strength=float(link.strength) if link.strength is not None else None,
                rationale=link.rationale,
                quote=link.quote,
                evidence=_evidence_item(ev, src),
            )
            for link, ev, src in links
        ],
        verifications=[
            S.VerificationView(
                status=v.status,
                method=v.method,
                generation_mode=v.generation_mode,
                rationale=v.rationale,
                created_at=v.created_at,
            )
            for v in verifications
        ],
        conflicts=[
            S.ConflictRef(
                id=c.id, conflict_type=c.conflict_type, resolution=c.resolution, summary=c.summary
            )
            for c in conflicts
        ],
        citation_labels=labels,
        provenance_path=path,
        report_section_keys=sorted(
            {
                section["key"]
                for section in (report.sections if report is not None else [])
                for ref in section.get("claim_refs", [])
                if ref.get("claim_id") == str(claim.id)
            }
        ),
    )


async def _provenance_path(
    session: AsyncSession, task: ResearchTask, claim_id: uuid.UUID
) -> list[uuid.UUID]:
    """Node IDs from the objective down to the claim.

    Path: objective → step → source → evidence → claim.
    """
    nodes = {
        n.id: n
        for n in (
            await session.scalars(select(ProvenanceNode).where(ProvenanceNode.task_id == task.id))
        ).all()
    }
    target = next(
        (n.id for n in nodes.values() if n.kind == "claim" and n.ref_id == claim_id), None
    )
    if target is None:
        return []
    parents: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for edge in (
        await session.scalars(select(ProvenanceEdge).where(ProvenanceEdge.task_id == task.id))
    ).all():
        parents[edge.to_node_id].append(edge.from_node_id)
    path, current, seen = [target], target, {target}
    order = ["evidence", "source", "plan_step", "objective"]
    for kind in order:
        nxt = next((p for p in parents[current] if nodes[p].kind == kind and p not in seen), None)
        if nxt is None:
            break
        path.append(nxt)
        seen.add(nxt)
        current = nxt
    return list(reversed(path))


async def conflicts(session: AsyncSession, task: ResearchTask) -> S.ConflictList:
    rows = (
        await session.scalars(
            select(Conflict).where(Conflict.task_id == task.id).order_by(Conflict.created_at)
        )
    ).all()
    members: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for conflict_id, claim_id in (
        await session.execute(
            select(ConflictMember.conflict_id, ConflictMember.claim_id).where(
                ConflictMember.conflict_id.in_([c.id for c in rows])
            )
        )
    ).all():
        members[conflict_id].append(claim_id)
    return S.ConflictList(
        items=[
            S.ConflictView(
                id=c.id,
                conflict_type=c.conflict_type,
                resolution=c.resolution,
                severity=c.severity,
                summary=c.summary,
                analysis=c.analysis,
                claim_ids=members[c.id],
            )
            for c in rows
        ]
    )


async def _latest_report(session: AsyncSession, task: ResearchTask) -> ResearchReport | None:
    return await session.scalar(
        select(ResearchReport)
        .where(ResearchReport.task_id == task.id)
        .order_by(ResearchReport.version.desc())
        .limit(1)
    )


async def report_view(session: AsyncSession, task: ResearchTask) -> S.ReportView:
    report = await _latest_report(session, task)
    if report is None:
        raise _conflict("report_not_ready", "The report is not ready yet.")
    citations = (
        await session.execute(
            select(Citation, Source)
            .join(
                Source,
                and_(Source.workspace_id == Citation.workspace_id, Source.id == Citation.source_id),
            )
            .where(Citation.report_id == report.id)
            .order_by(Citation.label)
        )
    ).all()
    return S.ReportView.model_validate(
        {
            "id": report.id,
            "version": report.version,
            "status": report.status,
            "title": report.title,
            "sections": report.sections,
            "citations": [
                {
                    "label": c.label,
                    "evidence_id": c.evidence_id,
                    "section_key": (c.section_keys or [None])[0],
                    "section_keys": c.section_keys,
                    "validation_status": c.validation_status,
                    "source": _source_view(src),
                }
                for c, src in citations
            ],
            "citation_validated": report.citation_validated,
            "guardrails": report.guardrails or {"passed": False, "checks": []},
            "reproducibility": report.reproducibility,
            "generation_mode": report.generation_mode,
            "word_count": report.word_count,
            "created_at": report.created_at,
        }
    )


async def quality(session: AsyncSession, task: ResearchTask) -> dict[str, Any]:
    if task.status in TERMINAL and task.metrics:
        return task.metrics
    return await quality_summary(session, task, final=False)


async def provenance(
    session: AsyncSession, task: ResearchTask, focus: str | None, depth: int
) -> S.ProvenanceGraph:
    nodes = {
        n.id: n
        for n in (
            await session.scalars(select(ProvenanceNode).where(ProvenanceNode.task_id == task.id))
        ).all()
    }
    edges = (
        await session.scalars(select(ProvenanceEdge).where(ProvenanceEdge.task_id == task.id))
    ).all()
    keep = set(nodes)
    if focus:
        kind, _, ref = focus.partition(":")
        start = next(
            (
                n.id
                for n in nodes.values()
                if n.kind == kind and (n.ref_key == ref or str(n.ref_id) == ref)
            ),
            None,
        )
        if start is None:
            raise _not_found()
        neighbours: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        for e in edges:
            neighbours[e.from_node_id].add(e.to_node_id)
            neighbours[e.to_node_id].add(e.from_node_id)
        keep, frontier = {start}, {start}
        for _ in range(depth):
            frontier = {n for f in frontier for n in neighbours[f]} - keep
            keep |= frontier
    truncated = len(keep) > 500
    keep = set(sorted(keep, key=str)[:500])
    return S.ProvenanceGraph(
        nodes=[
            S.ProvenanceNodeView(
                id=n.id,
                kind=n.kind,
                ref_id=n.ref_id,
                ref_key=n.ref_key,
                label=n.label,
                attributes=n.attributes,
            )
            for n in nodes.values()
            if n.id in keep
        ],
        edges=[
            S.ProvenanceEdgeView(id=e.id, from_=e.from_node_id, to=e.to_node_id, kind=e.kind)
            for e in edges
            if e.from_node_id in keep and e.to_node_id in keep
        ],
        truncated=truncated,
    )


async def cancel(session: AsyncSession, task: ResearchTask) -> ResearchTask:
    # Lock the row and re-read it: a status committed after the request loaded the
    # task (e.g. by `complete()`) must not be overwritten with `cancelling`.
    locked = await session.get(ResearchTask, task.id, with_for_update=True, populate_existing=True)
    if locked is None or locked.workspace_id != task.workspace_id:
        raise _not_found()
    task = locked
    if task.status in TERMINAL:
        raise _conflict("task_not_cancellable", "This task has already finished.")
    if task.status == TaskStatus.CANCELLING.value:
        return task
    task.cancel_requested_at = datetime.now(UTC)
    if task.status == TaskStatus.QUEUED.value:
        task.status, task.stop_reason, task.completed_at = (
            TaskStatus.CANCELLED.value,
            "cancelled",
            datetime.now(UTC),
        )
        job = await session.scalar(
            select(Job).where(Job.task_id == task.id, Job.status == JobStatus.QUEUED.value)
        )
        if job is not None:
            job.status = JobStatus.CANCELLED.value
        await emit(
            session,
            workspace_id=task.workspace_id,
            task_id=task.id,
            type="task.cancelled",
            payload={"stop_reason": "cancelled"},
        )
    else:
        task.status = TaskStatus.CANCELLING.value
        await emit(
            session,
            workspace_id=task.workspace_id,
            task_id=task.id,
            type="task.cancel_requested",
            payload={"status": TaskStatus.CANCELLING.value},
        )
    await session.commit()
    return task


async def exportable_report(session: AsyncSession, task: ResearchTask) -> S.ReportView:
    """The latest report, only if it passed validation: exports cannot bypass guardrails."""
    report = await report_view(session, task)
    if report.status != "validated" or not report.citation_validated:
        raise _conflict(
            "report_not_validated",
            "The report did not pass validation, so it cannot be exported.",
        )
    return report


async def export_json(session: AsyncSession, task: ResearchTask) -> dict[str, Any]:
    report = await exportable_report(session, task)
    claims = (await session.scalars(select(Claim).where(Claim.task_id == task.id))).all()
    verifications = (
        await session.scalars(select(Verification).where(Verification.task_id == task.id))
    ).all()
    evidence = (await evidence_page(session, task, limit=100_000, cursor=None)).items
    graph = await provenance(session, task, None, 3)
    task_detail = await detail(session, task)
    payload = {
        "schema_version": "orbit-export-v1",
        "task": task_detail.model_dump(mode="json"),
        "plan": task_detail.plan.model_dump(mode="json") if task_detail.plan else None,
        "steps": [s.model_dump(mode="json") for s in task_detail.steps],
        "report": report.model_dump(mode="json"),
        "citations": [c.model_dump(mode="json") for c in report.citations],
        "claims": [
            _claim_summary(c, 0).model_dump(mode="json")
            | {"scope": c.scope, "quantity": c.quantity}
            for c in claims
        ],
        "verifications": [
            {
                "claim_id": str(v.claim_id),
                "status": v.status,
                "method": v.method,
                "generation_mode": v.generation_mode,
                "evidence_ids": v.evidence_ids,
            }
            for v in verifications
        ],
        "conflicts": (await conflicts(session, task)).model_dump(mode="json")["items"],
        "evidence": [e.model_dump(mode="json") for e in evidence],
        "sources": list({e.source.id: e.source.model_dump(mode="json") for e in evidence}.values()),
        "provenance": graph.model_dump(mode="json", by_alias=True),
        "quality": await quality(session, task),
        "reproducibility": report.reproducibility,
        "validation": report.guardrails.model_dump(mode="json"),
        "generation_mode": task.generation_mode,
    }
    normalized: dict[str, Any] = json.loads(json.dumps(payload, default=str))
    return normalized


async def analytics(
    session: AsyncSession, scope: WorkspaceScope, window: Literal["7d", "30d", "90d"]
) -> S.AnalyticsOverview:
    days = {"7d": 7, "30d": 30, "90d": 90}[window]
    since = datetime.now(UTC) - timedelta(days=days)
    tasks = (
        await session.scalars(
            select(ResearchTask).where(
                ResearchTask.workspace_id == scope.workspace_id, ResearchTask.created_at >= since
            )
        )
    ).all()
    task_ids = [t.id for t in tasks]
    created: Counter[date] = Counter(t.created_at.date() for t in tasks)
    completed: Counter[date] = Counter(
        t.completed_at.date() for t in tasks if t.completed_at and t.status == "completed"
    )
    activity = [
        S.ActivityPoint(
            date=since.date() + timedelta(days=i),
            tasks_created=created[since.date() + timedelta(days=i)],
            tasks_completed=completed[since.date() + timedelta(days=i)],
        )
        for i in range(days + 1)
    ]

    async def count(stmt: Any) -> int:
        return int(await session.scalar(stmt) or 0) if task_ids else 0

    verification = (
        dict(
            (
                await session.execute(
                    select(Claim.verification_status, func.count())
                    .where(Claim.task_id.in_(task_ids))
                    .group_by(Claim.verification_status)
                )
            ).all()
        )
        if task_ids
        else {}
    )
    return S.AnalyticsOverview(
        window=window,
        totals=S.AnalyticsTotals(
            tasks_created=len(tasks),
            tasks_completed=sum(t.status == "completed" for t in tasks),
            sources_collected=await count(
                select(func.count(func.distinct(Evidence.source_id))).where(
                    Evidence.task_id.in_(task_ids)
                )
            ),
            claims_verified=int(verification.get("verified", 0)),
            conflicts_detected=await count(
                select(func.count()).select_from(Conflict).where(Conflict.task_id.in_(task_ids))
            ),
        ),
        activity=activity,
        by_mode=dict(Counter(t.mode for t in tasks)),
        by_status=dict(Counter(t.status for t in tasks)),
        verification={k: int(v) for k, v in verification.items()},
        sample_size=len(tasks),
        low_sample=len(tasks) < 5,
    )


async def evaluation_summary(
    session: AsyncSession, scope: WorkspaceScope, settings: Settings
) -> S.EvaluationSummary:
    runs = (
        await session.scalars(
            select(EvaluationRun)
            .where(
                (EvaluationRun.scope == "system")
                | (EvaluationRun.workspace_id == scope.workspace_id)
            )
            .order_by(EvaluationRun.suite, EvaluationRun.completed_at.desc())
        )
    ).all()
    # One latest run per (suite, generation mode): deterministic and live research,
    # and retrieval-v1/-v2, are separate results (audit L1).
    latest: dict[tuple[str, str], EvaluationRun] = {}
    for run in runs:
        latest.setdefault((run.suite, run.generation_mode), run)
    live_runs = [r for (_, mode), r in latest.items() if mode == "live"]
    if live_runs:
        newest = max(live_runs, key=lambda r: r.completed_at or r.started_at)
        verdict: Literal["passed", "failed", "blocked"] = (
            "passed"
            if newest.status == "passed"
            else ("failed" if newest.status == "failed" else "blocked")
        )
        live = S.LiveEvaluation(
            status=verdict,
            reason=(
                f"Latest live run of {newest.suite} ({newest.dataset_version}): {newest.status}."
            ),
        )
    elif settings.llm_provider is LLMProviderKind.DETERMINISTIC:
        live = S.LiveEvaluation(
            status="skipped", reason="No live model provider is configured (deterministic mode)."
        )
    else:
        live = S.LiveEvaluation(
            status="blocked", reason="Live evaluation has not been run for this deployment."
        )
    return S.EvaluationSummary(
        suites=[
            S.EvaluationSuite(
                suite=r.suite,
                latest=S.EvaluationLatest(
                    status=r.status,
                    generation_mode=r.generation_mode,
                    metrics=r.metrics,
                    thresholds=r.thresholds,
                    dataset_version=r.dataset_version,
                    code_version=r.code_version,
                    completed_at=r.completed_at,
                ),
            )
            for r in latest.values()
        ],
        live=live,
    )
