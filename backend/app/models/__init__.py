"""SQLAlchemy ORM models (docs/database-design.md).

Every model module is imported here so Alembic sees it via `Base.metadata`.
"""

from app.models.identity import (
    AuthProvider,
    User,
    Workspace,
    WorkspaceKind,
    WorkspaceMembership,
    WorkspaceRole,
)

__all__ = [
    "AuthProvider",
    "User",
    "Workspace",
    "WorkspaceKind",
    "WorkspaceMembership",
    "WorkspaceRole",
]
