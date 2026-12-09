"""The owner's nights from Garmin's Personal API.

One new member table, ``fitness_device_days``: per member and calendar date (the day the
member woke up) the night's sleep and HRV and the day's resting heart rate, Body Battery and
stress, each null-able. Only the member whose key the bot holds ever has rows. Found by
``user_id`` for export and delete.

``fitness_device_activities.source`` grows from 12 to 16 characters: the second source,
``garmin_personal``, has 15. No row is changed (SQLite copies the table in batch mode; its
unique key and index are kept).

Revision ID: fitness0011
Revises: fitness0010
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0011"
down_revision: str | None = "fitness0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_device_days",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("sleep_min", sa.Integer(), nullable=True),
        sa.Column("hrv_ms", sa.Integer(), nullable=True),
        sa.Column("resting_hr", sa.Integer(), nullable=True),
        sa.Column("body_battery_high", sa.Integer(), nullable=True),
        sa.Column("body_battery_low", sa.Integer(), nullable=True),
        sa.Column("stress_avg", sa.Integer(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "date"),
    )
    with op.batch_alter_table("fitness_device_activities") as b:
        b.alter_column(
            "source",
            existing_type=sa.String(length=12),
            type_=sa.String(length=16),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("fitness_device_activities") as b:
        b.alter_column(
            "source",
            existing_type=sa.String(length=16),
            type_=sa.String(length=12),
            existing_nullable=False,
        )
    op.drop_table("fitness_device_days")
