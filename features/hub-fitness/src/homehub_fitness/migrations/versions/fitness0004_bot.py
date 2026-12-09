"""The Telegram bot's tables: chats, state, link codes, outbox, dialogs, actions.

New tables only; no existing table or row is touched.

Revision ID: fitness0004
Revises: fitness0003
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0004"
down_revision: str | None = "fitness0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_bot_chats",
        sa.Column("chat_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("title", sa.String(length=128), nullable=True),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("announce_prs", sa.Boolean(), nullable=False),
        sa.Column("weekly_summary", sa.Boolean(), nullable=False),
        sa.Column("added_by", sa.Integer(), nullable=True),
        sa.Column("added_at", sa.DateTime(), nullable=False),
        sa.Column("left_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("chat_id"),
    )
    op.create_table(
        "fitness_bot_state",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "fitness_bot_link_codes",
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("core_user_id", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("code_hash"),
    )
    op.create_index(
        "ix_fitness_bot_link_codes_core_user_id",
        "fitness_bot_link_codes",
        ["core_user_id"],
        unique=False,
    )
    op.create_table(
        "fitness_bot_outbox",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("method", sa.String(length=24), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=120), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fitness_bot_outbox_sent", "fitness_bot_outbox", ["sent_at"], unique=False)
    op.create_table(
        "fitness_bot_dialogs",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("step", sa.String(length=24), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "fitness_bot_actions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("reply_message_id", sa.BigInteger(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("undone_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chat_id", "message_id", name="uq_fitness_bot_actions_source"),
    )
    op.create_index("ix_fitness_bot_actions_user", "fitness_bot_actions", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_fitness_bot_actions_user", table_name="fitness_bot_actions")
    op.drop_table("fitness_bot_actions")
    op.drop_table("fitness_bot_dialogs")
    op.drop_index("ix_fitness_bot_outbox_sent", table_name="fitness_bot_outbox")
    op.drop_table("fitness_bot_outbox")
    op.drop_index("ix_fitness_bot_link_codes_core_user_id", table_name="fitness_bot_link_codes")
    op.drop_table("fitness_bot_link_codes")
    op.drop_table("fitness_bot_state")
    op.drop_table("fitness_bot_chats")
