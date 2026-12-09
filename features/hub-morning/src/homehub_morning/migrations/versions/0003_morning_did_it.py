"""The simple flow: ``morning_day.did_it`` holds the evening answer (yes, partly, no).

Revision ID: morning0003
Revises: morning0002

Nothing else changes: every table, column and row of the old ritual stays as it is, so old days
keep reading. The answer is checked by the API, not by the database: a plain ``ADD COLUMN`` keeps
the table's other checks without a rebuild.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "morning0003"
down_revision: str | None = "morning0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("morning_day", sa.Column("did_it", sa.String(8), nullable=True))


def downgrade() -> None:
    op.drop_column("morning_day", "did_it")
