"""Create the morning tables: settings, day, item, mit.

Revision ID: morning0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "morning0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("morning",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "morning_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("wake_time", sa.String(5), nullable=False),
        sa.Column("work_start", sa.String(5), nullable=False),
        sa.Column("work_end", sa.String(5), nullable=False),
        sa.Column("peak", sa.String(8), nullable=False),
        sa.Column("peak_start", sa.String(5), nullable=False),
        sa.Column("peak_end", sa.String(5), nullable=False),
        sa.Column("focus_hours", sa.Float, nullable=False),
        sa.Column("buffer_min", sa.Integer, nullable=False),
        sa.Column("nudge_morning", sa.String(5), nullable=True),
        sa.Column("nudge_evening", sa.String(5), nullable=True),
        sa.Column("tags", sa.String(200), nullable=False),
        sa.Column("show_win", sa.Boolean, nullable=False),
        sa.Column("show_brain_dump", sa.Boolean, nullable=False),
        sa.Column("show_if_then", sa.Boolean, nullable=False),
        sa.Column("show_timebox", sa.Boolean, nullable=False),
        sa.Column("show_intention", sa.Boolean, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=True),
        sa.CheckConstraint("id = 1"),
    )
    op.create_table(
        "morning_day",
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("step", sa.String(16), nullable=True),
        sa.Column("started_at", sa.DateTime, nullable=True),
        sa.Column("committed_at", sa.DateTime, nullable=True),
        sa.Column("duration_s", sa.Integer, nullable=True),
        sa.Column("evening_done_at", sa.DateTime, nullable=True),
        sa.Column("sleep_hours", sa.Float, nullable=True),
        sa.Column("sleep_quality", sa.SmallInteger, nullable=True),
        sa.Column("energy", sa.SmallInteger, nullable=True),
        sa.Column("mood", sa.SmallInteger, nullable=True),
        sa.Column("win_yesterday", sa.String(200), nullable=True),
        sa.Column("if_then_when", sa.String(200), nullable=True),
        sa.Column("if_then_obstacle", sa.String(200), nullable=True),
        sa.Column("if_then_action", sa.String(200), nullable=True),
        sa.Column("intention_prompt", sa.String(16), nullable=True),
        sa.Column("intention_text", sa.String(300), nullable=True),
        sa.Column("good_thing", sa.String(300), nullable=True),
        sa.Column("lesson", sa.String(300), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=True),
        sa.CheckConstraint("mode IN ('full','short')"),
        sa.CheckConstraint("sleep_quality BETWEEN 1 AND 5"),
        sa.CheckConstraint("energy BETWEEN 1 AND 5"),
        sa.CheckConstraint("mood BETWEEN 1 AND 5"),
    )
    op.create_table(
        "morning_item",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("tag", sa.String(20), nullable=True),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.Column("done_at", sa.DateTime, nullable=True),
        sa.CheckConstraint(
            "state IN ('inbox','later','planned','next','leftover','done','dropped')",
        ),
    )
    op.create_index("ix_morning_item_state", "morning_item", ["state"])
    op.create_table(
        "morning_mit",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column(
            "item_id",
            sa.Integer,
            sa.ForeignKey("morning_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rank", sa.SmallInteger, nullable=False),
        sa.Column("estimate_min", sa.Integer, nullable=True),
        sa.Column("timebox_start", sa.String(5), nullable=True),
        sa.Column("outcome", sa.String(8), nullable=True),
        sa.Column("actual_min", sa.Integer, nullable=True),
        sa.Column("timer_started_at", sa.DateTime, nullable=True),
        sa.Column("done_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("date", "item_id"),
        sa.CheckConstraint("rank BETWEEN 1 AND 3"),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('done','missed')"),
    )
    op.create_index("ix_morning_mit_date", "morning_mit", ["date"])


def downgrade() -> None:
    op.drop_index("ix_morning_mit_date", "morning_mit")
    op.drop_table("morning_mit")
    op.drop_index("ix_morning_item_state", "morning_item")
    op.drop_table("morning_item")
    op.drop_table("morning_day")
    op.drop_table("morning_settings")
