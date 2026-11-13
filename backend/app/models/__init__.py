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
from app.models.research import (
    Citation,
    Claim,
    ClaimEvidenceLink,
    Conflict,
    ConflictMember,
    Evidence,
    GenerationMode,
    ProvenanceEdge,
    ProvenanceNode,
    ResearchEvent,
    ResearchMode,
    ResearchReport,
    ResearchStep,
    ResearchTask,
    TaskStatus,
    Verification,
    VerificationStatus,
)

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "AuthProvider",
    "Citation",
    "Claim",
    "ClaimEvidenceLink",
    "Conflict",
    "ConflictMember",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "EvaluationRun",
    "Evidence",
    "GenerationMode",
    "Job",
    "JobKind",
    "JobStatus",
    "ProvenanceEdge",
    "ProvenanceNode",
    "ResearchEvent",
    "ResearchMode",
    "ResearchReport",
    "ResearchStep",
    "ResearchTask",
    "Source",
    "SourceAvailability",
    "SourceKind",
    "TaskStatus",
    "User",
    "Verification",
    "VerificationStatus",
    "Workspace",
    "WorkspaceKind",
    "WorkspaceMembership",
    "WorkspaceRole",
]
