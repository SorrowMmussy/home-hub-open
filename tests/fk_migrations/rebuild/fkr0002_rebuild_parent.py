"""Rebuild the parent in batch mode (copy, drop, rename), like a module adding NOT NULL space_id.

Revision ID: fkr0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fkr0002"
down_revision: str | None = "fkr0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fkr_parent", recreate="always") as batch:
        batch.add_column(sa.Column("space_id", sa.Integer, nullable=False, server_default="1"))
        batch.alter_column("name", type_=sa.String(32))


def downgrade() -> None:
    with op.batch_alter_table("fkr_parent", recreate="always") as batch:
        batch.drop_column("space_id")
