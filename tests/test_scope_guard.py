"""The session guard (``homehub.core.scope``): every check of the probe, on two spaces."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import (
    ForeignKey,
    Integer,
    String,
    delete,
    exists,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    aliased,
    mapped_column,
    sessionmaker,
)

from homehub.core.db import make_engine, make_session_factory
from homehub.core.scope import (
    ScopeError,
    SpaceScoped,
    bind_space,
    bind_unscoped,
    scoped_session,
    space_id_of,
    unscoped_session,
)
from tests.conftest import make_settings


class GuardBase(DeclarativeBase):
    pass


class Parent(SpaceScoped, GuardBase):
    __tablename__ = "tg_parent"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32))


class Child(SpaceScoped, GuardBase):
    __tablename__ = "tg_child"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("tg_parent.id"))
    amount: Mapped[int] = mapped_column(Integer)


class Keyed(SpaceScoped, GuardBase):
    """A composite key ``(space_id, key)``, like Budget's settings."""

    __tablename__ = "tg_keyed"
    space_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(16), primary_key=True)
    value: Mapped[str] = mapped_column(String(16))


class Plain(GuardBase):
    __tablename__ = "tg_plain"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32))


# Space 1: parents a1, b1; a1 has children 10 and 20. Space 2: parent a2 with child 300.
P1A, P1B, P2A = 1, 2, 3


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(make_settings(tmp_path))
    GuardBase.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with unscoped_session(factory) as db:
        db.add_all(
            [
                Parent(id=P1A, name="a1", space_id=1),
                Parent(id=P1B, name="b1", space_id=1),
                Parent(id=P2A, name="a2", space_id=2),
            ]
        )
        db.flush()
        db.add_all(
            [
                Child(id=1, parent_id=P1A, amount=10, space_id=1),
                Child(id=2, parent_id=P1A, amount=20, space_id=1),
                Child(id=3, parent_id=P2A, amount=300, space_id=2),
                Keyed(space_id=1, key="k", value="one"),
                Keyed(space_id=2, key="k", value="two"),
                Plain(id=1, name="plain"),
            ]
        )
        db.commit()
    yield factory
    engine.dispose()


def alternate(
    factory: sessionmaker[Session], query: Callable[[Session], Any], expected: dict[int, Any]
) -> None:
    """Run ``query`` on fresh sessions bound to 1, 2, 1 (pins the cached lambda trap)."""
    for sid in (1, 2, 1):
        with scoped_session(factory, sid) as db:
            assert query(db) == expected[sid], f"space {sid}"


def test_entity_select(factory: sessionmaker[Session]) -> None:
    alternate(
        factory,
        lambda db: sorted(p.name for p in db.scalars(select(Parent))),
        {1: ["a1", "b1"], 2: ["a2"]},
    )


def test_column_select(factory: sessionmaker[Session]) -> None:
    alternate(
        factory,
        lambda db: sorted(db.scalars(select(Parent.name))),
        {1: ["a1", "b1"], 2: ["a2"]},
    )


def test_count_select_from(factory: sessionmaker[Session]) -> None:
    alternate(factory, lambda db: db.scalar(select(func.count()).select_from(Parent)), {1: 2, 2: 1})


def test_count_with_where(factory: sessionmaker[Session]) -> None:
    alternate(
        factory,
        lambda db: db.scalar(select(func.count()).select_from(Child).where(Child.amount > 5)),
        {1: 2, 2: 1},
    )


def test_sum(factory: sessionmaker[Session]) -> None:
    alternate(factory, lambda db: db.scalar(select(func.sum(Child.amount))), {1: 30, 2: 300})


def test_union_all(factory: sessionmaker[Session]) -> None:
    def query(db: Session) -> list[str]:
        stmt = select(Parent.name).union_all(select(Parent.name).where(Parent.name.like("a%")))
        return sorted(db.scalars(stmt))

    alternate(factory, query, {1: ["a1", "a1", "b1"], 2: ["a2", "a2"]})


def test_cte(factory: sessionmaker[Session]) -> None:
    def query(db: Session) -> object:
        big = select(Child.id, Child.amount).where(Child.amount > 0).cte("big")
        return db.scalar(select(func.sum(big.c.amount)))

    alternate(factory, query, {1: 30, 2: 300})


def test_subquery_in(factory: sessionmaker[Session]) -> None:
    alternate(
        factory,
        lambda db: sorted(
            db.scalars(select(Parent.name).where(Parent.id.in_(select(Child.parent_id))))
        ),
        {1: ["a1"], 2: ["a2"]},
    )


