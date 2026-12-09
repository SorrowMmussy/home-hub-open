"""A parent with two children (one ON DELETE CASCADE).

Revision ID: fkr0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fkr0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("fkr",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fkr_parent",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(16), nullable=False),
    )
    op.create_table(
        "fkr_child_cascade",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "parent_id",
            sa.Integer,
            sa.ForeignKey("fkr_parent.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_table(
        "fkr_child_plain",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("fkr_parent.id"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("fkr_child_plain")
    op.drop_table("fkr_child_cascade")
    op.drop_table("fkr_parent")
