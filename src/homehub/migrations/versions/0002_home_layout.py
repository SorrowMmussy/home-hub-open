"""Create the per-user Home layout table.

Starts empty on purpose: every user, existing ones included, begins with an empty Home and
adds widgets themselves.

Revision ID: core0002
Revises: core0001
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "core0002"
down_revision: str | None = "core0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "core_home_layouts",
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("core_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("widgets", sa.JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("core_home_layouts")
