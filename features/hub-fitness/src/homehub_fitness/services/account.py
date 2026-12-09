"""A member's data as a whole: export all of it, delete all of it.

The member's tables are found, not listed: every table with ``user_id`` is a root, and every
table with a foreign key to a member table holds that member's rows too (meal entries through
plans, program slots through days through programs, sets through exercises through workouts).
A new table is either found this way, named in :data:`MEMBER_TABLES`, or listed in
:data:`GLOBAL_TABLES`; ``tests/api/test_account.py`` fails until it is placed.

Sealed columns (:data:`SEALED`: journal text, photo captions, the mail address) are exported
opened, so the member reads their own words; that needs the data key (503 ``locked`` without it,
only when the member has something sealed). The photos themselves are files: the export lists
them, ``/photos`` sends them back, and :func:`delete_all` removes them with the rows.

:func:`purge_user` is the core's delete hook (``homehub purge-user``): the
same wipe as ``/forget``, for the member of one Hub login.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import cache
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import ColumnElement, CursorResult, Table, delete, or_, select
from sqlalchemy.orm import Session

from homehub_fitness.crypto import DecryptError
from homehub_fitness.models import TELEGRAM_ID_BASE, Audit, Base, BotLinkCode, Member
from homehub_fitness.services import photos
from homehub_fitness.services.common import Ctx, keyring

if TYPE_CHECKING:
    from homehub_fitness.runtime import Runtime

# Tables that belong to no member. Importer prices live in fitness_prices with user_id NULL;
# that table is a member table, and its NULL rows are never selected by a member id. The bot's
# chats, state, link codes and outbox are the bot's own; /forget deletes the
# outbox rows to the member's private chat (services/group.py: forget).
# fitness_bot_posts holds "announced once" keys (ids and dates); /forget drops a member's.
# The link check's verdicts and the pictures' Telegram file ids hold catalog names only.
GLOBAL_TABLES: frozenset[str] = frozenset(
    {
        "fitness_bot_chats",
        "fitness_bot_state",
        "fitness_bot_link_codes",
        "fitness_bot_outbox",
        "fitness_bot_posts",
        "fitness_media_status",
        "fitness_bot_files",
    }
)
# Member tables that are the bot's bookkeeping, not fitness data: exported and deleted with the
# member, but they do not count as "has data" when two rows are linked (members.has_data).
# fitness_previews is a history of sends (ids, dates, codes), not data.
BOOKKEEPING: frozenset[str] = frozenset(
    {"fitness_bot_dialogs", "fitness_bot_actions", "fitness_previews"}
)
# Member tables that are not found through user_id. Both are exported; neither is deleted by
# delete_all: the caller turns the member row into a tombstone (members.tombstone), and the
# audit log keeps its rows (ids and codes only, purged after 2 years).
MEMBERS, AUDIT = Member.__tablename__, Audit.__tablename__
MEMBER_TABLES: frozenset[str] = frozenset({MEMBERS, AUDIT})
# (table, column) -> the sealed kind (crypto.py). Exported opened; never readable in the database.
SEALED: dict[tuple[str, str], str] = {
    ("fitness_journal", "body"): "journal",
    ("fitness_photos", "caption"): "caption",
    ("fitness_emails", "address"): "email",  # the member's mail address
}


@dataclass(frozen=True)
class Scope:
    """How one table's rows belong to a member: by ``user_id``, or through a parent's key."""

    table: Table
    # (parent scope, this table's column, the parent's column it points at); None: user_id
    via: "tuple[Scope, str, str] | None" = None

    def where(self, member_id: int) -> ColumnElement[bool]:
        if self.via is None:
            return self.table.c.user_id == member_id
        parent, column, parent_column = self.via
        keys = select(parent.table.c[parent_column]).where(parent.where(member_id))
        return self.table.c[column].in_(keys)


def find_scopes(tables: Iterable[Table]) -> dict[str, Scope]:
    """The member tables among ``tables`` (parents before children): ``user_id``, then FKs."""
    out: dict[str, Scope] = {}
    for table in tables:
        if table.name in MEMBER_TABLES:
            continue
        if "user_id" in table.c:
            out[table.name] = Scope(table)
            continue
        for fk in sorted(table.foreign_keys, key=lambda f: f.parent.name):
            parent = out.get(fk.column.table.name)
            if parent is not None:
                out[table.name] = Scope(table, (parent, fk.parent.name, fk.column.name))
                break
    return out


@cache
def scopes() -> dict[str, Scope]:
    """Every fitness table found through ``user_id`` and foreign keys, parents first."""
    return find_scopes(Base.metadata.sorted_tables)


def root_tables() -> list[Table]:
    """The tables that carry ``user_id``."""
    return [s.table for s in scopes().values() if s.via is None]


def delete_bookkeeping(db: Session, member_id: int) -> None:
    """Drop a member's open dialog and action rows (a row that is folded into another)."""
    for name in sorted(BOOKKEEPING):
        db.execute(delete(Base.metadata.tables[name]).where(scopes()[name].where(member_id)))
    db.flush()


def _plain(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):  # a binary column that is not sealed: none today
        return value.hex()
    return value


