"""Structured asks: question, options, kind and steps on chats and decisions, plus the owner's
answer to a chat (a relay script delivers it) and snoozing.

Revision ID: tasks0005
Revises: tasks0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "tasks0005"
down_revision: str | None = "tasks0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ASK = ("question", "context", "kind", "options", "steps", "price")
CHAT_ANSWER = (
    "answer_action",
    "answer_option",
    "answer_text",
    "answered_at",
    "answered_by",
    "delivered_at",
    "snoozed_until",
)


def upgrade() -> None:
    with op.batch_alter_table("tasks_chat") as batch:
        batch.add_column(sa.Column("question", sa.String(600), nullable=True))
        batch.add_column(sa.Column("context", sa.String(600), nullable=True))
        batch.add_column(sa.Column("kind", sa.String(10), nullable=True))
        batch.add_column(sa.Column("options", sa.JSON, nullable=True))
        batch.add_column(sa.Column("steps", sa.JSON, nullable=True))
        batch.add_column(sa.Column("price", sa.String(40), nullable=True))
        batch.add_column(sa.Column("answer_action", sa.String(12), nullable=True))
        batch.add_column(sa.Column("answer_option", sa.String(40), nullable=True))
        batch.add_column(sa.Column("answer_text", sa.String(2000), nullable=True))
        batch.add_column(sa.Column("answered_at", sa.DateTime, nullable=True))
        batch.add_column(sa.Column("answered_by", sa.String(40), nullable=True))
        batch.add_column(sa.Column("delivered_at", sa.DateTime, nullable=True))
        batch.add_column(sa.Column("snoozed_until", sa.DateTime, nullable=True))
    with op.batch_alter_table("tasks_rm_decision") as batch:
        batch.add_column(sa.Column("kind", sa.String(10), nullable=True))
        batch.add_column(sa.Column("option_details", sa.JSON, nullable=True))
        batch.add_column(sa.Column("steps", sa.JSON, nullable=True))
        batch.add_column(sa.Column("price", sa.String(40), nullable=True))
        batch.add_column(sa.Column("snoozed_until", sa.DateTime, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tasks_rm_decision") as batch:
        for name in ("kind", "option_details", "steps", "price", "snoozed_until"):
            batch.drop_column(name)
    with op.batch_alter_table("tasks_chat") as batch:
        for name in (*ASK, *CHAT_ANSWER):
            batch.drop_column(name)