def test_exists(factory: sessionmaker[Session]) -> None:
    def query(db: Session) -> list[str]:
        has_child = exists().where(Child.parent_id == Parent.id)
        return sorted(db.scalars(select(Parent.name).where(has_child)))

    alternate(factory, query, {1: ["a1"], 2: ["a2"]})


def test_scalar_subquery(factory: sessionmaker[Session]) -> None:
    alternate(
        factory,
        lambda db: db.scalar(select(select(func.count(Child.id)).scalar_subquery())),
        {1: 2, 2: 1},
    )


def test_join_through_other_space_parent_is_empty(factory: sessionmaker[Session]) -> None:
    def query(db: Session) -> list[int]:
        other = P2A if space_id_of(db) == 1 else P1A
        stmt = select(Child.id).join(Parent, Child.parent_id == Parent.id)
        return list(db.scalars(stmt.where(Parent.id == other)))

    alternate(factory, query, {1: [], 2: []})


def test_get_of_other_space_row_is_none(factory: sessionmaker[Session]) -> None:
    alternate(factory, lambda db: db.get(Parent, P2A) is None, {1: True, 2: False})
    alternate(factory, lambda db: db.get(Parent, P1A) is None, {1: False, 2: True})


def test_composite_key_get(factory: sessionmaker[Session]) -> None:
    def query(db: Session) -> tuple[str | None, bool]:
        own = db.get(Keyed, (space_id_of(db), "k"))
        other = db.get(Keyed, (3 - space_id_of(db), "k"))
        return (own.value if own else None, other is None)

    alternate(factory, query, {1: ("one", True), 2: ("two", True)})


def test_aliased(factory: sessionmaker[Session]) -> None:
    def query(db: Session) -> list[str]:
        p = aliased(Parent)
        return sorted(db.scalars(select(p.name)))

    alternate(factory, query, {1: ["a1", "b1"], 2: ["a2"]})


def all_names(factory: sessionmaker[Session]) -> dict[int, str]:
    with unscoped_session(factory) as db:
        return {p.id: p.name for p in db.scalars(select(Parent))}


