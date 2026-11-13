"""SQLAlchemy ORM models (docs/database-design.md).

Every model module is imported here so Alembic sees it via `Base.metadata`.
"""

from app.models.documents import (
    EMBEDDING_DIMENSIONS,
    Document,
    DocumentChunk,
    DocumentStatus,
    Source,
    SourceAvailability,
    SourceKind,
)
from app.models.identity import (
    AuthProvider,
    User,
    Workspace,
    WorkspaceKind,
    WorkspaceMembership,
    WorkspaceRole,
)
from app.models.jobs import EvaluationRun, Job, JobKind, JobStatus

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "AuthProvider",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "EvaluationRun",
    "Job",
    "JobKind",
    "JobStatus",
    "Source",
    "SourceAvailability",
    "SourceKind",
    "User",
    "Workspace",
    "WorkspaceKind",
    "WorkspaceMembership",
    "WorkspaceRole",
]
