"""Watch data.

One new member table; no existing table or row is touched. ``fitness_device_activities``: what
is kept of one recording from a watch (totals, the time in heart-rate zones, set and rest
times, the session it stands next to). The file itself, positions and per-second values are
never stored: there is no column for one. Found by ``user_id`` for export and delete. The
member's switch (``watch``) is a new key in ``fitness_members.settings``, a JSON column: no
schema change, and a row without the key reads as off.

Revision ID: fitness0010
Revises: fitness0009
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0010"
down_revision: str | None = "fitness0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_device_activities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=12), nullable=False),
        sa.Column("external_id", sa.String(length=64), nullable=False),
        sa.Column("device", sa.String(length=40), nullable=True),
        sa.Column("sport", sa.String(length=24), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("duration_s", sa.Integer(), nullable=False),
        sa.Column("moving_s", sa.Integer(), nullable=True),
        sa.Column("avg_hr", sa.Integer(), nullable=True),
        sa.Column("max_hr", sa.Integer(), nullable=True),
        sa.Column("kcal", sa.Integer(), nullable=True),
        sa.Column("zones", sa.JSON(), nullable=True),
        sa.Column("aerobic_te", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.Column("anaerobic_te", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.Column("load", sa.Integer(), nullable=True),
        sa.Column("sets", sa.JSON(), nullable=True),
        sa.Column("sets_n", sa.Integer(), nullable=False),
        sa.Column("avg_rest_s", sa.Integer(), nullable=True),
        sa.Column("workout_id", sa.Integer(), nullable=True),
        sa.Column("match", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "external_id", name="uq_fitness_device_activities_once"),
    )
    op.create_index(
        "ix_fitness_device_activities_user_start",
        "fitness_device_activities",
        ["user_id", "started_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_fitness_device_activities_user_start", table_name="fitness_device_activities")
    op.drop_table("fitness_device_activities")
