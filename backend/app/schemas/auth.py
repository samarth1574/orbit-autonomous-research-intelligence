"""`GET /api/auth/me` response (docs/api-design.md §3)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel


class MeUser(BaseModel):
    id: uuid.UUID
    display_name: str | None
    email: str | None
    avatar_url: str | None


class MeWorkspace(BaseModel):
    id: uuid.UUID
    name: str
    role: str


class MeAuth(BaseModel):
    provider: Literal["clerk", "dev"]


class MeResponse(BaseModel):
    user: MeUser
    workspace: MeWorkspace
    auth: MeAuth
