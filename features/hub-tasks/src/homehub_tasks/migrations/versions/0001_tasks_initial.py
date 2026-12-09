"""Create tasks_task; import rows from the prototype's ``tasks`` table when present.

The import skips the leftover test row titled 'verify' (as the prototype's own migration did)
and maps the legacy 'todo' status to 'queued'.

Revision ID: tasks0001
Revises:
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "tasks0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("tasks",)
depends_on: str | Sequence[str] | None = None


def _when(value: object) -> datetime:
    return datetime.fromisoformat(str(value)).replace(tzinfo=None)


def upgrade() -> None:
    table = op.create_table(
        "tasks_task",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("detail", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("status IN ('queued','doing','done','failed')"),
    )
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("tasks"):
        return
    legacy = sa.Table("tasks", sa.MetaData(), autoload_with=bind)
    have = set(legacy.c.keys())
    imported = []
    for row in bind.execute(sa.select(legacy).where(legacy.c.title != "verify")).mappings():
        created = row["created_at"]
        updated = (row["updated_at"] if "updated_at" in have else None) or created
        imported.append(
            {
                "title": str(row["title"])[:200],
                "status": "queued" if row["status"] == "todo" else row["status"],
                "source": (row["source"] if "source" in have else None) or "owner",
                "detail": row["detail"] if "detail" in have else None,
                "created_at": _when(created),
                "updated_at": _when(updated),
            }
        )
    if imported:
        op.bulk_insert(table, imported)


def downgrade() -> None:
    op.drop_table("tasks_task")
