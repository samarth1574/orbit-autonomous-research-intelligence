"""Task phase and worker heartbeats.

Revision ID: 0004_lifecycle
Revises: 0003_research
Create Date: 2026-11-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_lifecycle"
down_revision: str | Sequence[str] | None = "0003_research"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PHASES = (
    "planning",
    "researching",
    "analysing",
    "verifying",
    "synthesizing",
    "validating",
    "finalizing",
)


def upgrade() -> None:
    op.add_column("research_tasks", sa.Column("phase", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_research_tasks_phase"),
        "research_tasks",
        "phase IS NULL OR phase IN (" + ", ".join(f"'{p}'" for p in PHASES) + ")",
    )
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(length=200), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("current_job_kind", sa.String(length=50), nullable=True),
        sa.Column("jobs_processed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("app_version", sa.String(length=50), nullable=False),
        sa.PrimaryKeyConstraint("worker_id", name=op.f("pk_worker_heartbeats")),
    )


def downgrade() -> None:
    op.drop_table("worker_heartbeats")
    op.drop_constraint(op.f("ck_research_tasks_phase"), "research_tasks", type_="check")
    op.drop_column("research_tasks", "phase")
