"""Research-phase graph nodes 1–14 (docs/research-engine.md §4).

Each node opens its own session, writes its rows and events in one
transaction, and returns a small state update. Model and tool output is
validated here before anything is persisted ("models propose, code decides").
"""

from __future__ import annotations

import logging
import re
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import PlanningContext, ResearchRoles
from app.agents.factory import build_roles
from app.agents.llm import CallCounter
from app.models.documents import Document, DocumentChunk, DocumentStatus, Source, SourceKind
from app.models.research import (
    Claim,
    ClaimEvidenceLink,
    Conflict,
    ConflictMember,
    Evidence,
    GenerationMode,
    ResearchStep,
    ResearchTask,
    TaskStatus,
    Verification,
)
from app.rag.normalize import content_hash, normalize_text
from app.research import analysis as A
from app.research.budgets import RESEARCH_PHASE_FRACTION
from app.research.events import emit
from app.research.injection import ANY_SIGNAL, injection_signals
from app.research.runtime import (
    ResearchDeps,
    ResearchState,
    budget_of,
    bump_usage,
    load_task,
    now,
    scope_of,
    usage_of,
)
from app.research.schemas import EvidenceView, ObjectiveAnalysis, ResearchPlan
from app.tools.base import ToolContext, ToolItem

logger = logging.getLogger("orbit.research")

# Any prompt-injection signal (app/research/injection.py); kept under this name
# because reporting and the guardrails share it.
_SUSPICIOUS = ANY_SIGNAL
_IMPORTANCE_ORDER = {"central": 0, "supporting": 1, "peripheral": 2}


def _evidence_flags(snippet: str) -> dict[str, Any]:
    signals = injection_signals(snippet)
    flags: dict[str, Any] = {"suspicious_instructions": bool(signals)}
    if signals:
        flags["injection_signals"] = signals
    return flags


# --- helpers ---------------------------------------------------------------------


def roles_for(deps: ResearchDeps, task: ResearchTask) -> tuple[ResearchRoles, CallCounter]:
    counter = CallCounter(budget_of(task).max_model_calls, usage_of(task, "model_calls"))
    llm = deps.llm if task.generation_mode == GenerationMode.LIVE.value else None
    if task.generation_mode == GenerationMode.DETERMINISTIC.value:
        from app.agents.heuristic import HeuristicRoles

        return HeuristicRoles(), counter
    return build_roles(deps.settings, counter, provider=llm), counter


def record_model_calls(task: ResearchTask, counter: CallCounter) -> None:
    """Persist the model calls, provider-reported tokens, wall time and estimated
    cost recorded since the last call."""
    used = counter.used - usage_of(task, "model_calls")
    if used > 0 or counter.input_tokens or counter.output_tokens or counter.latency_ms:
        extra = {
            key: value
            for key, value in (
                ("model_latency_ms", counter.latency_ms),
                ("model_cost_micro_usd", counter.cost_micro_usd),
                ("model_unpriced_calls", counter.unpriced_calls),
            )
            if value
        }
        bump_usage(
            task,
            model_calls=max(used, 0),
            input_tokens=counter.input_tokens,
            output_tokens=counter.output_tokens,
            **extra,
        )
    counter.reset_recorded()  # recorded; never count twice


async def _interrupted(
    session: AsyncSession, task: ResearchTask, state: ResearchState
) -> ResearchState | None:
    """Called before each external (tool or model) call inside a long node.

    Commits pending writes first, so no row lock on the task is held while waiting
    on the network (a cancel request or another writer never blocks behind a tool
    call), then stops the node early if cancellation was requested or the hard
    runtime deadline has passed."""
    await session.commit()
    requested = await session.scalar(
        select(ResearchTask.cancel_requested_at).where(ResearchTask.id == task.id)
    )
    if requested is not None:
        return {"halt": True, "stop_reason": "cancelled"}
    if now() >= state.get("hard_deadline", float("inf")):
        return {"halt": True, "stop_reason": "runtime_exceeded", "error_code": "runtime_exceeded"}
    return None


def plan_of(task: ResearchTask) -> ResearchPlan:
    if not task.plan:
        raise LookupError("plan_missing")
    return ResearchPlan.model_validate(task.plan["plan"])


def analysis_of(task: ResearchTask) -> ObjectiveAnalysis:
    return ObjectiveAnalysis.model_validate(
        (task.analysis or {}).get("objective") or {"intent": task.objective[:300]}
    )


def set_analysis(task: ResearchTask, key: str, value: Any) -> None:
    data = dict(task.analysis or {})
    data[key] = value
    task.analysis = data


async def _evidence_views(
    session: AsyncSession, task: ResearchTask, evidence_ids: list[uuid.UUID] | None = None
) -> list[tuple[Evidence, Source, EvidenceView]]:
    stmt = (
        select(Evidence, Source)
        .join(
            Source,
            (Source.workspace_id == Evidence.workspace_id) & (Source.id == Evidence.source_id),
        )
        .where(Evidence.workspace_id == task.workspace_id, Evidence.task_id == task.id)
        .order_by(Evidence.retrieved_at, Evidence.label)
    )
    if evidence_ids is not None:
        stmt = stmt.where(Evidence.id.in_(evidence_ids))
    rows = []
    for ev, src in await session.execute(stmt):
        view = EvidenceView(
            label=ev.label,
            source_title=src.title,
            source_kind=src.kind,
            publisher=src.publisher,
            published=src.published_at.isoformat() if src.published_at else None,
            text=ev.content,
        )
        rows.append((ev, src, view))
    return rows


