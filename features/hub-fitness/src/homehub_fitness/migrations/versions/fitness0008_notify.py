"""Tomorrow's workout.

Two new member tables; no existing table or row is touched. ``fitness_notify``: a member's
notification choices (off until they opt in). ``fitness_previews``: what was sent or decided for
one member, day and channel, once. Ids, dates and codes only; never a message body. Both are
found by ``user_id`` for export and delete.

Revision ID: fitness0008
Revises: fitness0007
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0008"
down_revision: str | None = "fitness0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_notify",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("tz", sa.String(length=40), nullable=True),
        sa.Column("preview", sa.String(length=8), nullable=False),
        sa.Column("preview_time", sa.String(length=5), nullable=False),
        sa.Column("cards", sa.String(length=4), nullable=False),
        sa.Column("recap", sa.Boolean(), nullable=False),
        sa.Column("ask_effort", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "fitness_previews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("for_date", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(length=8), nullable=False),
        sa.Column("state", sa.String(length=8), nullable=False),
        sa.Column("reason", sa.String(length=24), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("message_ids", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "for_date", "channel", name="uq_fitness_previews_once"),
    )
    op.create_index("ix_fitness_previews_claimed", "fitness_previews", ["claimed_at"])


def downgrade() -> None:
    op.drop_index("ix_fitness_previews_claimed", table_name="fitness_previews")
    op.drop_table("fitness_previews")
    op.drop_table("fitness_notify")
