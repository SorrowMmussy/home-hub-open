"""Export and delete-everything cover every table."""

from datetime import datetime
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import TELEGRAM_ID_BASE, Base, Member, PriceRow
from homehub_fitness.runtime import Runtime
from homehub_fitness.services import account, members
from tests.conftest import TODAY
from tests.members_data import add_importer_price, fill_member

NOW = datetime(2026, 11, 30, 9)
HUB, TG = 1, TELEGRAM_ID_BASE + 1


def test_export_and_delete_cover_every_table() -> None:
    found = set(account.scopes())
    placed = found | account.MEMBER_TABLES | account.GLOBAL_TABLES
    missing = set(Base.metadata.tables) - placed
    assert not missing, f"place these tables in services/account.py: {sorted(missing)}"
    assert not found & account.GLOBAL_TABLES and not account.MEMBER_TABLES & account.GLOBAL_TABLES
    for name in account.GLOBAL_TABLES:  # a global table must not hold member rows
        assert "user_id" not in Base.metadata.tables[name].c, name
    # The walk itself: a table with user_id and its children are found; a table with neither
    # is not, so a new one fails the check above until it is placed.
    md = MetaData()
    Table("fitness_x", md, Column("id", Integer, primary_key=True), Column("user_id", Integer))
    Table("fitness_x_parts", md, Column("id", Integer, primary_key=True),
          Column("x_id", ForeignKey("fitness_x.id")))  # fmt: skip
    Table("fitness_loose", md, Column("id", Integer, primary_key=True))
    scopes = account.find_scopes(md.sorted_tables)
    assert set(scopes) == {"fitness_x", "fitness_x_parts"}
    assert "fitness_loose" not in scopes
    assert scopes["fitness_x_parts"].via == (scopes["fitness_x"], "x_id", "id")


def _members(db: Session) -> None:
    members.for_core_user(db, HUB, NOW)
    members.create_telegram(db, tg_user_id=111, display_name="Ann", now=NOW, status="active")
    db.commit()


def _export(runtime: Runtime, db: Session, member_id: int) -> dict[str, Any]:
    return account.export(runtime.ctx_for(db, member_id, today=TODAY, now=lambda: NOW))


@pytest.fixture
def two_members(
    app: FastAPI, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Runtime:
    """Member 1 (Hub) and member 1,000,001 (Telegram), each with rows in every table."""
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "30")
    with factory() as db:
        _members(db)
        fill_member(db, HUB, TODAY)
        fill_member(db, TG, TODAY)
        add_importer_price(db, TODAY)
    runtime: Runtime = app.state.fitness_runtime
    return runtime


def test_export_holds_every_member_table(
    two_members: Runtime, factory: sessionmaker[Session]
) -> None:
    with factory() as db:
        tables = _export(two_members, db, TG)["tables"]
    assert set(tables) == set(Base.metadata.tables) - account.GLOBAL_TABLES
    assert all(tables[t] for t in tables), [t for t in tables if not tables[t]]
    assert [m["id"] for m in tables["fitness_members"]] == [TG]
    assert all(r["user_id"] == TG for t in account.root_tables() for r in tables[t.name])


def test_delete_all_leaves_other_members_untouched(
    two_members: Runtime, factory: sessionmaker[Session]
) -> None:
    with factory() as db:
        mine = _export(two_members, db, HUB)["tables"]
        theirs = _export(two_members, db, TG)
        counts = account.delete_all(two_members.ctx_for(db, HUB, today=TODAY))
        db.commit()
    assert counts == {t: len(mine[t]) for t in account.scopes()}
    assert all(counts.values())
    with factory() as db:
        assert _export(two_members, db, TG) == theirs  # every row of the other member, same
        after = _export(two_members, db, HUB)["tables"]
        assert all(after[t] == [] for t in account.scopes())
        assert after["fitness_members"] == mine["fitness_members"]  # the caller tombstones it
        assert after["fitness_audit"] == mine["fitness_audit"] != []  # ids and codes, kept
        importer = db.scalars(select(PriceRow).where(PriceRow.user_id.is_(None))).all()
        assert [p.source for p in importer] == ["import:test"]
        assert members.has_data(db, HUB) is False and members.has_data(db, TG) is True
        hub = db.get(Member, HUB)
        assert hub is not None
        members.tombstone(db, hub, NOW)  # what /forget does next
        db.commit()
        assert db.get(Member, HUB) is None