def test_bulk_update_and_delete_touch_own_rows_only(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db:
        result = db.execute(update(Parent).values(name="x"))
        db.commit()
    assert result.rowcount == 2  # type: ignore[attr-defined]
    assert all_names(factory) == {P1A: "x", P1B: "x", P2A: "a2"}

    with scoped_session(factory, 2) as db:
        db.execute(delete(Child))
        db.commit()
    with unscoped_session(factory) as db:
        assert sorted(db.scalars(select(Child.space_id))) == [1, 1]


def test_bulk_insert_raises(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db, pytest.raises(ScopeError, match="bulk INSERT"):
        db.execute(insert(Parent).values(name="n", space_id=1))


def test_bulk_update_cannot_move_rows(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db, pytest.raises(ScopeError, match="change its space"):
        db.execute(update(Parent).values(space_id=2))
    assert all_names(factory) == {P1A: "a1", P1B: "b1", P2A: "a2"}


def test_bulk_update_by_primary_key_raises(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db, pytest.raises(ScopeError, match="primary key"):
        db.execute(update(Parent), [{"id": P2A, "name": "stolen"}])
    assert all_names(factory)[P2A] == "a2"


def test_core_statement_on_scoped_table_raises(factory: sessionmaker[Session]) -> None:
    table = Parent.__table__
    with scoped_session(factory, 1) as db, pytest.raises(ScopeError, match="Core statement"):
        db.execute(select(table))


def test_new_row_is_stamped(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 2) as db:
        row = Parent(name="new")
        db.add(row)
        db.commit()
        assert row.space_id == 2


def test_new_row_for_another_space_raises(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db:
        db.add(Parent(name="new", space_id=2))
        with pytest.raises(ScopeError, match="another space"):
            db.flush()


def test_rebinding_raises(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db:
        bind_space(db, 1)  # the same space again is allowed
        with pytest.raises(ScopeError):
            bind_space(db, 2)
        with pytest.raises(ScopeError):
            bind_unscoped(db)
    with unscoped_session(factory) as db, pytest.raises(ScopeError):
        bind_space(db, 1)


def test_rebinding_same_space_can_only_narrow(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1, can_write=False) as db:
        bind_space(db, 1, can_write=True)
        db.add(Parent(name="n"))
        with pytest.raises(ScopeError, match="read-only"):
            db.flush()


def test_read_only_binding(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1, can_write=False) as db:
        assert sorted(db.scalars(select(Parent.name))) == ["a1", "b1"]
        with pytest.raises(ScopeError, match="read-only"):
            db.execute(update(Parent).values(name="x"))
        with pytest.raises(ScopeError, match="read-only"):
            db.execute(delete(Parent))
    with scoped_session(factory, 1, can_write=False) as db:
        db.add(Parent(name="n"))
        with pytest.raises(ScopeError, match="read-only"):
            db.flush()
    with scoped_session(factory, 1, can_write=False) as db:
        row = db.get(Parent, P1A)
        assert row is not None
        row.name = "changed"
        with pytest.raises(ScopeError, match="read-only"):
            db.flush()
    with scoped_session(factory, 1, can_write=False) as db:
        row = db.get(Parent, P1B)
        assert row is not None
        db.delete(row)
        with pytest.raises(ScopeError, match="read-only"):
            db.flush()
    assert all_names(factory) == {P1A: "a1", P1B: "b1", P2A: "a2"}


@pytest.mark.parametrize(
    "use",
    [
        lambda db: db.scalars(select(Parent)).all(),
        lambda db: db.scalar(select(func.count()).select_from(Parent)),
        lambda db: db.get(Parent, P1A),
        lambda db: db.execute(update(Parent).values(name="x")),
        lambda db: db.execute(delete(Parent)),
        lambda db: db.scalar(select(func.sum(Child.amount))),
    ],
    ids=["select", "count", "get", "update", "delete", "sum"],
)
def test_unbound_session_raises(
    factory: sessionmaker[Session], use: Callable[[Session], Any]
) -> None:
    with factory() as db, pytest.raises(ScopeError, match="no space bound"):
        use(db)


def test_unbound_add_raises_and_plain_model_works(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        assert db.scalars(select(Plain.name)).all() == ["plain"]
        db.add(Plain(name="more"))
        db.commit()
        db.add(Parent(name="n", space_id=1))
        with pytest.raises(ScopeError, match="no space bound"):
            db.flush()


def test_unbound_dirty_and_deleted_raise(factory: sessionmaker[Session]) -> None:
    with unscoped_session(factory) as db:
        row = db.get(Parent, P1A)
    assert row is not None
    with factory() as db:
        merged = db.merge(row, load=False)
        merged.name = "changed"
        with pytest.raises(ScopeError, match="no space bound"):
            db.flush()


def test_unscoped_sees_all_and_needs_space_id(factory: sessionmaker[Session]) -> None:
    with unscoped_session(factory) as db:
        assert db.scalar(select(func.count()).select_from(Parent)) == 3
        assert db.get(Parent, P2A) is not None
        db.add(Parent(name="orphan"))
        with pytest.raises(ScopeError, match="needs its space_id"):
            db.flush()


def test_changing_space_id_raises_at_flush(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db:
        row = db.get(Parent, P1A)
        assert row is not None
        row.space_id = 2
        with pytest.raises(ScopeError, match="change its space"):
            db.flush()
    assert all_names(factory)[P1A] == "a1"


def test_write_to_other_space_row_raises(factory: sessionmaker[Session]) -> None:
    with unscoped_session(factory) as db:
        other = db.get(Parent, P2A)
    assert other is not None
    with scoped_session(factory, 1) as db:
        merged = db.merge(other, load=False)
        merged.name = "stolen"
        with pytest.raises(ScopeError, match="another space"):
            db.flush()
    assert all_names(factory)[P2A] == "a2"


def test_expire_and_refresh_on_bound_session(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db:
        row = db.get(Parent, P1A)
        assert row is not None
        db.expire(row)
        assert row.name == "a1"
        db.refresh(row)
        assert row.name == "a1"
        row.name = "renamed"
        db.commit()
        assert row.name == "renamed"  # an expired load after commit works too


def test_space_id_of(factory: sessionmaker[Session]) -> None:
    with factory() as db, pytest.raises(ScopeError):
        space_id_of(db)
    with unscoped_session(factory) as db, pytest.raises(ScopeError):
        space_id_of(db)
    with scoped_session(factory, 2) as db:
        assert space_id_of(db) == 2


def test_models_defined_after_first_query_are_guarded(factory: sessionmaker[Session]) -> None:
    with scoped_session(factory, 1) as db:
        db.scalars(select(Parent)).all()

    class Late(SpaceScoped, GuardBase):
        __tablename__ = "tg_late"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)

    with factory() as db, pytest.raises(ScopeError, match="no space bound"):
        db.execute(select(func.count()).select_from(Late))
