"""Calendar events remember every source that carries them (BEA + FRED dedupe).

Revision ID: trading0002
Revises: trading0001
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "trading0002"
down_revision: str | None = "trading0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_events = sa.table(
    "trading_calendar_events",
    sa.column("id", sa.Integer),
    sa.column("source", sa.String),
    sa.column("sources", sa.JSON),
)


def upgrade() -> None:
    with op.batch_alter_table("trading_calendar_events") as batch:
        batch.add_column(sa.Column("sources", sa.JSON, nullable=True))
    conn = op.get_bind()
    for row in conn.execute(sa.select(_events.c.id, _events.c.source)).all():
        conn.execute(_events.update().where(_events.c.id == row.id).values(sources=[row.source]))
    with op.batch_alter_table("trading_calendar_events") as batch:
        batch.alter_column("sources", existing_type=sa.JSON, nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("trading_calendar_events") as batch:
        batch.drop_column("sources")
