"""Create fakescoped_notes and fakescoped_note_lines.

Revision ID: fakescoped0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fakescoped0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("fakescoped",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fakescoped_notes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "space_id",
            sa.Integer,
            sa.ForeignKey("core_spaces.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("done", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "fakescoped_note_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "space_id",
            sa.Integer,
            sa.ForeignKey("core_spaces.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "note_id",
            sa.Integer,
            sa.ForeignKey("fakescoped_notes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("text", sa.String(200), nullable=False),
        sa.Column("blob", sa.LargeBinary, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("fakescoped_note_lines")
    op.drop_table("fakescoped_notes")
