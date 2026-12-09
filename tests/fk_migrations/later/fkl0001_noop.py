"""A later migration that adds a table and breaks nothing.

Revision ID: fkl0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fkl0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("fkl",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table("fkl_items", sa.Column("id", sa.Integer, primary_key=True))


def downgrade() -> None:
    op.drop_table("fkl_items")
