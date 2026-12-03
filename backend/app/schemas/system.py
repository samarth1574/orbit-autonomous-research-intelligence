"""System status (Settings → System health). Safe by construction: states and
counts only, never URLs, keys, hostnames or worker identities."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel

Availability = Literal["ok", "unavailable"]


class PersistenceStatus(BaseModel):
    engine: Literal["postgresql"]
    vector_extension: Literal["ok", "missing", "unavailable"]
    checkpoints: Literal["ok", "missing", "unavailable"]


class WorkerStatus(BaseModel):
    status: Literal["online", "stale", "offline", "unavailable"]
    workers: int  # seen within the last minute
    last_seen_seconds: float | None
    queued_jobs: int  # this workspace only
    running_jobs: int
    oldest_queued_seconds: float | None


class ResearchEngineStatus(BaseModel):
    generation_mode: Literal["live", "deterministic"]
    llm_provider: str
    embedding_provider: str
    embedding_model: str | None
    embedding_dimensions: int
    reranker: str
    web_search: Literal["configured", "not_configured"]
    academic_search: bool


class OcrStatus(BaseModel):
    """OCR for scanned uploads, as seen from the API's environment (the worker
    runs the same image in a deployment)."""

    engine: Literal["tesseract", "none"]
    status: Literal["ok", "unavailable", "disabled"]
    version: str | None  # e.g. "tesseract 5.5.5"
    languages: str


class GuardrailStatus(BaseModel):
    validator_version: str
    prompt_version: str
    exports_require_validation: bool


class SystemStatus(BaseModel):
    version: str
    environment: str
    auth_mode: Literal["clerk", "dev", "clerk+dev"]
    workspace_id: uuid.UUID
    database: Availability
    persistence: PersistenceStatus
    worker: WorkerStatus
    research: ResearchEngineStatus
    ocr: OcrStatus
    guardrails: GuardrailStatus
