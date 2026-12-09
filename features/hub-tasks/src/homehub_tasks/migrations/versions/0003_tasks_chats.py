"""Open chats (``tasks_chat``), one picture or video per chat or decision (``tasks_media``) and a
chat link on decisions.

Revision ID: tasks0003
Revises: tasks0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "tasks0003"
down_revision: str | None = "tasks0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tasks_chat",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("waiting_on", sa.String(300), nullable=True),
        sa.Column("next", sa.String(300), nullable=True),
        sa.Column("chat_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "tasks_media",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner_kind", sa.String(16), nullable=False),
        sa.Column("owner_ref", sa.String(100), nullable=False),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("owner_kind IN ('chat','decision')"),
        sa.UniqueConstraint("owner_kind", "owner_ref"),
    )
    with op.batch_alter_table("tasks_rm_decision") as batch:
        batch.add_column(sa.Column("chat_url", sa.String(500), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tasks_rm_decision") as batch:
        batch.drop_column("chat_url")
    op.drop_table("tasks_media")
    op.drop_table("tasks_chat")
