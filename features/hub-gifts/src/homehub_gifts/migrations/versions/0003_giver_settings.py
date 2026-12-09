"""A per-giver switch for reminders, in a table of its own.

The agent token reads no giver's plans by itself: ``/agent/status`` answers only for a giver
whose switch is on. New people start with it off. So reminders that already run keep
working, the owner starts with it on when they already have an active calendar.

Only a new table: no existing ``gifts_*`` row changes.

Revision ID: gifts0003
Revises: gifts0002
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "gifts0003"
down_revision: str | None = "gifts0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "gifts_settings",
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("core_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("nudges_on", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.execute(
        sa.text(
            "INSERT INTO gifts_settings (user_id, nudges_on, updated_at)"
            " SELECT u.id, :on, CURRENT_TIMESTAMP FROM core_users u"
            " WHERE u.role = 'owner' AND u.is_active = :on AND EXISTS ("
            "  SELECT 1 FROM gifts_calendars c"
            "  WHERE c.owner_user_id = u.id AND c.status = 'active')"
        ).bindparams(on=True)
    )


def downgrade() -> None:
    op.drop_table("gifts_settings")
