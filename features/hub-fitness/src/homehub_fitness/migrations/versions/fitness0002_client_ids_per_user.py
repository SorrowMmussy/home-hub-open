"""Client ids are unique per user (meal logs, workouts) and per exercise (sets), not globally.

A global unique key let one user claim another's (guessable) set id in advance and
turned a reused log id into a 500.

Revision ID: fitness0002
Revises: fitness0001
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0002"
down_revision: str | None = "fitness0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# table -> (new constraint name, columns that scope client_id)
SCOPES = {
    "fitness_meal_logs": ("uq_fitness_meal_logs_client", ["user_id"]),
    "fitness_workouts": ("uq_fitness_workouts_client", ["user_id"]),
    "fitness_workout_sets": ("uq_fitness_workout_sets_client", ["workout_exercise_id"]),
}
# SQLite reflects fitness0001's unnamed constraints without a name; batch mode names them
# with this convention so they can be dropped.
CONVENTION = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def _old_name(table: str) -> str:
    for uq in sa.inspect(op.get_bind()).get_unique_constraints(table):
        if uq["column_names"] == ["client_id"] and uq["name"]:
            return str(uq["name"])
    return f"uq_{table}_client_id"


def upgrade() -> None:
    for table, (name, scope) in SCOPES.items():
        old = _old_name(table)
        with op.batch_alter_table(table, naming_convention=CONVENTION) as b:
            b.drop_constraint(old, type_="unique")
            b.create_unique_constraint(name, [*scope, "client_id"])


def downgrade() -> None:
    for table, (name, _scope) in SCOPES.items():
        with op.batch_alter_table(table, naming_convention=CONVENTION) as b:
            b.drop_constraint(name, type_="unique")
            b.create_unique_constraint(f"uq_{table}_client_id", ["client_id"])
