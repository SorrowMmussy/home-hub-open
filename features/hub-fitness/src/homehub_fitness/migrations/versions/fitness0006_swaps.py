"""Swaps the program remembers.

One new table; no existing table or row is touched. A row says "this member does
``replacement_id`` instead of ``exercise_id``": catalog ids only, found by ``user_id`` for
export and delete.

Revision ID: fitness0006
Revises: fitness0005
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0006"
down_revision: str | None = "fitness0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_exercise_swaps",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("exercise_id", sa.String(length=60), nullable=False),
        sa.Column("replacement_id", sa.String(length=60), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "exercise_id"),
    )


def downgrade() -> None:
    op.drop_table("fitness_exercise_swaps")
