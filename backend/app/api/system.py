"""`GET /api/system/status`: health of every component the UI depends on."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.agents.llm import PROMPT_VERSION
from app.auth.dependencies import CurrentPrincipal
from app.core.config import OcrEngineKind, Settings
from app.db.session import get_session
from app.models.jobs import Job, JobStatus, WorkerHeartbeat
from app.rag.ocr import tesseract_version
from app.research.validation import VALIDATOR_VERSION
from app.schemas import system as S
from app.schemas.errors import ErrorResponse
from app.services.research import generation_mode_for

logger = logging.getLogger("orbit.system")
router = APIRouter(prefix="/api/system", tags=["system"])
Session = Annotated[AsyncSession, Depends(get_session)]

ONLINE_SECONDS = 60


@router.get("/status", response_model=S.SystemStatus, responses={401: {"model": ErrorResponse}})
async def system_status(
    request: Request, principal: CurrentPrincipal, session: Session
) -> S.SystemStatus:
    settings: Settings = request.app.state.settings
    database: Literal["ok", "unavailable"] = "ok"
    vector: Literal["ok", "missing", "unavailable"] = "unavailable"
    checkpoints: Literal["ok", "missing", "unavailable"] = "unavailable"
    worker = S.WorkerStatus(
        status="unavailable",
        workers=0,
        last_seen_seconds=None,
        queued_jobs=0,
        running_jobs=0,
        oldest_queued_seconds=None,
    )
    try:
        vector = (
            "ok"
            if await session.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
            else "missing"
        )
        checkpoints = (
            "ok"
            if await session.scalar(text("SELECT to_regclass('langgraph.checkpoints') IS NOT NULL"))
            else "missing"
        )
        worker = await _worker_status(session, principal.workspace_id)
    except SQLAlchemyError as exc:
        logger.warning("system status query failed", extra={"error_type": type(exc).__name__})
        database = "unavailable"
    auth_mode: Literal["clerk", "dev", "clerk+dev"] = (
        "clerk+dev"
        if settings.dev_auth_active and settings.clerk_issuer
        else ("dev" if settings.dev_auth_active else "clerk")
    )
    return S.SystemStatus(
        version=__version__,
        environment=settings.app_env.value,
        auth_mode=auth_mode,
        workspace_id=principal.workspace_id,
        database=database,
        persistence=S.PersistenceStatus(
            engine="postgresql", vector_extension=vector, checkpoints=checkpoints
        ),
        worker=worker,
        research=S.ResearchEngineStatus(
            generation_mode=generation_mode_for(settings).value,
            llm_provider=settings.llm_provider.value,
            embedding_provider=settings.embedding_provider.value,
            embedding_model=settings.embedding_model,
            embedding_dimensions=settings.embedding_dimensions,
            reranker=settings.reranker_provider.value,
            web_search="configured"
            if settings.web_search_provider and settings.web_search_api_key
            else "not_configured",
            academic_search=settings.academic_search_enabled,
        ),
        # The first call runs `tesseract --version` (cached afterwards): off the loop.
        ocr=await asyncio.to_thread(_ocr_status, settings),
        guardrails=S.GuardrailStatus(
            validator_version=VALIDATOR_VERSION,
            prompt_version=PROMPT_VERSION,
            exports_require_validation=True,
        ),
    )


def _ocr_status(settings: Settings) -> S.OcrStatus:
    if settings.ocr_engine is OcrEngineKind.NONE:
        return S.OcrStatus(
            engine="none", status="disabled", version=None, languages=settings.ocr_languages
        )
    version = tesseract_version(settings.tesseract_cmd)
    available = version != "unavailable"
    return S.OcrStatus(
        engine="tesseract",
        status="ok" if available else "unavailable",
        version=version if available else None,
        languages=settings.ocr_languages,
    )


async def _worker_status(session: AsyncSession, workspace_id: object) -> S.WorkerStatus:
    now = datetime.now(UTC)
    rows = (await session.scalars(select(WorkerHeartbeat.last_seen_at))).all()
    fresh = [seen for seen in rows if (now - seen).total_seconds() <= ONLINE_SECONDS]
    last = max(rows, default=None)
    jobs = dict(
        (
            await session.execute(
                select(Job.status, func.count())
                .where(
                    Job.workspace_id == workspace_id,
                    Job.status.in_((JobStatus.QUEUED.value, JobStatus.RUNNING.value)),
                )
                .group_by(Job.status)
            )
        ).all()
    )
    oldest = await session.scalar(
        select(func.min(Job.created_at)).where(
            Job.workspace_id == workspace_id, Job.status == JobStatus.QUEUED.value
        )
    )
    status: Literal["online", "stale", "offline"] = (
        "online" if fresh else ("stale" if rows else "offline")
    )
    return S.WorkerStatus(
        status=status,
        workers=len(fresh),
        last_seen_seconds=round((now - last).total_seconds(), 1) if last else None,
        queued_jobs=int(jobs.get(JobStatus.QUEUED.value, 0)),
        running_jobs=int(jobs.get(JobStatus.RUNNING.value, 0)),
        oldest_queued_seconds=round((now - oldest).total_seconds(), 1) if oldest else None,
    )
