"""Application factory.

Run locally from `backend/`:

    uv run uvicorn --factory app.main:create_app --reload

A factory (rather than a module-level `app`) keeps imports free of side
effects and lets tests build apps with explicit settings.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import auth, documents, health, research, system
from app.api.stream import StreamSlots
from app.auth.clerk import ClerkVerifier, JWKSCache
from app.auth.dev import DEV_USER_HEADER
from app.core.body_limit import BodySizeLimitMiddleware
from app.core.config import ConfigurationError, Settings, ensure_safe_configuration, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.core.ratelimit import TokenBucketLimiter
from app.db.session import Database
from app.models.documents import EMBEDDING_DIMENSIONS
from app.providers.registry import build_embedding_provider, build_reranker
from app.rag.retrieval import Retriever
from app.rag.storage import FileStorage

logger = logging.getLogger("orbit.app")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    ensure_safe_configuration(settings)  # refuses unsafe config before anything starts
    if settings.embedding_dimensions != EMBEDDING_DIMENSIONS:
        raise ConfigurationError(
            "EMBEDDING_DIMENSIONS must match the document_chunks.embedding column"
            f" ({EMBEDDING_DIMENSIONS}); changing it requires a migration and re-embedding"
        )
    configure_logging(settings.log_level)
    if "app_env" not in settings.model_fields_set:
        # The default is `development`, which skips the production refusals. The
        # container image sets APP_ENV=production; any other deployment must set it.
        logger.warning(
            "APP_ENV is not set; running with development defaults (no production checks)"
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "starting orbit-api",
            extra={
                "app_env": settings.app_env.value,
                "version": __version__,
                "database": settings.safe_database_target(),
                "dev_auth_active": settings.dev_auth_active,
            },
        )
        if settings.dev_auth_active:
            logger.warning("development identity is ENABLED; never use it in production")
        try:
            yield
        finally:
            await app.state.http.aclose()
            await app.state.database.dispose()

    docs_enabled = not settings.is_production
    app = FastAPI(
        title="ORBIT API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs" if docs_enabled else None,
        openapi_url="/api/openapi.json" if docs_enabled else None,
        redoc_url=None,
    )
    app.state.settings = settings
    database = Database(settings)
    app.state.database = database
    app.state.readiness_checks = {"database": database.ping}
    # Shared outbound HTTP client (JWKS fetches); research tools use their own
    # SSRF-guarded client.
    app.state.http = httpx.AsyncClient(follow_redirects=False)
    app.state.clerk_verifier = _build_clerk_verifier(settings, app.state.http)
    app.state.request_limiter = TokenBucketLimiter(capacity=300, per_seconds=60)
    app.state.stream_slots = StreamSlots()
    app.state.storage = FileStorage(settings.storage_dir)
    app.state.embedder = build_embedding_provider(settings)
    app.state.retriever = Retriever(app.state.embedder, build_reranker(settings))

    allowed_headers = [
        "Authorization",
        "Content-Type",
        "Cache-Control",
        "Idempotency-Key",
        "Last-Event-ID",
        REQUEST_ID_HEADER,
    ]
    if settings.dev_auth_active:
        allowed_headers.append(DEV_USER_HEADER)
    # Body size is enforced while the body streams in (uploads + multipart overhead).
    app.add_middleware(
        BodySizeLimitMiddleware, max_bytes=settings.max_upload_mb * 1024 * 1024 + 64 * 1024
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=allowed_headers,
        expose_headers=[REQUEST_ID_HEADER, "Retry-After", "Content-Disposition"],
    )
    # Added last, so it is the outermost user middleware: every response,
    # including CORS preflights and unhandled errors, carries a request ID.
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(documents.router)
    app.include_router(research.router)
    app.include_router(system.router)
    return app


def _build_clerk_verifier(settings: Settings, http: httpx.AsyncClient) -> ClerkVerifier | None:
    """None when Clerk is not configured: bearer tokens are then always rejected."""
    if not (
        settings.clerk_issuer and settings.clerk_jwks_url and settings.clerk_authorized_parties
    ):
        return None
    jwks = JWKSCache(settings.clerk_jwks_url, http, ttl_seconds=settings.clerk_jwks_cache_seconds)
    return ClerkVerifier(
        issuer=settings.clerk_issuer,
        authorized_parties=settings.clerk_authorized_parties,
        jwks=jwks,
    )
