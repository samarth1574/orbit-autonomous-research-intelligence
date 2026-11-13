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

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import health
from app.core.config import Settings, ensure_safe_configuration, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.db.session import Database

logger = logging.getLogger("orbit.app")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    ensure_safe_configuration(settings)  # refuses unsafe config before anything starts
    configure_logging(settings.log_level)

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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER, "Last-Event-ID"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    # Added last, so it is the outermost user middleware: every response,
    # including CORS preflights and unhandled errors, carries a request ID.
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(health.router)
    return app