def _open_sealed(ctx: Ctx, tables: dict[str, list[dict[str, Any]]]) -> None:
    """Replace each sealed value by its text (in place). The key is read only if needed."""
    for (name, column), kind in SEALED.items():
        rows = [r for r in tables.get(name, []) if isinstance(r.get(column), str)]
        if not rows:
            continue
        keys = keyring(ctx)
        for r in rows:
            blob = bytes.fromhex(r[column])
            try:
                r[column] = keys.open(ctx.user_id, kind, blob).decode()
            except (DecryptError, UnicodeDecodeError):  # a lost key: say so, export the rest
                r[column] = None
                r[f"{column}_unreadable"] = True


def _rows(ctx: Ctx, table: Table, where: ColumnElement[bool]) -> list[dict[str, Any]]:
    query = select(table).where(where).order_by(*table.primary_key.columns)
    return [{k: _plain(v) for k, v in r.items()} for r in ctx.db.execute(query).mappings()]


def export(ctx: Ctx) -> dict[str, Any]:
    """Every row the member owns, keyed by table, plus their member row and audit rows."""
    member_id = ctx.user_id
    tables = {name: _rows(ctx, s.table, s.where(member_id)) for name, s in scopes().items()}
    members = Base.metadata.tables[MEMBERS]
    audit = Base.metadata.tables[AUDIT]
    tables[members.name] = _rows(ctx, members, members.c.id == member_id)
    tables[audit.name] = _rows(
        ctx, audit, or_(audit.c.actor_id == member_id, audit.c.subject_id == member_id)
    )
    _open_sealed(ctx, tables)
    tg = next((m["tg_user_id"] for m in tables[members.name]), None)
    return {
        "exported_at": ctx.now().isoformat(),
        "tables": dict(sorted(tables.items())),
        "shared_tables": _shared_rows(ctx, member_id, tg),
    }


def _shared_rows(ctx: Ctx, member_id: int, tg_user_id: int | None) -> dict[str, Any]:
    """The member's rows in two global tables, found by key, not by ``user_id``:
    the "announced once" keys of their PRs (``pr:<member>:...``) and what the bot still holds to
    send to their private chat. ``/forget`` deletes both (``services/group.py: _wipe``)."""
    posts = Base.metadata.tables["fitness_bot_posts"]
    outbox = Base.metadata.tables["fitness_bot_outbox"]
    out = {posts.name: _rows(ctx, posts, posts.c.key.startswith(f"pr:{member_id}:"))}
    out[outbox.name] = (
        [] if tg_user_id is None else _rows(ctx, outbox, outbox.c.chat_id == tg_user_id)
    )
    return out


def delete_all(ctx: Ctx) -> dict[str, int]:
    """Delete every row the member owns; return the count per table. Does not commit.

    Children go first, so each delete still finds its parents. The member row and the audit
    rows stay (see :data:`MEMBER_TABLES`); the caller commits together with the tombstone.
    Importer price rows (``user_id`` NULL) and other members' rows are never matched. The
    member's photo files go too (before the commit: a rollback then leaves rows whose photo is
    "not available", never a photo that should be gone).
    """
    member_id = ctx.user_id
    counts: dict[str, int] = {}
    for name, s in reversed(list(scopes().items())):
        result = cast(CursorResult[Any], ctx.db.execute(delete(s.table).where(s.where(member_id))))
        counts[name] = result.rowcount
    ctx.db.flush()
    photos.delete_files(ctx)
    return dict(sorted(counts.items()))


def purge_user(db: Session, core_user_id: int, *, runtime: "Runtime") -> None:
    """Delete the fitness data of one Hub login for good (the core's ``purge_user`` hook).

    Runs inside the core's purge transaction: flushes, never commits. The member of that login
    loses every row and photo file, the bot's outbox and "announced" keys for them, and the
    member row itself and the audit rows that name it (deleted when the id is the core's, which
    may be handed out again; a Telegram-born id stays a tombstone with its audit rows, as
    ``/forget`` leaves it). Link codes the login made go too. No member: nothing but the codes.
    The fitness owner is refused (``PurgeError``): make someone else the owner first, as the Hub
    owner cannot be purged either. Other members' rows are never matched.
    """
    from homehub.core.purge import PurgeError

    from homehub_fitness.services import group, members

    member = members.by_core_user(db, core_user_id)
    if member is not None and member.role == "owner":
        raise PurgeError(
            f"fitness: user {core_user_id} is the fitness owner; run `python -m homehub_fitness "
            "members set-owner --username OTHER` first; nothing was deleted"
        )
    db.execute(delete(BotLinkCode).where(BotLinkCode.core_user_id == core_user_id))
    if member is None:
        return
    member_id = member.id
    hub_id = member_id <= TELEGRAM_ID_BASE or member_id == member.core_user_id
    group.forget(runtime.ctx_for(db, member_id), member, actor_id=None, detail="purge")
    if hub_id:
        # The core may give this id to the next new person (SQLite reuses the highest rowid):
        # nothing that names it may stay, or their export would show it. A Telegram id is never
        # handed out again, so its tombstone keeps its audit rows, as /forget does.
        who = or_(Audit.actor_id == member_id, Audit.subject_id == member_id)
        db.execute(delete(Audit).where(who))
    db.flush()


def purge_space(db: Session, space_id: int) -> None:
    """The core's ``purge_space`` hook: nothing to do. Fitness keeps no rows per space (its
    member model, ``spaces="personal"``); a person's rows go with :func:`purge_user`. The core
    refuses every purge while a module that keeps personal data has no such hook."""
