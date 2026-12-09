"""The session guard: every ORM statement on a space-scoped table is limited to one space.

Import the public names from ``homehub.core.scope``. This file holds only the parts that depend on
SQLAlchemy alone, so ``homehub.core.db`` can import it and every session made anywhere is guarded.

A session is bound once, with :func:`bind_space` (one space) or :func:`bind_unscoped`
(maintenance). On a session bound to a space the guard

- adds ``space_id = <bound>`` to every ORM read and bulk ``update()`` / ``delete()``, including
  counts, sub-queries, unions, CTEs and ``db.get()``;
- stamps ``space_id`` on new rows and refuses a row for another space;
- refuses a change to a row of another space, a change of ``space_id`` and any write on a
  read-only binding.

On a session with no binding, any use of a scoped table raises. It fails closed: when in doubt
it raises :class:`ScopeError`.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Integer, Table, event, inspect
from sqlalchemy.orm import (
    Mapped,
    ORMExecuteState,
    Session,
    UOWTransaction,
    mapped_column,
    sessionmaker,
    with_loader_criteria,
)
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import ColumnClause

KEY, WRITE, USER = "hub_space", "hub_space_write", "hub_user"
UNSCOPED = "unscoped"


class ScopeError(RuntimeError):
    """A space-scoped table was used in a way the guard refuses. Always a bug in the caller."""


class SpaceScoped:
    """Mixin for every model that holds a person's data.

    ``space_id`` is NOT NULL; the foreign key to ``core_spaces.id`` is written in the module's
    migration only (module models cannot name a core table).
    """

    space_id: Mapped[int] = mapped_column(Integer, index=True)


def _scoped_tables() -> frozenset[str]:
    """Table names of every mapped subclass of :class:`SpaceScoped`, walked recursively.

    Computed per call, so models imported after the first query are seen too.
    """
    names: set[str] = set()
    stack: list[type] = list(SpaceScoped.__subclasses__())
    seen: set[type] = set()
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        table = getattr(cls, "__table__", None)
        if isinstance(table, Table):
            names.add(table.name)
        stack.extend(cls.__subclasses__())
    return frozenset(names)


def _touches_scoped(statement: Any) -> bool:
    """True when any table of a space-scoped model appears anywhere in ``statement``."""
    scoped = _scoped_tables()
    if not scoped:
        return False
    for element in visitors.iterate(statement):
        if isinstance(element, Table) and element.name in scoped:
            return True
        if isinstance(element, ColumnClause):
            table = element.table
            if isinstance(table, Table) and table.name in scoped:
                return True
    return False


def _sets_space_id(statement: Any) -> bool:
    """True when a bulk UPDATE assigns ``space_id`` (a row never changes its space)."""
    values: dict[Any, Any] = {}
    values.update(getattr(statement, "_values", None) or {})
    values.update(dict(getattr(statement, "_ordered_values", None) or ()))
    for key in values:
        name = key if isinstance(key, str) else getattr(key, "key", None)
        if name == "space_id":
            return True
    return False


@event.listens_for(Session, "do_orm_execute")
def _filter(state: ORMExecuteState) -> None:
    if state.is_column_load or state.is_relationship_load:
        return
    # Whenever a scoped table is in the statement; not gated on ``state.all_mappers``, which is
    # empty for ``select(func.count()).select_from(Model)``.
    if not _touches_scoped(state.statement):
        return
    bound = state.session.info.get(KEY)
    if bound == UNSCOPED:
        return
    if bound is None:
        raise ScopeError("a space-scoped table was used on a session with no space bound")
    if not state.is_orm_statement:
        raise ScopeError("a Core statement on a space-scoped table; use the ORM models")
    if state.is_insert:
        raise ScopeError("bulk INSERT on a space-scoped model; use db.add()")
    if (state.is_update or state.is_delete) and not state.session.info.get(WRITE, False):
        raise ScopeError("write on a read-only space")
    if state.is_update:
        if isinstance(state.parameters, list):
            raise ScopeError("bulk UPDATE by primary key on a space-scoped model")
        if _sets_space_id(state.statement):
            raise ScopeError("a row cannot change its space")
    sid = int(bound)  # a plain int local: the lambda below is cached by SQLAlchemy
    state.statement = state.statement.options(
        with_loader_criteria(SpaceScoped, lambda cls: cls.space_id == sid, include_aliases=True)
    )


@event.listens_for(Session, "before_flush")
def _stamp(session: Session, _ctx: UOWTransaction, _instances: object) -> None:
    bound = session.info.get(KEY)
    writable = bool(session.info.get(WRITE, False))
    for obj in session.new:
        if not isinstance(obj, SpaceScoped):
            continue
        if bound == UNSCOPED:
            if obj.space_id is None:
                raise ScopeError("a new row on an unscoped session needs its space_id")
            continue
        if bound is None:
            raise ScopeError("a space-scoped row was added on a session with no space bound")
        if not writable:
            raise ScopeError("write on a read-only space")
        if obj.space_id is None:
            obj.space_id = int(bound)
        elif obj.space_id != bound:
            raise ScopeError("a new row for another space")
    dirty = set(session.dirty)
    for obj in [*session.dirty, *session.deleted]:
        if not isinstance(obj, SpaceScoped) or bound == UNSCOPED:
            continue
        if obj in dirty and not session.is_modified(obj):
            continue
        if bound is None:
            raise ScopeError("a space-scoped row was changed on a session with no space bound")
        if not writable:
            raise ScopeError("write on a read-only space")
        hist = inspect(obj).attrs.space_id.history
        old = hist.deleted[0] if hist.deleted else obj.space_id
        if old != bound:
            raise ScopeError("write to a row of another space")
        if obj.space_id != bound:
            raise ScopeError("a row cannot change its space")


def bind_space(
    db: Session, space_id: int, *, user_id: int | None = None, can_write: bool = True
) -> None:
    """Lock ``db`` to one space. Once per session.

    Binding again to the same space only narrows it (read-only stays read-only); a different
    space, another user, or a session already bound unscoped raises :class:`ScopeError`.
    """
    sid = int(space_id)
    bound = db.info.get(KEY)
    if bound is not None:
        if bound == UNSCOPED or bound != sid:
            raise ScopeError("this session is already bound")
        known = db.info.get(USER)
        if known is not None and user_id is not None and known != user_id:
            raise ScopeError("this session is already bound")
        db.info[WRITE] = bool(db.info.get(WRITE, False)) and can_write
        if known is None:
            db.info[USER] = user_id
        return
    db.info[KEY] = sid
    db.info[WRITE] = can_write
    db.info[USER] = user_id


def bind_unscoped(db: Session) -> None:
    """Maintenance only: purge, harness snapshots, exports for the owner's CLI.

    The session sees every space; new rows must carry their ``space_id``.
    """
    bound = db.info.get(KEY)
    if bound is not None and bound != UNSCOPED:
        raise ScopeError("this session is already bound")
    db.info[KEY] = UNSCOPED
    db.info[WRITE] = True
    db.info[USER] = None


def space_id_of(db: Session) -> int:
    """The space ``db`` is bound to. Raises when unbound or unscoped."""
    bound = db.info.get(KEY)
    if bound is None or bound == UNSCOPED:
        raise ScopeError("this session is not bound to a space")
    return int(bound)


@contextmanager
def scoped_session(
    factory: sessionmaker[Session],
    space_id: int,
    *,
    user_id: int | None = None,
    can_write: bool = True,
) -> Iterator[Session]:
    """A new session bound to ``space_id`` (timers, CLI commands, agent routes)."""
    with factory() as db:
        bind_space(db, space_id, user_id=user_id, can_write=can_write)
        yield db


@contextmanager
def unscoped_session(factory: sessionmaker[Session]) -> Iterator[Session]:
    """A new session that sees every space. Maintenance only."""
    with factory() as db:
        bind_unscoped(db)
        yield db
