"""Research API (docs/api-design.md §4, §6). Every route resolves resources
inside the caller's workspace; foreign and unknown IDs return the same 404."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentPrincipal
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.pagination import DEFAULT_LIMIT, MAX_LIMIT
from app.db.session import get_session
from app.research.budgets import MODE_BUDGETS
from app.schemas import research as S
from app.schemas.errors import ErrorResponse
from app.services import research as commands
from app.services import research_queries as Q

from .stream import StreamSlots, event_stream

router = APIRouter(prefix="/api", tags=["research"])
Session = Annotated[AsyncSession, Depends(get_session)]
_EVENT_ID = re.compile(r"[0-9]{1,18}")
_ERRORS: dict[int | str, dict[str, Any]] = {
    c: {"model": ErrorResponse} for c in (400, 401, 404, 409, 422, 429)
}
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]


def _links(task_id: uuid.UUID) -> S.TaskLinks:
    base = f"/api/research/{task_id}"
    return S.TaskLinks(self=base, stream=f"{base}/stream", report=f"{base}/report")


@router.post(
    "/research", status_code=202, response_model=S.CreateResearchResponse, responses=_ERRORS
)
async def create_research(
    body: S.CreateResearchRequest,
    request: Request,
    principal: CurrentPrincipal,
    session: Session,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=64)
    ] = None,
) -> S.CreateResearchResponse:
    settings: Settings = request.app.state.settings
    task, _ = await commands.create_task(
        session,
        principal.scope,
        settings,
        objective=body.objective,
        mode=body.mode,
        sources=body.sources.model_dump(),
        document_ids=body.document_ids,
        idempotency_key=idempotency_key,
    )
    return S.CreateResearchResponse(task=await Q.summary(session, task), links=_links(task.id))


@router.get("/research/modes", response_model=S.ModeList, responses=_ERRORS)
async def research_modes(principal: CurrentPrincipal) -> S.ModeList:
    """The server-side budgets for each mode (requests cannot change them)."""
    return S.ModeList(
        items=[
            S.ModeBudget(mode=mode, budgets=budget.as_dict())
            for mode, budget in MODE_BUDGETS.items()
        ]
    )


@router.get("/research", response_model=S.TaskPage, responses=_ERRORS)
async def list_research(
    principal: CurrentPrincipal,
    session: Session,
    status: Annotated[list[S.TaskStatusLiteral] | None, Query()] = None,
    mode: Annotated[list[Literal["quick", "standard", "deep"]] | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> S.TaskPage:
    items, next_cursor = await Q.list_tasks(
        session,
        principal.scope,
        statuses=list(status or []),
        modes=list(mode or []),
        query=q,
        created_after=created_after,
        created_before=created_before,
        limit=limit,
        cursor=cursor,
    )
    return S.TaskPage(items=items, next_cursor=next_cursor)


@router.get("/research/{task_id}", response_model=S.TaskDetail, responses=_ERRORS)
async def get_research(
    task_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> S.TaskDetail:
    return await Q.detail(session, await Q.get_task(session, principal.scope, task_id))


@router.get(
    "/research/{task_id}/stream", responses={**_ERRORS, 200: {"content": {"text/event-stream": {}}}}
)
async def stream_research(
    task_id: uuid.UUID,
    request: Request,
    principal: CurrentPrincipal,
    session: Session,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    after: Annotated[int | None, Query(ge=0)] = None,
) -> StreamingResponse:
    task = await Q.get_task(session, principal.scope, task_id)
    # ASCII digits only: str.isdigit() also accepts e.g. "²", which int() rejects.
    cursor = (
        int(last_event_id) if last_event_id and _EVENT_ID.fullmatch(last_event_id) else (after or 0)
    )
    terminal = task.status in Q.TERMINAL
    await session.close()  # the stream uses its own short-lived sessions
    slots: StreamSlots = request.app.state.stream_slots
    if not slots.acquire(principal.user_id):
        raise AppError(
            ErrorCode.RATE_LIMITED,
            429,
            "Too many open streams.",
            details=[{"field": "", "issue": "too_many_streams"}],
            headers={"Retry-After": "5"},
        )
    return StreamingResponse(
        event_stream(
            request.app.state.database.sessionmaker,
            request.app.state.settings,
            workspace_id=principal.workspace_id,
            task_id=task_id,
            after=cursor,
            task_terminal=terminal,
            on_close=lambda: slots.release(principal.user_id),
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/research/{task_id}/report", response_model=S.ReportView, responses=_ERRORS)
async def get_report(
    task_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> S.ReportView:
    return await Q.report_view(session, await Q.get_task(session, principal.scope, task_id))


@router.post(
    "/research/{task_id}/cancel", status_code=202, response_model=S.TaskSummary, responses=_ERRORS
)
async def cancel_research(
    task_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> S.TaskSummary:
    task = await Q.cancel(session, await Q.get_task(session, principal.scope, task_id))
    return await Q.summary(session, task)


@router.get("/research/{task_id}/quality", responses=_ERRORS)
async def get_quality(
    task_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> dict[str, Any]:
    return await Q.quality(session, await Q.get_task(session, principal.scope, task_id))


@router.get("/research/{task_id}/provenance", responses=_ERRORS)
async def get_provenance(
    task_id: uuid.UUID,
    principal: CurrentPrincipal,
    session: Session,
    focus: Annotated[str | None, Query(max_length=200, pattern=r"^[a-z_]+:[A-Za-z0-9_-]+$")] = None,
    depth: Annotated[int, Query(ge=1, le=6)] = 3,
) -> JSONResponse:
    graph = await Q.provenance(
        session, await Q.get_task(session, principal.scope, task_id), focus, depth
    )
    return JSONResponse(graph.model_dump(mode="json", by_alias=True))


@router.get(
    "/research/{task_id}/claims/{claim_id}", response_model=S.ClaimDetail, responses=_ERRORS
)
async def get_claim(
    task_id: uuid.UUID, claim_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> S.ClaimDetail:
    return await Q.claim_detail(
        session, await Q.get_task(session, principal.scope, task_id), claim_id
    )


@router.get("/research/{task_id}/claims", response_model=S.ClaimPage, responses=_ERRORS)
async def list_claims(
    task_id: uuid.UUID,
    principal: CurrentPrincipal,
    session: Session,
    limit: Limit = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> S.ClaimPage:
    return await Q.claims_page(
        session, await Q.get_task(session, principal.scope, task_id), limit, cursor
    )


@router.get("/research/{task_id}/evidence", response_model=S.EvidencePage, responses=_ERRORS)
async def list_evidence(
    task_id: uuid.UUID,
    principal: CurrentPrincipal,
    session: Session,
    limit: Limit = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> S.EvidencePage:
    return await Q.evidence_page(
        session, await Q.get_task(session, principal.scope, task_id), limit, cursor
    )


@router.get(
    "/research/{task_id}/evidence/{evidence_id}", response_model=S.EvidenceItem, responses=_ERRORS
)
async def get_evidence(
    task_id: uuid.UUID, evidence_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> S.EvidenceItem:
    return await Q.evidence_item(
        session, await Q.get_task(session, principal.scope, task_id), evidence_id
    )


@router.get("/research/{task_id}/conflicts", response_model=S.ConflictList, responses=_ERRORS)
async def list_conflicts(
    task_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> S.ConflictList:
    return await Q.conflicts(session, await Q.get_task(session, principal.scope, task_id))


@router.get("/research/{task_id}/export/markdown", responses=_ERRORS)
async def export_markdown(
    task_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> Response:
    task = await Q.get_task(session, principal.scope, task_id)
    report = await Q.exportable_report(session, task)
    markdown = f"# {report.title}\n\n" + "\n\n".join(
        f"## {s.heading}\n\n{s.markdown}" for s in report.sections
    )
    return Response(
        markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="orbit-report-{task_id}.md"'},
    )


@router.get("/research/{task_id}/export/json", responses=_ERRORS)
async def export_json(
    task_id: uuid.UUID, principal: CurrentPrincipal, session: Session
) -> JSONResponse:
    payload = await Q.export_json(session, await Q.get_task(session, principal.scope, task_id))
    return JSONResponse(
        payload,
        headers={"Content-Disposition": f'attachment; filename="orbit-report-{task_id}.json"'},
    )


@router.get("/analytics/overview", response_model=S.AnalyticsOverview, responses=_ERRORS)
async def analytics_overview(
    principal: CurrentPrincipal, session: Session, window: Literal["7d", "30d", "90d"] = "30d"
) -> S.AnalyticsOverview:
    return await Q.analytics(session, principal.scope, window)


@router.get("/evaluations/summary", response_model=S.EvaluationSummary, responses=_ERRORS)
async def evaluations_summary(
    request: Request, principal: CurrentPrincipal, session: Session
) -> S.EvaluationSummary:
    return await Q.evaluation_summary(session, principal.scope, request.app.state.settings)
