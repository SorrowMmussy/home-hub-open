"""How hard a session was.

``fitness_workouts.rpe``: the member's own answer to "how hard was it?" after a session, 1 to
10 (session RPE), null until answered. One
new null-able column; no row is rewritten. Effort per week is this number times the session's
minutes (``services/insights``).

Revision ID: fitness0012
Revises: fitness0011
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0012"
down_revision: str | None = "fitness0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fitness_workouts") as b:
        b.add_column(sa.Column("rpe", sa.SmallInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("fitness_workouts") as b:
        b.drop_column("rpe")
