"""Idempotent user + personal workspace provisioning (database-design §3).

Safe under concurrent first logins: every insert is `ON CONFLICT`, and the
workspace is re-read after its insert so a racing request sees the winner.
"""

from __future__ import annotations

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, VerifiedIdentity
from app.db.base import new_id
from app.models.identity import User, Workspace, WorkspaceKind, WorkspaceMembership, WorkspaceRole


async def provision_principal(session: AsyncSession, identity: VerifiedIdentity) -> Principal:
    user_insert = insert(User).values(
        id=new_id(),
        auth_provider=identity.provider.value,
        external_id=identity.external_id,
        email=identity.email,
        display_name=identity.display_name,
        avatar_url=identity.avatar_url,
    )
    user_upsert = user_insert.on_conflict_do_update(
        index_elements=[User.auth_provider, User.external_id],
        set_={
            "last_seen_at": func.now(),
            "email": func.coalesce(user_insert.excluded.email, User.email),
            "display_name": func.coalesce(user_insert.excluded.display_name, User.display_name),
            "avatar_url": func.coalesce(user_insert.excluded.avatar_url, User.avatar_url),
        },
    ).returning(User.id)
    user_id = (await session.execute(user_upsert)).scalar_one()

    label = identity.display_name or identity.external_id
    await session.execute(
        insert(Workspace)
        .values(
            id=new_id(),
            name=f"{label} — personal",
            kind=WorkspaceKind.PERSONAL.value,
            owner_user_id=user_id,
        )
        .on_conflict_do_nothing(
            index_elements=[Workspace.owner_user_id], index_where=text("kind = 'personal'")
        )
    )
    workspace = (
        await session.execute(
            select(Workspace).where(
                Workspace.owner_user_id == user_id,
                Workspace.kind == WorkspaceKind.PERSONAL.value,
            )
        )
    ).scalar_one()

    await session.execute(
        insert(WorkspaceMembership)
        .values(workspace_id=workspace.id, user_id=user_id, role=WorkspaceRole.OWNER.value)
        .on_conflict_do_nothing()
    )
    role = (
        await session.execute(
            select(WorkspaceMembership.role).where(
                WorkspaceMembership.workspace_id == workspace.id,
                WorkspaceMembership.user_id == user_id,
            )
        )
    ).scalar_one()
    await session.commit()

    return Principal(
        user_id=user_id,
        workspace_id=workspace.id,
        workspace_name=workspace.name,
        role=role,
        identity=identity,
    )
