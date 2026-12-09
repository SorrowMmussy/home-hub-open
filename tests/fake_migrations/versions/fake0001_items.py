"""Create fake_items.

Revision ID: fake0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fake0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("fake",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table("fake_items", sa.Column("id", sa.Integer, primary_key=True))


def downgrade() -> None:
    op.drop_table("fake_items")
