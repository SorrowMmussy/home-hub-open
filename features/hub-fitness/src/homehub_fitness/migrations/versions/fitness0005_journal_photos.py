"""Journal notes, progress photos, members' exercise words, the bot's posts.

New tables only; no existing table or row is touched. ``body``, ``caption`` and the photo files
are sealed (``crypto.py``); ``key_id`` names the key.

Revision ID: fitness0005
Revises: fitness0004
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0005"
down_revision: str | None = "fitness0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_journal",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("body", sa.LargeBinary(), nullable=False),
        sa.Column("key_id", sa.String(length=16), nullable=False),
        sa.Column("source_chat_id", sa.BigInteger(), nullable=True),
        sa.Column("source_message_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "source_chat_id", "source_message_id", name="uq_fitness_journal_source"
        ),
    )
    op.create_index(
        "ix_fitness_journal_user_date", "fitness_journal", ["user_id", "date"], unique=False
    )
    op.create_table(
        "fitness_photos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("file", sa.String(length=40), nullable=False),
        sa.Column("bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("tg_file_unique_id", sa.String(length=64), nullable=True),
        sa.Column("caption", sa.LargeBinary(), nullable=True),
        sa.Column("key_id", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "tg_file_unique_id", name="uq_fitness_photos_file"),
    )
    op.create_index(
        "ix_fitness_photos_user_date", "fitness_photos", ["user_id", "date"], unique=False
    )
    op.create_table(
        "fitness_member_aliases",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("alias", sa.String(length=80), nullable=False),
        sa.Column("exercise_id", sa.String(length=60), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "alias"),
    )
    op.create_table(
        "fitness_bot_posts",
        sa.Column("key", sa.String(length=96), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("fitness_bot_posts")
    op.drop_table("fitness_member_aliases")
    op.drop_index("ix_fitness_photos_user_date", table_name="fitness_photos")
    op.drop_table("fitness_photos")
    op.drop_index("ix_fitness_journal_user_date", table_name="fitness_journal")
    op.drop_table("fitness_journal")
