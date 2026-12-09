"""Helpers for module migrations that move rows into spaces.

Plain SQL on a ``Connection`` and no ORM imports: module migrations import these and must keep
working when the models change later.
"""

import re
from collections.abc import Sequence

from sqlalchemy import Connection, text

NO_OWNER = "Rows exist but the Hub has no owner. Run `homehub create-user` or set HUB_OWNER."
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _table(name: str) -> str:
    # Table names come from migration code, never from users; still refuse anything odd.
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"not a table name: {name!r}")
    return name


def owner_personal_space_id(bind: Connection) -> int | None:
    """The personal space of the user with role ``owner``; None when there is no owner."""
    value = bind.execute(
        text(
            "SELECT s.id FROM core_spaces s JOIN core_users u ON u.id = s.owner_user_id "
            "WHERE u.role = 'owner' AND s.kind = 'personal'"
        )
    ).scalar()
    return None if value is None else int(value)


def backfill_space(bind: Connection, table: str, space_id: int) -> int:
    """Put every row of ``table`` without a space into ``space_id``; returns the row count."""
    result = bind.execute(
        text(f"UPDATE {_table(table)} SET space_id = :id WHERE space_id IS NULL"),  # noqa: S608
        {"id": space_id},
    )
    return int(result.rowcount)


def require_owner_space(bind: Connection, tables: Sequence[str]) -> int | None:
    """The owner's space id when any of ``tables`` has rows; None when they are all empty.

    Raises when rows exist and there is no owner, so a module migration refuses instead of
    guessing whose rows they are.
    """
    has_rows = any(
        bind.execute(text(f"SELECT 1 FROM {_table(t)} LIMIT 1")).first()  # noqa: S608
        for t in tables
    )
    if not has_rows:
        return None
    space_id = owner_personal_space_id(bind)
    if space_id is None:
        raise RuntimeError(NO_OWNER)
    return space_id
