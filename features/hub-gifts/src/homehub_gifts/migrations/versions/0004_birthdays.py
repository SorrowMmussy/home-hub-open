"""Birthdays: the people a giver buys a birthday gift for, and one row per person per year.

Only additions: two new tables, and four columns on ``gifts_settings`` (the per-giver row that
has been unused since the reminders went). No existing row changes; the columns come with
defaults, so the rows gifts0003 made keep working.

- ``gifts_persons``: name, group, birthday (day and month, the year only when known), star,
  ideas note, and the "Gift?" switch.
- ``gifts_person_years``: keyed ``(person_id, year)``: the gift and whether it is bought. The year
  is the year of the birthday itself; earlier years are the history.

Revision ID: gifts0004
Revises: gifts0003
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "gifts0004"
down_revision: str | None = "gifts0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SETTINGS_COLUMNS = ("window_days", "star_window_days", "home_groups", "timezone")


def upgrade() -> None:
    op.create_table(
        "gifts_persons",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "owner_user_id",
            sa.Integer,
            sa.ForeignKey("core_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("person_group", sa.String(8), nullable=False),
        sa.Column("birth_month", sa.Integer, nullable=False),
        sa.Column("birth_day", sa.Integer, nullable=False),
        sa.Column("birth_year", sa.Integer, nullable=True),
        sa.Column("starred", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("gift_on", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("ideas", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("person_group IN ('family','friends','other')"),
        sa.CheckConstraint("birth_month BETWEEN 1 AND 12"),
        sa.CheckConstraint("birth_day BETWEEN 1 AND 31"),
    )
    op.create_index("ix_gifts_persons_owner_user_id", "gifts_persons", ["owner_user_id"])

    op.create_table(
        "gifts_person_years",
        sa.Column(
            "person_id",
            sa.Integer,
            sa.ForeignKey("gifts_persons.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("year", sa.Integer, primary_key=True),
        sa.Column("gift", sa.String(300), nullable=True),
        sa.Column("bought", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    op.add_column(
        "gifts_settings",
        sa.Column("window_days", sa.Integer, nullable=False, server_default="30"),
    )
    op.add_column(
        "gifts_settings",
        sa.Column("star_window_days", sa.Integer, nullable=False, server_default="180"),
    )
    op.add_column(
        "gifts_settings",
        sa.Column(
            "home_groups", sa.String(32), nullable=False, server_default="family,friends,other"
        ),
    )
    op.add_column(
        "gifts_settings",
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Europe/Vilnius"),
    )


def downgrade() -> None:
    with op.batch_alter_table("gifts_settings") as batch:
        for column in SETTINGS_COLUMNS:
            batch.drop_column(column)
    op.drop_table("gifts_person_years")
    op.drop_index("ix_gifts_persons_owner_user_id", "gifts_persons")
    op.drop_table("gifts_persons")