def _quality(src: Source) -> float:
    return float((src.quality or {}).get("score", 0.5))


# --- 1–4: input, objective, plan ---------------------------------------------------


async def validate_input(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        if task.status in {
            TaskStatus.COMPLETED.value,
            TaskStatus.FAILED.value,
            TaskStatus.CANCELLED.value,
        }:
            return {"halt": True, "stop_reason": task.stop_reason}
        objective = " ".join(task.objective.split())
        if not 10 <= len(objective) <= 4000:
            return {"halt": True, "stop_reason": "input_rejected", "error_code": "input_rejected"}
        budget = budget_of(task)
        task.status = (
            TaskStatus.RUNNING.value if task.status != TaskStatus.CANCELLING.value else task.status
        )
        task.started_at = task.started_at or datetime.now(UTC)
        # Deadlines run from the first start, so a retried job does not get a new budget.
        started = task.started_at.timestamp()
        await emit(
            session,
            workspace_id=task.workspace_id,
            task_id=task.id,
            type="task.started",
            payload={
                "mode": task.mode,
                "generation_mode": task.generation_mode,
                "budgets": task.budgets,
            },
        )
        await session.commit()
    return {
        "research_deadline": started + budget.max_runtime_seconds * RESEARCH_PHASE_FRACTION,
        "hard_deadline": started + budget.max_runtime_seconds,
        "plan_version": 0,
        "plan_revisions": 0,
        "followup_rounds": 0,
        "seen_queries": [],
        "synthesis_attempts": 0,
        "guardrail_failures": [],
    }


async def understand_objective(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        roles, counter = roles_for(deps, task)
        result = await roles.understand(task.objective)
        set_analysis(task, "objective", result.model_dump(mode="json"))
        record_model_calls(task, counter)
        await session.commit()
    return {}


async def plan_research(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        roles, counter = roles_for(deps, task)
        budget = budget_of(task)
        tools = _allowed_tools(deps, task)
        documents = (
            (
                await session.scalars(
                    select(Document.title).where(
                        Document.workspace_id == task.workspace_id,
                        Document.status == DocumentStatus.READY.value,
                    )
                )
            ).all()
            if task.options.get("documents", True)
            else []
        )
        previous = plan_of(task) if task.plan else None
        plan = await roles.plan(
            PlanningContext(
                objective=task.objective,
                analysis=analysis_of(task),
                tools=tools,
                budget=budget,
                document_titles=list(documents),
                revision_reason=state.get("revision_reason"),
                previous=previous,
            )
        )
        record_model_calls(task, counter)
        set_analysis(task, "draft_plan", plan.model_dump(mode="json"))
        await session.commit()
    return {}


def _allowed_tools(deps: ResearchDeps, task: ResearchTask) -> list[Any]:
    deterministic = task.generation_mode == GenerationMode.DETERMINISTIC.value
    options = task.options
    allowed = []
    for spec in deps.registry.available(deps.settings, deterministic=deterministic):
        cap = spec.capability.value
        if cap in ("kb_retrieval", "document_search") and not options.get("documents", True):
            continue
        if cap == "academic_search" and not options.get("academic", True):
            continue
        if cap in ("web_search", "url_fetch") and not options.get("web", True):
            continue
        allowed.append(spec)
    return allowed


async def validate_plan(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        budget = budget_of(task)
        draft = ResearchPlan.model_validate((task.analysis or {})["draft_plan"])
        allowed = {spec.name for spec in _allowed_tools(deps, task)}
        sq_ids = {sq.id for sq in draft.sub_questions}
        seen = set(state.get("seen_queries", []))
        warnings: list[str] = []
        steps = []
        for step in draft.steps:
            if step.tool not in allowed:
                warnings.append(f"step {step.step_id}: tool {step.tool!r} rejected")
                continue
            refs = [q for q in step.sub_question_ids if q in sq_ids]
            if not refs:
                warnings.append(f"step {step.step_id}: unknown sub-questions")
                continue
            key = A.normalize_query(step.query)
            if not key or key in seen:
                warnings.append(f"step {step.step_id}: duplicate query")
                continue
            seen.add(key)
            steps.append(step.model_copy(update={"sub_question_ids": refs}))
        if len(steps) > budget.max_plan_steps:
            warnings.append(f"plan truncated to {budget.max_plan_steps} steps")
            steps = steps[: budget.max_plan_steps]
        revisions = state.get("plan_revisions", 0)
        if not steps:
            if revisions < budget.max_plan_revisions and allowed:
                return {
                    "revision_reason": "no executable steps: " + "; ".join(warnings[:5]),
                    "plan_revisions": revisions + 1,
                }
            return {"halt": True, "stop_reason": "plan_invalid", "error_code": "plan_invalid"}

        version = state.get("plan_version", 0) + 1
        plan = draft.model_copy(update={"steps": steps})
        task.plan = {"version": version, "plan": plan.model_dump(mode="json")}
        task.title = plan.title
        if version > 1:
            bump_usage(task, plan_revisions=1)
        base = (
            await session.scalar(
                select(func.count())
                .select_from(ResearchStep)
                .where(ResearchStep.task_id == task.id)
            )
            or 0
        )
        new_ids: list[str] = []
        for ordinal, step in enumerate(steps, start=base + 1):
            row = ResearchStep(
                workspace_id=task.workspace_id,
                task_id=task.id,
                step_key=f"p{version}.{step.step_id}",
                plan_version=version,
                ordinal=ordinal,
                kind="planned",
                question=step.query,
                sub_question_ids=step.sub_question_ids,
                tool=step.tool,
                status="pending",
            )
            session.add(row)
            await session.flush()
            new_ids.append(str(row.id))
        await emit(
            session,
            workspace_id=task.workspace_id,
            task_id=task.id,
            type="plan.created" if version == 1 else "plan.revised",
            payload={
                "plan_version": version,
                "title": plan.title,
                "sub_question_count": len(plan.sub_questions),
                "step_count": len(steps),
                "warnings": warnings[:10],
                **({"reason": state.get("revision_reason")} if version > 1 else {}),
            },
        )
        await session.commit()
    return {
        "plan_version": version,
        "pending_step_ids": new_ids,
        "seen_queries": sorted(seen),
        "revision_reason": None,
    }


# --- 5–7: tools and evidence -------------------------------------------------------


async def select_tools(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        for step_id in state.get("pending_step_ids", []):
            step = await session.get(ResearchStep, uuid.UUID(step_id))
            if step is None or step.task_id != task.id:
                continue
            step.status = "running"
            step.started_at = datetime.now(UTC)
            await emit(
                session,
                workspace_id=task.workspace_id,
                task_id=task.id,
                type="step.started",
                payload={"step_id": step_id, "kind": step.kind, "tool": step.tool},
            )
        await session.commit()
    return {}


async def execute_tools(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    raw: list[dict[str, Any]] = []
    stop_reason = state.get("stop_reason")
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        budget = budget_of(task)
        context = ToolContext(
            settings=deps.settings,
            scope=scope_of(state),
            session=session,
            http=deps.http,
            document_ids=[uuid.UUID(d) for d in task.options.get("document_ids", [])] or None,
            deterministic=task.generation_mode == GenerationMode.DETERMINISTIC.value,
            extras={"retriever": deps.retriever},
        )
        for step_id in state.get("pending_step_ids", []):
            halted = await _interrupted(session, task, state)
            if halted is not None:
                await session.commit()
                return {**halted, "raw_items": raw, "pending_step_ids": []}
            step = await session.get(ResearchStep, uuid.UUID(step_id))
            if step is None or step.task_id != task.id or step.tool is None:
                continue
            spec = deps.registry.spec(step.tool)
            cost = spec.cost_weight if spec else 1
            if usage_of(task, "tool_calls") + cost > budget.max_tool_calls:
                step.status = "skipped"
                step.result_summary = "tool-call budget exhausted"
                stop_reason = "budget_exhausted:max_tool_calls"
                await emit(
                    session,
                    workspace_id=task.workspace_id,
                    task_id=task.id,
                    type="step.completed",
                    payload={
                        "step_id": step_id,
                        "tool": step.tool,
                        "status": "skipped",
                        "result_count": 0,
                    },
                )
                continue
            bump_usage(task, tool_calls=cost)
            outcome = await deps.registry.execute(step.tool, {"query": step.question}, context)
            step.calls = [
                *step.calls,
                {
                    "tool": step.tool,
                    "status": outcome.status.value,
                    "duration_ms": outcome.duration_ms,
                    "result_count": len(outcome.items),
                    "error_code": outcome.error_code,
                    "rejected": outcome.rejected_reasons,
                },
            ]
            step.status = "completed" if outcome.status.value == "ok" else "failed"
            step.completed_at = datetime.now(UTC)
            step.result_summary = (
                f"{len(outcome.items)} result(s)" if outcome.items else outcome.error_code
            )
            await emit(
                session,
                workspace_id=task.workspace_id,
                task_id=task.id,
                type="tool.called",
                payload={
                    "step_id": step_id,
                    "tool": step.tool,
                    "status": outcome.status.value,
                    "duration_ms": outcome.duration_ms,
                    "result_count": len(outcome.items),
                    "rejected_count": len(outcome.rejected),
                    "rejected_reasons": outcome.rejected_reasons,
                },
            )
            await emit(
                session,
                workspace_id=task.workspace_id,
                task_id=task.id,
                type="step.completed",
                payload={
                    "step_id": step_id,
                    "kind": step.kind,
                    "tool": step.tool,
                    "status": step.status,
                    "result_count": len(outcome.items),
                },
            )
            for item in outcome.items:
                raw.append(
                    {
                        "step_id": step_id,
                        "tool": step.tool,
                        "query": step.question,
                        "sub_question_ids": step.sub_question_ids,
                        "item": item.model_dump(mode="json"),
                    }
                )
        await session.commit()
    return {"raw_items": raw, "pending_step_ids": [], "stop_reason": stop_reason}


async def _upsert_source(session: AsyncSession, task: ResearchTask, item: ToolItem) -> uuid.UUID:
    if item.source_kind == "document" and item.document_id is not None:
        existing = await session.scalar(
            select(Source.id).where(
                Source.workspace_id == task.workspace_id, Source.document_id == item.document_id
            )
        )
        if existing is not None:
            return existing
    from app.tools.urls import canonical_url

    canonical = canonical_url(item.url) if item.url else None
    category = A.source_category(item.source_kind, item.publisher, item.url)
    quality = {
        "category": category,
        **A.source_quality(
            category, has_identifier=bool(item.external_ids), has_date=item.published_at is not None
        ),
    }
    values = {
        "id": uuid.uuid4(),
        "workspace_id": task.workspace_id,
        "kind": item.source_kind,
        "document_id": item.document_id if item.source_kind == SourceKind.DOCUMENT.value else None,
        "url": item.url,
        "canonical_url": canonical,
        "title": item.title[:500],
        "authors": item.authors,
        "publisher": item.publisher,
        "published_at": item.published_at,
        "external_ids": item.external_ids,
        "quality": quality,
    }
    if canonical:
        stmt = (
            insert(Source)
            .values(**values)
            .on_conflict_do_update(
                index_elements=[Source.workspace_id, Source.canonical_url],
                index_where=Source.canonical_url.is_not(None),
                set_={"quality": quality, "updated_at": func.now()},
            )
            .returning(Source.id)
        )
        return (await session.execute(stmt)).scalar_one()
    source = Source(**values)
    session.add(source)
    await session.flush()
    return source.id


async def _owned_chunks(
    session: AsyncSession, task: ResearchTask, rows: list[dict[str, Any]]
) -> dict[uuid.UUID, uuid.UUID]:
    """chunk_id → document_id for the referenced chunks that belong to the task's workspace."""
    wanted = {
        uuid.UUID(str(r["item"]["chunk_id"]))
        for r in rows
        if r["item"].get("source_kind") == "document" and r["item"].get("chunk_id")
    }
    if not wanted:
        return {}
    found = await session.execute(
        select(DocumentChunk.id, DocumentChunk.document_id).where(
            DocumentChunk.id.in_(wanted), DocumentChunk.workspace_id == task.workspace_id
        )
    )
    return {chunk_id: document_id for chunk_id, document_id in found.all()}


async def normalize_evidence(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    new_ids: list[str] = []
    dropped = 0
    stop_reason = state.get("stop_reason")
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        budget = budget_of(task)
        count = (
            await session.scalar(
                select(func.count()).select_from(Evidence).where(Evidence.task_id == task.id)
            )
            or 0
        )
        sources_seen = set(
            (
                await session.scalars(select(Evidence.source_id).where(Evidence.task_id == task.id))
            ).all()
        )
        items = sorted(state.get("raw_items", []), key=lambda r: -(r["item"].get("score") or 0.0))
        owned_chunks = await _owned_chunks(session, task, items)
        quarantined = 0
        for row in items:
            item = ToolItem.model_validate(row["item"])
            if item.source_kind == "document" and (
                item.chunk_id is None or owned_chunks.get(item.chunk_id) != item.document_id
            ):
                # Defence in depth: a document item must point at a chunk of this
                # workspace's own document, whatever the tool returned.
                quarantined += 1
                continue
            snippet = normalize_text(item.snippet)[:2000]
            if len(snippet) < 40:
                dropped += 1
                continue
            if count >= budget.max_evidence:
                dropped += 1
                stop_reason = stop_reason or "budget_exhausted:max_evidence"
                continue
            source_id = await _upsert_source(session, task, item)
            if source_id not in sources_seen and len(sources_seen) >= budget.max_sources:
                dropped += 1
                stop_reason = stop_reason or "budget_exhausted:max_sources"
                continue
            stmt = (
                insert(Evidence)
                .values(
                    id=uuid.uuid4(),
                    workspace_id=task.workspace_id,
                    task_id=task.id,
                    source_id=source_id,
                    step_id=uuid.UUID(row["step_id"]),
                    document_chunk_id=item.chunk_id if item.source_kind == "document" else None,
                    label=f"E{count + 1}",
                    evidence_type=item.evidence_type,
                    content=snippet,
                    content_hash=content_hash(snippet),
                    locator=item.locator,
                    retrieval={
                        "tool": row["tool"],
                        "query": row["query"],
                        "rank": item.rank,
                        "score": item.score,
                        "sub_question_ids": row["sub_question_ids"],
                        "fixture": item.fixture,
                    },
                    flags=_evidence_flags(snippet),
                )
                .on_conflict_do_nothing(index_elements=[Evidence.task_id, Evidence.content_hash])
                .returning(Evidence.id)
            )
            evidence_id = (await session.execute(stmt)).scalar_one_or_none()
            if evidence_id is None:
                dropped += 1  # exact duplicate within the task
                continue
            count += 1
            sources_seen.add(source_id)
            new_ids.append(str(evidence_id))
        bump_usage(task, evidence=len(new_ids))
        task.usage = {**task.usage, "sources": len(sources_seen)}
        await emit(
            session,
            workspace_id=task.workspace_id,
            task_id=task.id,
            type="evidence.added",
            payload={
                "new_count": len(new_ids),
                "total": count,
                "dropped": dropped,
                "quarantined": quarantined,
                "evidence_ids": new_ids[:50],
            },
        )
        await session.commit()
    return {
        "raw_items": [],
        "round_evidence_ids": new_ids,
        "new_evidence_last_round": len(new_ids),
        "stop_reason": stop_reason,
    }


# --- 8–11: claims, coverage, gaps ---------------------------------------------------


async def extract_claims(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    evidence_ids = [uuid.UUID(e) for e in state.get("round_evidence_ids", [])]
    if not evidence_ids:
        return {}
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        roles, counter = roles_for(deps, task)
        plan = plan_of(task)
        rows = await _evidence_views(session, task, evidence_ids)
        # Flagged items stay as evidence but are not mined for claims.
        usable = [
            (ev, src, view) for ev, src, view in rows if not ev.flags.get("suspicious_instructions")
        ]
        if not usable:
            return {}
        claim_set = await roles.extract_claims(
            task.objective, plan.sub_questions, analysis_of(task), [v for _, _, v in usable]
        )
        record_model_calls(task, counter)
        by_label = {ev.label: ev for ev, _, _ in usable}
        valid_sq = {sq.id for sq in plan.sub_questions}
        existing = list(
            (await session.scalars(select(Claim).where(Claim.task_id == task.id))).all()
        )
        known_hashes = {c.text_hash for c in existing}
        known_texts = [c.text for c in existing]
        known_vectors = await deps.embedder.embed_documents(known_texts) if known_texts else []
        created: list[str] = []
        for draft in claim_set.claims:
            # Unknown labels are dropped and repeats collapsed (a repeated label would
            # otherwise count twice towards the derived-claim rule and break the
            # one-link-per-evidence key).
            linked = [
                by_label[label]
                for label in dict.fromkeys(draft.evidence_labels)
                if label in by_label
            ]
            if not linked:
                continue  # unknown labels are rejected
            claim_type, quote = draft.claim_type, draft.quote
            keep = True
            if claim_type == "direct":
                normalized_quote = " ".join((quote or "").lower().split())
                found = normalized_quote and any(
                    normalized_quote in " ".join(e.content.lower().split()) for e in linked
                )
                if not found:
                    # Unverifiable quote: downgrade to derived (needs 2 links) or drop.
                    claim_type, quote, keep = "derived", None, len(linked) >= 2
            elif len(linked) < 2:
                keep = False
            if not keep:
                continue
            text_hash = content_hash(draft.text)
            if text_hash in known_hashes:
                continue
            vector = (await deps.embedder.embed_documents([draft.text]))[0]
            if any(_cosine(vector, other) >= 0.92 for other in known_vectors):
                continue
            sq_ids = [q for q in draft.sub_question_ids if q in valid_sq] or list(
                dict.fromkeys(
                    q for e in linked for q in (e.retrieval.get("sub_question_ids") or [])
                )
            )
            claim = Claim(
                workspace_id=task.workspace_id,
                task_id=task.id,
                text=draft.text,
                text_hash=text_hash,
                claim_type=claim_type,
                importance=draft.importance,
                sub_question_ids=sq_ids,
                scope=draft.scope.model_dump(),
                quantity=draft.quantity.model_dump() if draft.quantity else None,
            )
            session.add(claim)
            await session.flush()
            for ev in linked:
                session.add(
                    ClaimEvidenceLink(
                        workspace_id=task.workspace_id,
                        claim_id=claim.id,
                        evidence_id=ev.id,
                        relation="supports",
                        strength=0.6,
                        quote=quote,
                        origin="extraction",
                    )
                )
            known_hashes.add(text_hash)
            known_vectors.append(vector)
            created.append(str(claim.id))
            await emit(
                session,
                workspace_id=task.workspace_id,
                task_id=task.id,
                type="claim.extracted",
                payload={
                    "claim_id": str(claim.id),
                    "importance": draft.importance,
                    "claim_type": claim_type,
                },
            )
        await session.commit()
    return {}


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


async def _facts(
    session: AsyncSession, task: ResearchTask
) -> tuple[list[A.EvidenceFacts], list[A.ClaimFacts]]:
    rows = await _evidence_views(session, task)
    evidence = [
        A.EvidenceFacts(
            ev.label,
            frozenset(ev.retrieval.get("sub_question_ids") or []),
            src.publisher or src.title,
            (src.quality or {}).get("category", "reference"),
        )
        for ev, src, _ in rows
    ]
    publisher_by_evidence = {ev.id: src.publisher or src.title for ev, src, _ in rows}
    links = (
        await session.execute(
            select(
                ClaimEvidenceLink.claim_id,
                ClaimEvidenceLink.evidence_id,
                ClaimEvidenceLink.relation,
            )
            .where(ClaimEvidenceLink.workspace_id == task.workspace_id)
            .join(Claim, Claim.id == ClaimEvidenceLink.claim_id)
            .where(Claim.task_id == task.id)
        )
    ).all()
    supporters: dict[uuid.UUID, set[str]] = defaultdict(set)
    for claim_id, evidence_id, relation in links:
        if relation == "supports":
            supporters[claim_id].add(publisher_by_evidence.get(evidence_id, "?"))
    claims = [
        A.ClaimFacts(
            str(c.id),
            frozenset(c.sub_question_ids),
            c.importance,
            bool(supporters[c.id]),
            len(supporters[c.id]),
        )
        for c in (await session.scalars(select(Claim).where(Claim.task_id == task.id))).all()
    ]
    return evidence, claims


async def assess_coverage(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        plan = plan_of(task)
        evidence, claims = await _facts(session, task)
        coverage = A.coverage_report(
            [sq.id for sq in plan.sub_questions],
            evidence,
            claims,
            plan.required_source_categories,
            budget_of(task).evidence_target_per_question,
        )
        set_analysis(task, "coverage", coverage)
        await session.commit()
    return {}


async def analyze_gaps(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        plan = plan_of(task)
        budget = budget_of(task)
        _, claims = await _facts(session, task)
        coverage = (task.analysis or {}).get("coverage", {})
        conflict_questions: set[str] = set()
        if budget.conflict_followups:
            unresolved = await session.scalars(
                select(Conflict).where(
                    Conflict.task_id == task.id, Conflict.resolution == "unresolved"
                )
            )
            for conflict in unresolved:
                conflict_questions.update(conflict.analysis.get("sub_question_ids", []))
        gaps = A.find_gaps(
            {sq.id: sq.text for sq in plan.sub_questions},
            coverage,
            claims,
            budget.completion_threshold,
            conflict_questions,
            state.get("seen_queries", []),
            feasible=bool(_allowed_tools(deps, task)),
        )
        set_analysis(task, "gaps", [g.as_dict() for g in gaps])
        for gap in gaps:
            if gap.priority > 0:
                await emit(
                    session,
                    workspace_id=task.workspace_id,
                    task_id=task.id,
                    type="gap.identified",
                    payload={
                        "gap_id": gap.id,
                        "priority": gap.priority,
                        "description": gap.description,
                    },
                )
        await session.commit()
    return {}


async def prioritize_gaps(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        budget = budget_of(task)
        gaps = [
            g
            for g in (task.analysis or {}).get("gaps", [])
            if g["priority"] >= A.GAP_PRIORITY_THRESHOLD
        ]
        return {"selected_gaps": gaps[: budget.max_followup_queries_per_round]}


async def research_router(deps: ResearchDeps, state: ResearchState) -> str:
    """After node 11: continue research (12) or move to wrap-up (13). §4.3 order."""
    reason = await _stop_rule(deps, state)
    return "analyze_conflicts" if reason else "followup_research"


async def _stop_rule(deps: ResearchDeps, state: ResearchState) -> str | None:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        budget = budget_of(task)
        reason: str | None
        if task.cancel_requested_at is not None:
            reason = "cancelled"
        elif now() >= state.get("research_deadline", float("inf")):
            reason = "runtime_exceeded"
        elif usage_of(task, "tool_calls") >= budget.max_tool_calls:
            reason = "budget_exhausted:max_tool_calls"
        elif state.get("followup_rounds", 0) >= budget.max_followups:
            reason = "budget_exhausted:max_followups"
        elif not state.get("selected_gaps"):
            reason = "completion_criteria_met"
        elif state.get("new_evidence_last_round", 0) == 0:
            reason = "no_new_evidence"
        else:
            reason = (
                state.get("stop_reason")
                if (state.get("stop_reason") or "").startswith("budget_exhausted")
                else None
            )
        if reason:
            set_analysis(
                task,
                "stopping",
                {
                    "reason": reason,
                    "followup_rounds": state.get("followup_rounds", 0),
                    "usage": task.usage,
                    "limits": task.budgets,
                },
            )
            if not task.stop_reason:
                task.stop_reason = reason
            await session.commit()
        return reason


async def followup_research(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        tools = {spec.capability.value: spec.name for spec in _allowed_tools(deps, task)}
        seen = set(state.get("seen_queries", []))
        round_no = state.get("followup_rounds", 0) + 1
        base = (
            await session.scalar(
                select(func.count())
                .select_from(ResearchStep)
                .where(ResearchStep.task_id == task.id)
            )
            or 0
        )
        new_ids: list[str] = []
        for index, gap in enumerate(state.get("selected_gaps", []), start=1):
            key = A.normalize_query(gap["query"])
            if key in seen:
                continue
            tool = (
                (
                    tools.get("academic_search")
                    if gap["gap_type"] in ("unanswered_subquestion", "weak_support")
                    else tools.get("web_search")
                )
                or tools.get("academic_search")
                or tools.get("kb_retrieval")
                or tools.get("web_search")
            )
            if tool is None:
                continue
            seen.add(key)
            step = ResearchStep(
                workspace_id=task.workspace_id,
                task_id=task.id,
                step_key=f"f{round_no}.{index}",
                plan_version=state.get("plan_version", 1),
                ordinal=base + index,
                kind="followup",
                question=gap["query"][:300],
                sub_question_ids=[gap["sub_question_id"]],
                tool=tool,
                gap_ref=gap["id"],
                status="pending",
            )
            session.add(step)
            await session.flush()
            new_ids.append(str(step.id))
            await emit(
                session,
                workspace_id=task.workspace_id,
                task_id=task.id,
                type="followup.started",
                payload={"step_id": str(step.id), "gap_id": gap["id"], "followup_index": round_no},
            )
        bump_usage(task, followup_rounds=1)
        await session.commit()
    if not new_ids:
        return {
            "followup_rounds": round_no,
            "stop_reason": state.get("stop_reason") or "no_new_evidence",
            "pending_step_ids": [],
            "new_evidence_last_round": 0,
        }
    return {"followup_rounds": round_no, "pending_step_ids": new_ids, "seen_queries": sorted(seen)}


def followup_router(state: ResearchState) -> str:
    return "select_tools" if state.get("pending_step_ids") else "analyze_conflicts"


# --- 13–14: conflicts and verification -----------------------------------------------


async def analyze_conflicts(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        claims = list((await session.scalars(select(Claim).where(Claim.task_id == task.id))).all())
        known = {
            frozenset(m)
            for m in (
                await session.execute(
                    select(func.array_agg(ConflictMember.claim_id))
                    .join(Conflict, Conflict.id == ConflictMember.conflict_id)
                    .where(Conflict.task_id == task.id)
                    .group_by(ConflictMember.conflict_id)
                )
            )
            .scalars()
            .all()
        }
        candidates = [
            A.ClaimForConflict(
                str(c.id),
                c.text,
                frozenset(c.sub_question_ids),
                (c.scope or {}).get("period"),
                (c.scope or {}).get("geography"),
                (c.scope or {}).get("sector"),
                (float(c.quantity["value"]), str(c.quantity["unit"])) if c.quantity else None,
            )
            for c in claims
        ]
        for finding in A.detect_conflicts(candidates):
            members = frozenset(uuid.UUID(cid) for cid in finding.claim_ids)
            if members in known:
                continue
            sub_questions = sorted(
                {q for c in claims if str(c.id) in finding.claim_ids for q in c.sub_question_ids}
            )
            conflict = Conflict(
                workspace_id=task.workspace_id,
                task_id=task.id,
                conflict_type=finding.conflict_type,
                resolution=finding.resolution,
                severity=finding.severity,
                summary=finding.summary,
                analysis={**finding.analysis, "sub_question_ids": sub_questions, "method": "rule"},
            )
            session.add(conflict)
            await session.flush()
            for claim_id in finding.claim_ids:
                session.add(
                    ConflictMember(
                        workspace_id=task.workspace_id,
                        conflict_id=conflict.id,
                        claim_id=uuid.UUID(claim_id),
                        position=None,
                    )
                )
            await emit(
                session,
                workspace_id=task.workspace_id,
                task_id=task.id,
                type="conflict.detected",
                payload={
                    "conflict_id": str(conflict.id),
                    "conflict_type": finding.conflict_type,
                    "claim_ids": finding.claim_ids,
                },
            )
        await session.commit()
    return {}


async def conflict_router(deps: ResearchDeps, state: ResearchState) -> str:
    """Deep mode may spend one follow-up round on unresolved genuine conflicts."""
    if state.get("conflict_followup_done") or state.get("stop_reason") == "cancelled":
        return "verify_claims"
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        budget = budget_of(task)
        unresolved = await session.scalar(
            select(func.count())
            .select_from(Conflict)
            .where(Conflict.task_id == task.id, Conflict.resolution == "unresolved")
        )
    if (
        budget.conflict_followups
        and unresolved
        and state.get("followup_rounds", 0) < budget.max_followups
        and now() < state.get("research_deadline", 0)
    ):
        return "conflict_followup"
    return "verify_claims"


def _question_text(texts: dict[str, str], conflict: Conflict, task: ResearchTask) -> str:
    first = (conflict.analysis.get("sub_question_ids") or ["q1"])[0]
    return texts.get(first, task.objective[:200])


async def conflict_followup(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        gaps = [
            g
            for g in (task.analysis or {}).get("gaps", [])
            if g["gap_type"] == "unresolved_conflict"
        ]
        if not gaps:
            conflicts = await session.scalars(
                select(Conflict).where(
                    Conflict.task_id == task.id, Conflict.resolution == "unresolved"
                )
            )
            plan = plan_of(task)
            texts = {sq.id: sq.text for sq in plan.sub_questions}
            gaps = [
                {
                    "id": f"c{i}",
                    "gap_type": "unresolved_conflict",
                    "sub_question_id": (c.analysis.get("sub_question_ids") or ["q1"])[0],
                    "query": f"{_question_text(texts, c, task)} official statistics methodology",
                    "priority": 1.0,
                }
                for i, c in enumerate(conflicts, start=1)
            ]
    return {"selected_gaps": gaps[:2], "conflict_followup_done": True}


def _quote_in(quote: str | None, content: str) -> bool:
    if not quote:
        return False
    return " ".join(quote.lower().split()) in " ".join(content.lower().split())


def _recency(period: object, timeframe_years: set[str], this_year: int) -> float:
    """1.0 for a period in the objective's timeframe or the last three years, else 0.7.

    `period` is free text from the extractor ("2024", "FY2023", "2019–2023"); the
    latest four-digit year in it is used, and text without a year is not recent."""
    text = str(period or "")
    if text in timeframe_years:
        return 1.0
    years = [int(y) for y in re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", text)]
    return 1.0 if years and max(years) >= this_year - 3 else 0.7


async def verify_claims(deps: ResearchDeps, state: ResearchState) -> ResearchState:
    async with deps.sessionmaker() as session:
        task = await load_task(session, state)
        roles, counter = roles_for(deps, task)
        budget = budget_of(task)
        rows = await _evidence_views(session, task)
        by_id = {ev.id: (ev, src, view) for ev, src, view in rows}
        claims = sorted(
            (await session.scalars(select(Claim).where(Claim.task_id == task.id))).all(),
            key=lambda c: (_IMPORTANCE_ORDER.get(c.importance, 3), c.created_at),
        )
        genuine = {
            m
            for (m,) in (
                await session.execute(
                    select(ConflictMember.claim_id)
                    .join(Conflict, Conflict.id == ConflictMember.conflict_id)
                    .where(
                        Conflict.task_id == task.id,
                        Conflict.conflict_type == "genuine",
                        Conflict.resolution == "unresolved",
                    )
                )
            ).all()
        }
        conflict_counts: dict[uuid.UUID, int] = defaultdict(int)
        for (claim_id,) in (
            await session.execute(
                select(ConflictMember.claim_id)
                .join(Conflict, Conflict.id == ConflictMember.conflict_id)
                .where(Conflict.task_id == task.id, Conflict.resolution == "unresolved")
            )
        ).all():
            conflict_counts[claim_id] += 1
        method = (
            "deterministic"
            if task.generation_mode == GenerationMode.DETERMINISTIC.value
            else "model"
        )
        timeframe_years = set(A.years(task.objective)) or {str(datetime.now(UTC).year)}
        provider_down = False
        # On a resumed run (worker crash mid-node), claims verified before the crash
        # were committed; they are not verified twice.
        already = set(
            (
                await session.scalars(
                    select(Verification.claim_id).where(Verification.task_id == task.id)
                )
            ).all()
        )
        for claim in claims[: budget.max_claims_verified]:
            if claim.id in already:
                continue
            record_model_calls(task, counter)
            halted = await _interrupted(session, task, state)
            if halted is not None:
                await session.commit()
                return halted
            linked = set(
                (
                    await session.scalars(
                        select(ClaimEvidenceLink.evidence_id).where(
                            ClaimEvidenceLink.claim_id == claim.id
                        )
                    )
                ).all()
            )
            claim_terms = A.terms(claim.text)
            related = sorted(
                (
                    ev_id
                    for ev_id, (ev, _, _) in by_id.items()
                    if ev_id not in linked
                    and not ev.flags.get("suspicious_instructions")
                    and A.containment(claim_terms, A.terms(ev.content)) >= 0.3
                ),
                key=lambda e: -A.containment(claim_terms, A.terms(by_id[e][0].content)),
            )[:4]
            candidates = [by_id[e] for e in [*sorted(linked, key=str), *related] if e in by_id][:6]
            status = "unable_to_verify"
            judged: list[A.JudgedEvidence] = []
            if not provider_down:
                try:
                    judgment = await roles.judge_evidence(
                        claim.text, [view for _, _, view in candidates]
                    )
                except Exception as exc:  # provider outage, budget, invalid output
                    logger.warning(
                        "verification unavailable", extra={"error_type": type(exc).__name__}
                    )
                    provider_down = True
                else:
                    by_label = {ev.label: (ev, src) for ev, src, _ in candidates}
                    for j in judgment.judgments:
                        if j.label not in by_label:
                            continue  # unknown labels are rejected
                        ev, src = by_label[j.label]
                        judged.append(
                            A.JudgedEvidence(
                                j.relation, str(src.id), src.publisher or src.title, _quality(src)
                            )
                        )
                        if j.relation in ("supports", "refutes"):
                            await session.execute(
                                insert(ClaimEvidenceLink)
                                .values(
                                    workspace_id=task.workspace_id,
                                    claim_id=claim.id,
                                    evidence_id=ev.id,
                                    relation=j.relation,
                                    strength=0.8 if j.relation == "supports" else 0.7,
                                    # A quote is kept only if it is verbatim in the evidence.
                                    quote=j.quote if _quote_in(j.quote, ev.content) else None,
                                    rationale=judgment.rationale[:500],
                                    origin="verification",
                                )
                                .on_conflict_do_update(
                                    # Verification decides the relation, but `origin`
                                    # keeps recording who created the link (extraction
                                    # provenance is not overwritten).
                                    index_elements=["claim_id", "evidence_id"],
                                    set_={"relation": j.relation},
                                )
                            )
                    status = A.verification_status(
                        judged, claim_type=claim.claim_type, in_genuine_conflict=claim.id in genuine
                    )
            recency = _recency(
                (claim.scope or {}).get("period"), timeframe_years, datetime.now(UTC).year
            )
            claim.verification_status = status
            claim.confidence = A.confidence(
                judged, status, unresolved_conflicts=conflict_counts[claim.id], recency=recency
            )
            session.add(
                Verification(
                    workspace_id=task.workspace_id,
                    task_id=task.id,
                    claim_id=claim.id,
                    status=status,
                    method=method,
                    generation_mode=task.generation_mode,
                    verifier=roles.model_info,
                    evidence_ids=[str(ev.id) for ev, _, _ in candidates],
                    rationale=None if status != "unable_to_verify" else "verifier unavailable",
                )
            )
            await emit(
                session,
                workspace_id=task.workspace_id,
                task_id=task.id,
                type="claim.verified",
                payload={"claim_id": str(claim.id), "status": status, "method": method},
            )
        record_model_calls(task, counter)
        await session.commit()
    return {}
