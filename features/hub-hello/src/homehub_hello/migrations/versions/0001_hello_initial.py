"""Create hello_note.

The first migration of a widget has ``down_revision = None`` and a branch label equal to the
module id; the Hub runs every widget's branch next to the core's.

Revision ID: hello0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "hello0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("hello",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "hello_note",
        sa.Column("id", sa.Integer, primary_key=True),
        # The foreign key to the core's spaces is written here only; models cannot name core tables.
        sa.Column("space_id", sa.Integer, sa.ForeignKey("core_spaces.id"), nullable=False),
        sa.Column("text", sa.String(200), nullable=False),
    )
    op.create_index("ix_hello_note_space_id", "hello_note", ["space_id"])


def downgrade() -> None:
    op.drop_index("ix_hello_note_space_id", table_name="hello_note")
    op.drop_table("hello_note")
