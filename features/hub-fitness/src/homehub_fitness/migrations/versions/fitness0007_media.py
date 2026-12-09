"""Exercise media.

Two new global tables; no existing table or row is touched. ``fitness_media_status``: what the
weekly link check last heard of each exercise's video. ``fitness_bot_files``: the Telegram
``file_id`` of a catalog picture, so it is uploaded once. Catalog ids and Telegram file ids
only; neither belongs to a member (``account.GLOBAL_TABLES``).

Revision ID: fitness0007
Revises: fitness0006
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0007"
down_revision: str | None = "fitness0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_media_status",
        sa.Column("exercise_id", sa.String(length=60), nullable=False),
        sa.Column("video_id", sa.String(length=11), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=True),
        sa.Column("fails", sa.Integer(), nullable=False),
        sa.Column("code", sa.Integer(), nullable=True),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("exercise_id"),
    )
    op.create_table(
        "fitness_bot_files",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("file_id", sa.String(length=200), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )


def downgrade() -> None:
    op.drop_table("fitness_bot_files")
    op.drop_table("fitness_media_status")
