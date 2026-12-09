"""Dependencies: ``needs`` on parts and milestones, and the part a decision blocks.

Revision ID: tasks0004
Revises: tasks0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "tasks0004"
down_revision: str | None = "tasks0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks_rm_part") as batch:
        batch.add_column(sa.Column("needs", sa.JSON, nullable=True))
    with op.batch_alter_table("tasks_rm_milestone") as batch:
        batch.add_column(sa.Column("needs", sa.JSON, nullable=True))
    with op.batch_alter_table("tasks_rm_decision") as batch:
        batch.add_column(sa.Column("part_key", sa.String(40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tasks_rm_decision") as batch:
        batch.drop_column("part_key")
    with op.batch_alter_table("tasks_rm_milestone") as batch:
        batch.drop_column("needs")
    with op.batch_alter_table("tasks_rm_part") as batch:
        batch.drop_column("needs")
