"""Identity value objects.

`WorkspaceScope` is the only way private data is addressed (ADR 0005). It is
built server-side from the verified identity; no client-supplied ID ever
participates.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.models.identity import AuthProvider


@dataclass(frozen=True)
class VerifiedIdentity:
    provider: AuthProvider
    external_id: str
    email: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None


@dataclass(frozen=True)
class WorkspaceScope:
    workspace_id: uuid.UUID
    user_id: uuid.UUID


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    workspace_id: uuid.UUID
    workspace_name: str
    role: str
    identity: VerifiedIdentity

    @property
    def scope(self) -> WorkspaceScope:
        return WorkspaceScope(workspace_id=self.workspace_id, user_id=self.user_id)
