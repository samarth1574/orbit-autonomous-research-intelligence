"""Async engine and session lifecycle.

The engine is created lazily at application startup (no connection is opened
until first use) and disposed at shutdown. Request handlers get a session per
request via `get_session`; the session is always closed, and rolled back if the
handler raised.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings

logger = logging.getLogger("orbit.db")


class Database:
    def __init__(self, settings: Settings) -> None:
        self._timeout = settings.db_connect_timeout_seconds
        self.engine: AsyncEngine = create_async_engine(
            settings.sqlalchemy_url(),
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_pre_ping=True,
            pool_timeout=settings.db_connect_timeout_seconds,
            connect_args={"connect_timeout": settings.db_connect_timeout_seconds},
        )
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def ping(self) -> bool:
        """True if `SELECT 1` succeeds within the timeout. Logs the failure type only."""
        try:
            async with asyncio.timeout(self._timeout):
                async with self.engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
        except Exception as exc:  # readiness must never raise
            # The exception message can contain host names; log the type only.
            logger.warning("database ping failed", extra={"error_type": type(exc).__name__})
            return False
        return True

    async def dispose(self) -> None:
        await self.engine.dispose()


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    database: Database = request.app.state.database
    async with database.sessionmaker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
