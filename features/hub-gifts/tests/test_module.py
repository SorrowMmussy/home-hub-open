from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User

from homehub_gifts import MIGRATIONS
from tests.conftest import API, EP, Clock, make_settings, seed

FIRST_TABLES = {"gifts_calendars", "gifts_doors", "gifts_photos", "gifts_ideas"}
BIRTHDAY_TABLES = {"gifts_persons", "gifts_person_years"}
TABLES = FIRST_TABLES | {"gifts_settings"} | BIRTHDAY_TABLES
DROPPED = {"gifts_share_links", "gifts_reactions"}


def test_core_boots_with_module_disabled(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, modules_disabled=["gifts"])
    seed(settings)
    app = create_app(settings, eps=[EP])
    assert app.state.modules == []
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get(f"{API}/calendars").status_code == 404
        assert client.get(f"{API}/agent/status").status_code == 404


def test_core_boots_without_the_module_installed(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    with TestClient(create_app(settings, eps=[])) as client:
        assert client.get("/api/health").status_code == 200


def test_register_mounts_routes_and_returns_migrations(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    app = create_app(settings, eps=[EP])
    assert [(m.name, m.migrations) for m in app.state.modules] == [("gifts", MIGRATIONS)]
    paths = {p for p in app.openapi()["paths"] if "gifts" in p}
    assert paths == {
        f"{API}/calendars",
        f"{API}/calendars/{{calendar_id}}",
        f"{API}/calendars/{{calendar_id}}/doors/{{day}}",
        f"{API}/calendars/{{calendar_id}}/doors/{{day}}/advance",
        f"{API}/calendars/{{calendar_id}}/days/swap",
        f"{API}/calendars/{{calendar_id}}/photos",
        f"{API}/calendars/{{calendar_id}}/photos/{{photo_id}}",
        f"{API}/calendars/{{calendar_id}}/ideas",
        f"{API}/calendars/{{calendar_id}}/ideas/{{idea_id}}",
        f"{API}/calendars/{{calendar_id}}/ideas/{{idea_id}}/use",
        f"{API}/idea-seeds",
        f"{API}/birthdays",
        f"{API}/birthdays/settings",
        f"{API}/people",
        f"{API}/people/{{person_id}}",
        f"{API}/people/{{person_id}}/years/{{year}}",
    }
    # Nothing public is left: no link routes, no page, no middleware of the module's own.
    every = [getattr(route, "path", "") for route in app.routes]
    assert not [path for path in every if "/open/" in path or "/o/" in path or "share" in path]


def test_migration_creates_prefixed_tables_with_checks(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    engine = make_engine(settings)
    tables = set(sa.inspect(engine).get_table_names())
    assert tables >= TABLES and not tables & DROPPED
    calendar = (
        "INSERT INTO gifts_calendars(owner_user_id,title,recipient_name,year,start_date,days,"
        "timezone,currency,status,created_at,updated_at)"
        " VALUES({owner},'t','r',2026,'2026-12-01',{days},'UTC','EUR',"
        "'{status}','2026-01-01','2026-01-01')"
    )
    good = {"owner": 1, "days": 24, "status": "active"}
    with engine.begin() as conn:
        conn.execute(sa.text(calendar.format(**good)))
    door = (
        "INSERT INTO gifts_doors(calendar_id,day,status,source) VALUES(1,{day},'{status}',{source})"
    )
    with engine.begin() as conn:
        conn.execute(sa.text(door.format(day=1, status="given", source="'online'")))
    person = (
        "INSERT INTO gifts_persons(owner_user_id,name,person_group,birth_month,birth_day,"
        "created_at,updated_at) VALUES({owner},'n','{group}',{month},{day},"
        "'2026-01-01','2026-01-01')"
    )
    fine = {"owner": 1, "group": "family", "month": 2, "day": 29}
    year = (
        "INSERT INTO gifts_person_years(person_id,year,updated_at)"
        " VALUES({person},2026,'2026-01-01')"
    )
    with engine.begin() as conn:
        conn.execute(sa.text(person.format(**fine)))
        conn.execute(sa.text(year.format(person=1)))
        # A new person starts with a gift wanted and no star; a new year starts not bought.
        assert conn.execute(sa.text("SELECT starred, gift_on FROM gifts_persons")).one() == (0, 1)
        assert conn.execute(sa.text("SELECT gift, bought FROM gifts_person_years")).one() == (
            None,
            0,
        )
    bad = [
        person.format(**fine | {"group": "colleagues"}),
        person.format(**fine | {"month": 13}),
        person.format(**fine | {"day": 0}),
        person.format(**fine | {"day": 32}),
        person.format(**fine | {"owner": 999}),  # no such core user
        year.format(person=1),  # that year is taken
        year.format(person=999),  # no such person
        calendar.format(**good | {"days": 32}),
        calendar.format(**good | {"status": "live"}),
        calendar.format(**good | {"owner": 999}),  # no such core user
        door.format(day=0, status="idea", source="NULL"),
        door.format(day=2, status="ready", source="NULL"),
        door.format(day=2, status="idea", source="'post'"),
        door.format(day=1, status="idea", source="NULL"),  # the day is taken
        "INSERT INTO gifts_ideas(owner_user_id,text,created_at) VALUES(1,'x','2026-01-01')",
    ]
    for statement in bad:
        with engine.connect() as conn:
            try:
                conn.execute(sa.text(statement))
            except sa.exc.IntegrityError:
                continue
            raise AssertionError(f"constraint missing: {statement}")
    engine.dispose()


def test_models_match_the_migration(tmp_path: Path) -> None:
    """Every model column exists in the migrated database, and the other way round."""
    from homehub_gifts.models import Base

    settings = make_settings(tmp_path)
    seed(settings)
    engine = make_engine(settings)
    inspector = sa.inspect(engine)
    assert {table.name for table in Base.metadata.sorted_tables} == TABLES
    for table in Base.metadata.sorted_tables:
        migrated = {column["name"]: column for column in inspector.get_columns(table.name)}
        assert set(migrated) == {column.name for column in table.columns}, table.name
        for column in table.columns:
            assert migrated[column.name]["nullable"] == column.nullable, (
                f"{table.name}.{column.name}"
            )
        indexed = {tuple(index["column_names"]) for index in inspector.get_indexes(table.name)}
        for column in table.columns:
            if column.index:
                assert (column.name,) in indexed, f"{table.name}.{column.name} has no index"
    engine.dispose()


# ----------------------------------------------------- gifts0001 -> gifts0002, with data

OLD_CALENDAR = (
    "INSERT INTO gifts_calendars(id,owner_user_id,title,recipient_name,year,start_date,days,"
    "timezone,recipient_language,theme,intro_message,finale_message,budget_cents,currency,status,"
    "layout_seed,created_at,updated_at) VALUES(:id,1,:title,'Sam',2026,'2026-12-01',24,"
    "'Europe/Vilnius','lt','snow','Hello','The end',20000,'EUR',:status,7,"
    "'2026-11-29 10:00:00','2026-11-29 11:00:00')"
)
OLD_DOOR = (
    "INSERT INTO gifts_doors(id,calendar_id,day,kind,title,message,find_hint,photo_id,"
    "reveal_at_time,riddle_question,riddle_answer,item_name,price_cents,shop,link_url,prep_status,"
    "private_note,updated_at) VALUES(:id,:calendar_id,:day,:kind,:title,:message,:find_hint,"
    ":photo_id,:reveal_at_time,:riddle_question,:riddle_answer,:item_name,:price_cents,:shop,"
    ":link_url,:prep_status,:private_note,'2026-11-29 12:00:00')"
)
EMPTY_DOOR: dict[str, Any] = {
    "kind": "gift",
    "title": None,
    "message": None,
    "find_hint": None,
    "photo_id": None,
    "reveal_at_time": None,
    "riddle_question": None,
    "riddle_answer": None,
    "item_name": None,
    "price_cents": None,
    "shop": None,
    "link_url": None,
    "prep_status": "idea",
    "private_note": None,
}


def old_database(tmp_path: Path) -> tuple[Settings, sa.Engine]:
    """A database at gifts0001 with a calendar as its owner left it."""
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine, {})
    with make_session_factory(engine)() as db:
        db.add(User(username="alex", password_hash="x"))
        db.commit()
    command.upgrade(migrate.make_config(engine, {"gifts": MIGRATIONS}), "gifts0001")
    doors: list[dict[str, Any]] = [
        {"id": 11, "day": 1, "item_name": "Wool socks", "title": "Something warm",
         "message": "For cold mornings", "find_hint": "Look in your left boot",
         "private_note": "wrap in blue", "price_cents": 1290, "shop": "Corner shop",
         "prep_status": "ready", "photo_id": 5},
        {"id": 12, "day": 2, "kind": "note", "title": "A note", "prep_status": "ordered",
         "link_url": "https://shop.example/x"},
        {"id": 13, "day": 3, "kind": "riddle", "title": "Guess", "riddle_question": "White?",
         "riddle_answer": "snow|sniegas", "reveal_at_time": "18:00", "prep_status": "wrapped"},
        {"id": 14, "day": 4, "item_name": "Candle", "title": "Candle", "prep_status": "to_buy"},
        {"id": 15, "day": 5},
    ]  # fmt: skip
    with engine.begin() as conn:
        conn.execute(sa.text(OLD_CALENDAR), {"id": 3, "title": "Advent for Sam", "status": "live"})
        conn.execute(sa.text(OLD_CALENDAR), {"id": 4, "title": "Old one", "status": "archived"})
        conn.execute(sa.text(OLD_CALENDAR), {"id": 5, "title": "A draft", "status": "draft"})
        conn.execute(
            sa.text(
                "INSERT INTO gifts_photos(id,owner_user_id,calendar_id,sha256,mime,bytes,width,"
                "height,created_at) VALUES(5,1,3,'abc','image/webp',123,640,480,"
                "'2026-11-29 10:30:00')"
            )
        )
        for door in doors:
            conn.execute(sa.text(OLD_DOOR), EMPTY_DOOR | {"calendar_id": 3} | door)
        conn.execute(
            sa.text(
                "INSERT INTO gifts_share_links(calendar_id,token_sha256,created_at,open_count)"
                " VALUES(3,'deadbeef','2026-11-29 10:00:00',2)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO gifts_reactions(door_id,kind,created_at)"
                " VALUES(11,'heart','2026-11-29 10:00:00')"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO gifts_ideas(id,owner_user_id,calendar_id,text,kind,price_cents,"
                "created_at) VALUES(9,1,3,'A tea pot','gift',1500,'2026-11-29 10:00:00')"
            )
        )
    return settings, engine


def rows(engine: sa.Engine, query: str) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(sa.text(query)).mappings()]


def test_upgrade_keeps_what_the_owner_typed(tmp_path: Path, clock: Clock) -> None:
    # Read on 29 November (`clock`): from 1 December day 1 has begun and would read as given.
    settings, engine = old_database(tmp_path)
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    tables = set(sa.inspect(engine).get_table_names())
    assert tables >= TABLES and not tables & DROPPED

    calendars = rows(engine, "SELECT * FROM gifts_calendars ORDER BY id")
    assert [(c["id"], c["title"], c["status"]) for c in calendars] == [
        (3, "Advent for Sam", "active"),
        (4, "Old one", "archived"),
        (5, "A draft", "active"),
    ]
    assert calendars[0] | {"status": "x"} == {
        "id": 3,
        "owner_user_id": 1,
        "title": "Advent for Sam",
        "recipient_name": "Sam",
        "year": 2026,
        "start_date": "2026-12-01",
        "days": 24,
        "timezone": "Europe/Vilnius",
        "budget_cents": 20000,
        "currency": "EUR",
        "status": "x",
        "created_at": "2026-11-29 10:00:00.000000",
        "updated_at": "2026-11-29 11:00:00.000000",
    }

    doors = {d["day"]: d for d in rows(engine, "SELECT * FROM gifts_doors ORDER BY day")}
    assert [doors[day]["id"] for day in sorted(doors)] == [11, 12, 13, 14, 15]
    assert doors[1] == {
        "id": 11,
        "calendar_id": 3,
        "day": 1,
        "gift_name": "Wool socks",
        # The "where to hide" line first: it is what the Today card shows.
        "notes": "Look in your left boot\nwrap in blue\nSomething warm\nFor cold mornings",
        "shop": "Corner shop",
        "link_url": None,
        "price_cents": 1290,
        "source": None,
        "buy_by": None,
        "status": "wrapped",  # was "ready"
        "photo_id": 5,
        "updated_at": "2026-11-29 12:00:00.000000",
    }
    assert (doors[2]["gift_name"], doors[2]["notes"], doors[2]["status"]) == (
        "A note",
        None,
        "ordered",
    )
    assert doors[2]["link_url"] == "https://shop.example/x"
    assert (doors[3]["gift_name"], doors[3]["notes"]) == (
        "Guess",
        "Riddle: White? = snow|sniegas",
    )
    assert (doors[4]["gift_name"], doors[4]["notes"], doors[4]["status"]) == (
        "Candle",
        None,
        "to_buy",
    )
    assert (doors[5]["gift_name"], doors[5]["notes"], doors[5]["status"]) == (None, None, "idea")

    assert rows(engine, "SELECT id, calendar_id, sha256, bytes FROM gifts_photos") == [
        {"id": 5, "calendar_id": 3, "sha256": "abc", "bytes": 123}
    ]
    assert rows(engine, "SELECT id, calendar_id, text, price_cents, used_day FROM gifts_ideas") == [
        {"id": 9, "calendar_id": 3, "text": "A tea pot", "price_cents": 1500, "used_day": None}
    ]
    engine.dispose()

    # And the app reads it: the owner opens the planner and finds the gifts.
    app = create_app(settings, eps=[EP])
    with TestClient(app) as client:
        from homehub.core.security import hash_password

        with make_session_factory(make_engine(settings))() as db:
            db.execute(sa.update(User).values(password_hash=hash_password("pw-for-the-test")))
            db.commit()
        login = client.post(
            "/api/auth/login", json={"username": "alex", "password": "pw-for-the-test"}
        )
        assert login.status_code == 200
        calendar = client.get(f"{API}/calendars/3").json()
        assert calendar["doors"][0]["gift_name"] == "Wool socks"
        assert calendar["doors"][0]["status"] == "wrapped"
        assert calendar["summary"]["planned_count"] == 4


def test_a_failed_upgrade_changes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rebuild drops tables before it fills the new ones: it must be all or nothing."""
    import importlib.util

    _settings, engine = old_database(tmp_path)
    before = {
        table: rows(engine, f"SELECT * FROM {table} ORDER BY id")  # noqa: S608
        for table in sorted(FIRST_TABLES | DROPPED)
    }

    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("disk full")

    spec = importlib.util.spec_from_file_location("m2", MIGRATIONS / "0002_private_planner.py")
    assert spec and spec.loader
    monkeypatch.setattr("alembic.operations.Operations.bulk_insert", explode)
    with pytest.raises(RuntimeError, match="disk full"):
        migrate.upgrade(engine, {"gifts": MIGRATIONS})
    monkeypatch.undo()
    after = {
        table: rows(engine, f"SELECT * FROM {table} ORDER BY id")  # noqa: S608
        for table in sorted(FIRST_TABLES | DROPPED)
    }
    assert after == before
    assert rows(
        engine, "SELECT version_num FROM alembic_version WHERE version_num LIKE 'gifts%'"
    ) == [{"version_num": "gifts0001"}]
    # The second try (the cause fixed) goes through.
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    assert rows(engine, "SELECT gift_name FROM gifts_doors WHERE day = 1") == [
        {"gift_name": "Wool socks"}
    ]
    engine.dispose()


def test_downgrade_goes_back_to_the_first_tables_and_then_to_nothing(tmp_path: Path) -> None:
    _settings, engine = old_database(tmp_path)
    config = migrate.make_config(engine, {"gifts": MIGRATIONS})
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE gifts_doors SET status = 'given' WHERE day = 2"))
    command.downgrade(config, "gifts0001")
    tables = set(sa.inspect(engine).get_table_names())
    assert tables >= FIRST_TABLES | DROPPED and "gifts_settings" not in tables
    doors = rows(engine, "SELECT day, item_name, private_note, prep_status, kind FROM gifts_doors")
    assert doors[0] == {
        "day": 1,
        "item_name": "Wool socks",
        "private_note": "Look in your left boot\nwrap in blue\nSomething warm\nFor cold mornings",
        "prep_status": "wrapped",
        "kind": "gift",
    }
    assert doors[1]["prep_status"] == "wrapped"
    assert rows(engine, "SELECT id, status, theme FROM gifts_calendars ORDER BY id") == [
        {"id": 3, "status": "draft", "theme": "classic"},
        {"id": 4, "status": "archived", "theme": "classic"},
        {"id": 5, "status": "draft", "theme": "classic"},
    ]
    assert rows(engine, "SELECT id, calendar_id FROM gifts_photos") == [{"id": 5, "calendar_id": 3}]
    assert rows(engine, "SELECT id, text FROM gifts_ideas") == [{"id": 9, "text": "A tea pot"}]
    # Up again works on the downgraded tables, and all the way down leaves nothing.
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    command.downgrade(config, "gifts@base")
    assert not (TABLES | DROPPED) & set(sa.inspect(engine).get_table_names())
    engine.dispose()


# --------------------------------------------- gifts0002 -> gifts0003: the nudge switch


def database_at_0002(tmp_path: Path) -> sa.Engine:
    """Three people at gifts0002: the owner and an adult with active calendars, one without."""
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine, {})
    with make_session_factory(engine)() as db:
        db.add_all(
            [
                User(username="alex", password_hash="x", role="owner"),
                User(username="sam", password_hash="x", role="adult"),
                User(username="kim", password_hash="x", role="adult"),
            ]
        )
        db.commit()
    config = migrate.make_config(engine, {"gifts": MIGRATIONS})
    command.upgrade(config, "gifts0002")
    calendar = (
        "INSERT INTO gifts_calendars(id,owner_user_id,title,recipient_name,year,start_date,days,"
        "timezone,currency,status,created_at,updated_at) VALUES(:id,:owner,'t','r',2026,"
        "'2026-12-01',24,'Europe/Vilnius','EUR',:status,'2026-11-29 10:00','2026-11-29 11:00')"
    )
    with engine.begin() as conn:
        conn.execute(sa.text(calendar), {"id": 1, "owner": 1, "status": "active"})
        conn.execute(sa.text(calendar), {"id": 2, "owner": 1, "status": "archived"})
        conn.execute(sa.text(calendar), {"id": 3, "owner": 2, "status": "active"})
        conn.execute(sa.text(calendar), {"id": 4, "owner": 3, "status": "archived"})
    return engine


def test_the_owners_live_calendars_keep_their_nudges_and_nobody_else_is_switched_on(
    tmp_path: Path,
) -> None:
    engine = database_at_0002(tmp_path)
    before = {t: rows(engine, f"SELECT * FROM {t}") for t in sorted(FIRST_TABLES)}  # noqa: S608
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    assert rows(engine, "SELECT user_id, nudges_on FROM gifts_settings") == [
        {"user_id": 1, "nudges_on": 1}
    ]
    # Not one existing row changed.
    assert {t: rows(engine, f"SELECT * FROM {t}") for t in sorted(FIRST_TABLES)} == before  # noqa: S608
    command.downgrade(migrate.make_config(engine, {"gifts": MIGRATIONS}), "gifts0002")
    assert "gifts_settings" not in sa.inspect(engine).get_table_names()
    assert {t: rows(engine, f"SELECT * FROM {t}") for t in sorted(FIRST_TABLES)} == before  # noqa: S608
    engine.dispose()


def test_an_owner_with_no_active_calendar_starts_off(tmp_path: Path) -> None:
    engine = database_at_0002(tmp_path)
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE gifts_calendars SET status = 'archived' WHERE id = 1"))
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    assert rows(engine, "SELECT user_id FROM gifts_settings") == []
    engine.dispose()


# ------------------------------------------- gifts0003 -> gifts0004: the Birthdays list


def test_birthdays_arrive_without_touching_a_single_existing_row(tmp_path: Path) -> None:
    """gifts0004 only adds: two tables, and four columns with defaults on ``gifts_settings``."""
    engine = database_at_0002(tmp_path)
    config = migrate.make_config(engine, {"gifts": MIGRATIONS})
    command.upgrade(config, "gifts0003")
    kept = sorted(FIRST_TABLES)
    before = {t: rows(engine, f"SELECT * FROM {t}") for t in kept}  # noqa: S608
    old_settings = rows(engine, "SELECT * FROM gifts_settings")
    assert [row["user_id"] for row in old_settings] == [1]

    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    assert {t: rows(engine, f"SELECT * FROM {t}") for t in kept} == before  # noqa: S608
    assert rows(engine, "SELECT * FROM gifts_settings") == [
        old_settings[0]
        | {
            "window_days": 30,
            "star_window_days": 180,
            "home_groups": "family,friends,other",
            "timezone": "Europe/Vilnius",
        }
    ]
    assert set(sa.inspect(engine).get_table_names()) >= BIRTHDAY_TABLES
    assert rows(engine, "SELECT * FROM gifts_persons") == []

    # Down again: the birthday tables and columns go, the old settings row is as it was.
    command.downgrade(config, "gifts0003")
    assert not BIRTHDAY_TABLES & set(sa.inspect(engine).get_table_names())
    assert rows(engine, "SELECT * FROM gifts_settings") == old_settings
    assert {t: rows(engine, f"SELECT * FROM {t}") for t in kept} == before  # noqa: S608
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    engine.dispose()
