"""Identity endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app.auth.dependencies import CurrentPrincipal
from app.schemas.auth import MeAuth, MeResponse, MeUser, MeWorkspace
from app.schemas.errors import ErrorResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/me", response_model=MeResponse, responses={401: {"model": ErrorResponse}})
async def me(principal: CurrentPrincipal) -> MeResponse:
    identity = principal.identity
    return MeResponse(
        user=MeUser(
            id=principal.user_id,
            display_name=identity.display_name,
            email=identity.email,
            avatar_url=identity.avatar_url,
        ),
        workspace=MeWorkspace(
            id=principal.workspace_id, name=principal.workspace_name, role=principal.role
        ),
        auth=MeAuth(provider=identity.provider.value),
    )
