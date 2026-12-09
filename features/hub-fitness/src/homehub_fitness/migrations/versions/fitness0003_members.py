"""Members and the audit log.

A member is one person with fitness data: a Hub login, a Telegram id, or both. Every existing
``user_id`` keeps its value and now means "member id"; a Hub user's member id is their core
user id. So the backfill only inserts one member row per user id already in use. No existing
table or row is touched: no ``user_id`` column is written, no constraint changes.

Revision ID: fitness0003
Revises: fitness0002
Create Date: 2026-11-28
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0003"
down_revision: str | None = "fitness0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The 13 tables that carry user_id at fitness0002 (frozen here: later tables are not this
# migration's business).
USER_TABLES = (
    "fitness_profiles",
    "fitness_targets",
    "fitness_meal_plans",
    "fitness_meal_logs",
    "fitness_weights",
    "fitness_prices",
    "fitness_week_prefs",
    "fitness_availability",
    "fitness_shopping_states",
    "fitness_programs",
    "fitness_workouts",
    "fitness_exercise_prefs",
    "fitness_suggestions",
)
SETTINGS_OFF = dict.fromkeys(
    ("announce_prs", "weekly_summary", "llm_text", "llm_photos", "coach"), False
)


def upgrade() -> None:
    members = op.create_table(
        "fitness_members",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("core_user_id", sa.Integer(), nullable=True),
        sa.Column("tg_user_id", sa.BigInteger(), nullable=True),
        sa.Column("tg_username", sa.String(length=64), nullable=True),
        sa.Column("display_name", sa.String(length=64), nullable=True),
        sa.Column("role", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("consent_at", sa.DateTime(), nullable=True),
        sa.Column("consent_version", sa.String(length=12), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("left_at", sa.DateTime(), nullable=True),
        sa.Column("delete_after", sa.Date(), nullable=True),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("can_dm", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("core_user_id", name="uq_fitness_members_core_user"),
        sa.UniqueConstraint("tg_user_id", name="uq_fitness_members_tg_user"),
    )
    op.create_index(
        "uq_fitness_members_owner",
        "fitness_members",
        ["role"],
        unique=True,
        sqlite_where=sa.text("role = 'owner'"),
        postgresql_where=sa.text("role = 'owner'"),
    )
    op.create_table(
        "fitness_audit",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=True),
        sa.Column("chat_id", sa.BigInteger(), nullable=True),
        sa.Column("detail", sa.String(length=120), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fitness_audit_at", "fitness_audit", ["at"], unique=False)
    op.create_index("ix_fitness_audit_subject", "fitness_audit", ["subject_id"], unique=False)

    user_id = sa.column("user_id", sa.Integer())
    used = sa.union(
        *(
            sa.select(user_id).select_from(sa.table(t)).where(user_id.is_not(None))
            for t in USER_TABLES
        )
    )
    ids = sorted(int(i) for i in op.get_bind().execute(used).scalars())
    now = datetime.now(UTC).replace(tzinfo=None)
    rows = [
        {
            "id": i,
            "core_user_id": i,
            "role": "member",
            "status": "active",
            "settings": SETTINGS_OFF,
            "can_dm": False,
            "created_at": now,
            "updated_at": now,
        }
        for i in ids
    ]
    if rows:
        op.bulk_insert(members, rows)


def downgrade() -> None:
    op.drop_index("ix_fitness_audit_subject", table_name="fitness_audit")
    op.drop_index("ix_fitness_audit_at", table_name="fitness_audit")
    op.drop_table("fitness_audit")
    op.drop_index("uq_fitness_members_owner", table_name="fitness_members")
    op.drop_table("fitness_members")
