"""Roadmaps: projects, milestones, parts, items, decisions, proof images and history.

Revision ID: tasks0002
Revises: tasks0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "tasks0002"
down_revision: str | None = "tasks0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "tasks_rm_event",
    "tasks_rm_proof_image",
    "tasks_rm_decision",
    "tasks_rm_item",
    "tasks_rm_part",
    "tasks_rm_milestone",
    "tasks_rm_project",
)


def _project_fk() -> sa.Column[int]:
    return sa.Column(
        "project_id",
        sa.Integer,
        sa.ForeignKey("tasks_rm_project.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "tasks_rm_project",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String(40), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(600), nullable=True),
        sa.Column("repo_url", sa.String(500), nullable=True),
        sa.Column("next", sa.String(300), nullable=True),
        sa.Column("archived", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "tasks_rm_milestone",
        sa.Column("id", sa.Integer, primary_key=True),
        _project_fk(),
        sa.Column("code", sa.String(12), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("exit", sa.String(300), nullable=True),
        sa.Column("exit_met_at", sa.DateTime, nullable=True),
        sa.Column("status_override", sa.String(16), nullable=True),
        sa.Column("proof_text", sa.String(300), nullable=True),
        sa.Column("removed_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("project_id", "code"),
        sa.CheckConstraint(
            "status_override IS NULL OR status_override IN ('not_started','in_progress','done')"
        ),
    )
    op.create_table(
        "tasks_rm_part",
        sa.Column("id", sa.Integer, primary_key=True),
        _project_fk(),
        sa.Column(
            "milestone_id",
            sa.Integer,
            sa.ForeignKey("tasks_rm_milestone.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=True),
        sa.Column("waiting_on", sa.String(300), nullable=True),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("lane", sa.String(80), nullable=True),
        sa.Column("lane_state", sa.String(16), nullable=True),
        sa.Column("proof_text", sa.String(300), nullable=True),
        sa.Column("done_at", sa.DateTime, nullable=True),
        sa.Column("removed_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("project_id", "key"),
        sa.CheckConstraint("status IS NULL OR status IN ('idle','in_progress','stuck','done')"),
        sa.CheckConstraint("lane_state IS NULL OR lane_state IN ('checked','running','queued')"),
    )
    op.create_table(
        "tasks_rm_item",
        sa.Column("id", sa.Integer, primary_key=True),
        _project_fk(),
        sa.Column(
            "part_id",
            sa.Integer,
            sa.ForeignKey("tasks_rm_part.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("link", sa.String(500), nullable=True),
        sa.Column("done_at", sa.DateTime, nullable=True),
        sa.Column("done_by", sa.String(80), nullable=True),
        sa.UniqueConstraint("project_id", "key"),
        sa.CheckConstraint("status IN ('open','done','dropped')"),
    )
    op.create_table(
        "tasks_rm_decision",
        sa.Column("id", sa.Integer, primary_key=True),
        _project_fk(),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("question", sa.String(600), nullable=False),
        sa.Column("context", sa.String(600), nullable=True),
        sa.Column("options", sa.JSON, nullable=False),
        sa.Column("default_option", sa.Integer, nullable=False, server_default="0"),
        sa.Column("meanwhile", sa.String(600), nullable=True),
        sa.Column("asked_by", sa.String(80), nullable=False, server_default="agent"),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("answered_at", sa.DateTime, nullable=True),
        sa.Column("answer", sa.String(600), nullable=True),
        sa.Column("answer_option", sa.Integer, nullable=True),
        sa.Column("answered_by", sa.String(80), nullable=True),
        sa.Column("seen_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("project_id", "key"),
    )
    op.create_table(
        "tasks_rm_proof_image",
        sa.Column("id", sa.Integer, primary_key=True),
        _project_fk(),
        sa.Column("owner_kind", sa.String(16), nullable=False),
        sa.Column("owner_id", sa.Integer, nullable=False),
        sa.Column("label", sa.String(40), nullable=True),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("owner_kind IN ('part','milestone')"),
    )
    op.create_index(
        "ix_tasks_rm_proof_image_owner", "tasks_rm_proof_image", ["owner_kind", "owner_id"]
    )
    op.create_table(
        "tasks_rm_event",
        sa.Column("id", sa.Integer, primary_key=True),
        _project_fk(),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("by", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("ref_kind", sa.String(16), nullable=False),
        sa.Column("ref", sa.String(40), nullable=False),
        sa.Column("detail", sa.String(300), nullable=True),
    )
    op.create_index("ix_tasks_rm_event_project_at", "tasks_rm_event", ["project_id", "id"])


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
