"""Provisioning, /api/auth/me and per-user workspace separation."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.auth.principal import VerifiedIdentity
from app.models.identity import AuthProvider, User, Workspace, WorkspaceMembership
from app.services.identity import provision_principal
from tests.db.conftest import as_user

pytestmark = pytest.mark.db

ALICE = VerifiedIdentity(
    provider=AuthProvider.DEV, external_id="dev-alice", display_name="dev-alice"
)


async def _count(session: AsyncSession, model: type[object]) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_provisioning_is_idempotent(db_session: AsyncSession) -> None:
    first = await provision_principal(db_session, ALICE)
    second = await provision_principal(db_session, ALICE)
    assert first.user_id == second.user_id
    assert first.workspace_id == second.workspace_id
    assert first.role == "owner"
    assert await _count(db_session, User) == 1
    assert await _count(db_session, Workspace) == 1
    assert await _count(db_session, WorkspaceMembership) == 1


async def test_concurrent_first_logins_create_exactly_one_of_each(migrated_database: str) -> None:
    engines = [create_async_engine(migrated_database, poolclass=NullPool) for _ in range(5)]
    sessions = [AsyncSession(engine, expire_on_commit=False) for engine in engines]
    try:
        principals = await asyncio.gather(*(provision_principal(s, ALICE) for s in sessions))
        assert len({p.user_id for p in principals}) == 1
        assert len({p.workspace_id for p in principals}) == 1
        async with AsyncSession(engines[0]) as check:
            assert await _count(check, User) == 1
            assert await _count(check, Workspace) == 1
            assert await _count(check, WorkspaceMembership) == 1
    finally:
        for session in sessions:
            await session.close()
        for engine in engines:
            await engine.dispose()


def test_me_provisions_and_describes_the_caller(db_client: TestClient) -> None:
    response = db_client.get("/api/auth/me", headers=as_user("dev-alice"))
    assert response.status_code == 200
    body = response.json()
    assert body["auth"] == {"provider": "dev"}
    assert body["user"]["display_name"] == "dev-alice"
    assert body["workspace"]["role"] == "owner"
    again = db_client.get("/api/auth/me", headers=as_user("dev-alice")).json()
    assert again["workspace"]["id"] == body["workspace"]["id"]


def test_each_user_gets_a_separate_workspace(db_client: TestClient) -> None:
    alice = db_client.get("/api/auth/me", headers=as_user("dev-alice")).json()
    bob = db_client.get("/api/auth/me", headers=as_user("dev-bob")).json()
    assert alice["user"]["id"] != bob["user"]["id"]
    assert alice["workspace"]["id"] != bob["workspace"]["id"]


def test_me_requires_authentication(db_client: TestClient) -> None:
    assert db_client.get("/api/auth/me").status_code == 401


def test_readiness_is_ok_against_a_live_database(db_client: TestClient) -> None:
    response = db_client.get("/api/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
