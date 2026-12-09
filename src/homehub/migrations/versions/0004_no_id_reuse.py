"""People and spaces never get an id that was used before.

Revision ID: core0004
Revises: core0003
Create Date: 2026-11-30

Without ``AUTOINCREMENT`` SQLite hands out the highest rowid + 1, so after ``homehub purge-user``
the next person who joins gets the purged person's id. They would then read the old person's
security log, inherit rows a module keyed by the user id (and sealed blobs bound to it), and the
browser storage kept under ``hub:u<id>:``. The same goes for a purged space and its id.

``core_users`` and ``core_spaces`` are rebuilt once with ``AUTOINCREMENT``: same columns, same
rows and ids, same indexes. SQLite then keeps the highest id ever used in ``sqlite_sequence``.
The core runs migrations with foreign keys off and checks them afterwards, so the tables that
point at these two are kept as they are. Other databases never reuse ids: nothing to do there.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "core0004"
down_revision: str | None = "core0003"
branch_labels: str | Sequence[str] | None = None
# Also the down revision. A module's test suite may read the dependencies of every head in
# ``alembic_version``; naming one keeps that working.
depends_on: str | Sequence[str] | None = "core0003"

# Partial unique indexes, dropped before each rebuild and made again after it, so they keep
# their WHERE clause whatever the reflection of the copied table gives.
PARTIAL = {
    "core_users": ("uq_core_users_owner", ["role"], "role = 'owner'"),
    "core_spaces": ("uq_core_spaces_personal", ["owner_user_id"], "kind = 'personal'"),
}


def _rebuild(table: str, *, autoincrement: bool) -> None:
    name, columns, where = PARTIAL[table]
    op.drop_index(name, table_name=table)
    kwargs = {"sqlite_autoincrement": True} if autoincrement else {}
    with op.batch_alter_table(table, recreate="always", table_kwargs=kwargs):
        pass
    op.create_index(name, table, columns, unique=True, sqlite_where=sa.text(where))


def upgrade() -> None:
    if op.get_bind().dialect.name != "sqlite":
        return
    for table in ("core_users", "core_spaces"):
        _rebuild(table, autoincrement=True)


def downgrade() -> None:
    if op.get_bind().dialect.name != "sqlite":
        return
    for table in ("core_spaces", "core_users"):
        _rebuild(table, autoincrement=False)
