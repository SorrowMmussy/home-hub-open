"""Leaves a child pointing at a parent that does not exist.

Revision ID: fkb0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fkb0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("fkb",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table("fkb_parent", sa.Column("id", sa.Integer, primary_key=True))
    op.create_table(
        "fkb_child",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("secret", sa.String(32)),
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("fkb_parent.id")),
    )
    op.execute("INSERT INTO fkb_child (id, secret, parent_id) VALUES (1, 'row-secret-xyz', 999)")


def downgrade() -> None:
    op.drop_table("fkb_child")
    op.drop_table("fkb_parent")
