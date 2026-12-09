"""Gifts in a family Hub: open to every person, private per giver, deletable per giver.

The core's isolation kit walks every route this module registers with two givers in two fresh
databases. Gifts keeps ``owner_user_id`` (no ``space_id``), so
the snapshot is our own: every gifts row of one giver plus their photo files.
"""

import hashlib
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core import purge
from homehub.core.models import User
from homehub.testing import add_user, client_for, route_census
from homehub.testing.isolation import IsolationCase, run_isolation
from sqlalchemy import Table, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_gifts import MIGRATIONS, config, service
from homehub_gifts.models import Base, Calendar, GiverSettings, Person, PersonYear
from tests.conftest import (
    ALEX,
    API,
    EP,
    SAM,
    TOKEN,
    Clock,
    bearer,
    make_calendar,
    make_settings,
    patch_door,
    picture,
    upload,
)

C = f"{API}/calendars/{{calendar_id}}"
P = f"{API}/people/{{person_id}}"
# Every route the module registers. There is no public route (the recipient side is gone) and no
# token route (the agent status went with the reminders).
ROUTES = {
    ("GET", f"{API}/calendars"),
    ("POST", f"{API}/calendars"),
    ("GET", C),
    ("PATCH", C),
    ("DELETE", C),
    ("GET", f"{C}/doors/{{day}}"),
    ("PATCH", f"{C}/doors/{{day}}"),
    ("POST", f"{C}/doors/{{day}}/advance"),
    ("POST", f"{C}/photos"),
    ("GET", f"{C}/photos/{{photo_id}}"),
    ("DELETE", f"{C}/photos/{{photo_id}}"),
    ("GET", f"{API}/idea-seeds"),
    ("GET", f"{C}/ideas"),
    ("POST", f"{C}/ideas"),
    ("POST", f"{C}/ideas/{{idea_id}}/use"),
    ("DELETE", f"{C}/ideas/{{idea_id}}"),
    ("POST", f"{C}/days/swap"),
    ("GET", f"{API}/birthdays"),
    ("PATCH", f"{API}/birthdays/settings"),
    ("POST", f"{API}/people"),
    ("PATCH", P),
    ("DELETE", P),
    ("PATCH", f"{P}/years/{{year}}"),
}
TABLES = (
    "gifts_calendars",
    "gifts_doors",
    "gifts_photos",
    "gifts_ideas",
    "gifts_settings",
    "gifts_persons",
    "gifts_person_years",
)


# ------------------------------------------------------------------------------ the case


def make_app(folder: Path) -> FastAPI:
    folder.mkdir(parents=True)
    settings = make_settings(folder)
    from homehub.core.db import make_engine

    engine = make_engine(settings)
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    engine.dispose()
    return create_app(settings, eps=[EP])


def _ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, (response.request.url.path, response.status_code)
    return response.json() if response.content else None


def seed(client: TestClient, tag: str) -> dict[str, Any]:
    """A calendar with a title, several filled days, a photo, an idea, a patch; and a person
    on the Birthdays list with two years of gifts and the giver's own settings."""
    calendar = _ok(
        client.post(
            f"{API}/calendars",
            json={"title": f"Advent {tag}", "recipient_name": tag, "start_date": "2026-12-01"},
        ),
        201,
    )
    cid = calendar["id"]
    _ok(
        client.patch(
            f"{API}/calendars/{cid}", json={"title": f"Advent {tag} v2", "budget_cents": 9000}
        )
    )
    for day in (1, 2, 3):
        _ok(
            client.patch(
                f"{API}/calendars/{cid}/doors/{day}",
                json={
                    "gift_name": f"Gift {day} {tag}",
                    "notes": f"Hide it in the shelf {tag}",
                    "shop": f"Shop {tag}",
                    "link_url": f"https://example.com/{tag}/{day}",
                    "price_cents": 500 * day,
                },
            )
        )
    photo = _ok(upload(client, cid, picture(), day=2), 201)
    idea = _ok(client.post(f"{API}/calendars/{cid}/ideas", json={"text": f"Socks {tag}"}), 201)
    person = _ok(
        client.post(
            f"{API}/people",
            json={
                "name": f"Robin {tag}",
                "group": "friends",
                "birth_day": 20,
                "birth_month": 12,
                "birth_year": 1990,
                "starred": True,
                "ideas": f"Mentioned a kettle {tag}",
            },
        ),
        201,
    )
    pid = person["id"]
    _ok(client.patch(f"{API}/people/{pid}/years/2025", json={"gift": f"Mug {tag}", "bought": True}))
    _ok(client.patch(f"{API}/people/{pid}/years/2026", json={"gift": f"Scarf {tag}"}))
    _ok(client.patch(f"{API}/birthdays/settings", json={"window_days": 45}))
    return {
        "calendar_id": cid,
        "day": 2,
        "photo_id": photo["id"],
        "idea_id": idea["id"],
        "person_id": pid,
        "year": 2026,
    }


def mutate(client: TestClient, ids: dict[str, Any]) -> None:
    """Every write of a giver, on their own ids."""
    cal = f"{API}/calendars/{ids['calendar_id']}"
    day = ids["day"]
    _ok(client.patch(cal, json={"title": "Changed", "budget_cents": 100}))
    _ok(client.patch(f"{cal}/doors/{day}", json={"gift_name": "Changed", "notes": "x"}))
    _ok(client.post(f"{cal}/doors/{day}/advance"))
    _ok(client.post(f"{cal}/days/swap", json={"a": day, "b": 9}))
    _ok(upload(client, ids["calendar_id"], picture("PNG"), day=4), 201)
    idea = _ok(client.post(f"{cal}/ideas", json={"text": "Another"}), 201)
    _ok(client.post(f"{cal}/ideas/{idea['id']}/use", json={"day": 5}))
    _ok(client.delete(f"{cal}/ideas/{ids['idea_id']}"), 204)
    _ok(client.delete(f"{cal}/photos/{ids['photo_id']}"), 204)
    spare = _ok(client.post(f"{API}/calendars", json={"title": "Spare"}), 201)
    _ok(upload(client, spare["id"], picture()), 201)
    _ok(client.delete(f"{API}/calendars/{spare['id']}"), 204)
    person = f"{API}/people/{ids['person_id']}"
    _ok(client.patch(person, json={"name": "Changed", "gift_on": False, "birth_month": 3}))
    _ok(client.patch(f"{person}/years/{ids['year']}", json={"gift": "Changed", "bought": True}))
    _ok(client.patch(f"{person}/years/2030", json={"gift": "Far ahead"}))
    _ok(
        client.patch(
            f"{API}/birthdays/settings",
            json={"window_days": 7, "home_groups": ["other"], "timezone": "UTC"},
        )
    )
    extra = _ok(
        client.post(
            f"{API}/people",
            json={"name": "Spare", "group": "other", "birth_day": 1, "birth_month": 1},
        ),
        201,
    )
    _ok(client.patch(f"{API}/people/{extra['id']}/years/2027", json={"bought": True}))
    _ok(client.delete(f"{API}/people/{extra['id']}"), 204)


def scrub(value: Any) -> Any:
    """Timestamps out (there is no share token any more)."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if not k.endswith("_at")}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def _tables() -> dict[str, Table]:
    return {name: Base.metadata.tables[name] for name in TABLES}


def giver_snapshot(app: FastAPI, username: str) -> dict[str, list[tuple[Any, ...]]]:
    """Every gifts row of one giver (raw values, by primary key) and their photo files."""
    factory: sessionmaker[Session] = app.state.session_factory
    t = _tables()
    with factory() as db:
        uid = db.scalar(select(User.id).where(User.username == username))
        assert uid is not None
        calendars = select(t["gifts_calendars"].c.id).where(
            t["gifts_calendars"].c.owner_user_id == uid
        )
        where = {
            "gifts_calendars": t["gifts_calendars"].c.owner_user_id == uid,
            "gifts_doors": t["gifts_doors"].c.calendar_id.in_(calendars),
            "gifts_photos": t["gifts_photos"].c.owner_user_id == uid,
            "gifts_ideas": t["gifts_ideas"].c.owner_user_id == uid,
            "gifts_settings": t["gifts_settings"].c.user_id == uid,
            "gifts_persons": t["gifts_persons"].c.owner_user_id == uid,
            "gifts_person_years": t["gifts_person_years"].c.person_id.in_(
                select(t["gifts_persons"].c.id).where(t["gifts_persons"].c.owner_user_id == uid)
            ),
        }
        out = {
            name: [
                tuple(row)
                for row in db.execute(
                    select(table).where(where[name]).order_by(*table.primary_key.columns)
                )
            ]
            for name, table in t.items()
        }
    folder = config.data_dir(app.state.settings) / "photos" / str(uid)
    out["files"] = [
        (p.relative_to(folder).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest())
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    ]
    return out


CASE = IsolationCase(
    module="gifts",
    make_app=make_app,
    seed=seed,
    mutate=mutate,
    bodies={
        ("POST", f"{API}/calendars"): {"title": "x", "start_date": "2026-12-01"},
        ("PATCH", C): {"title": "x"},
        ("DELETE", C): None,
        ("PATCH", f"{C}/doors/{{day}}"): {"gift_name": "x"},
        ("POST", f"{C}/doors/{{day}}/advance"): None,
        # Raw picture body; the calendar check runs before the body is read, so a foreign id is
        # a 404 with no body at all. Uploads themselves: test_photos.py.
        ("POST", f"{C}/photos"): None,
        ("DELETE", f"{C}/photos/{{photo_id}}"): None,
        ("POST", f"{C}/ideas"): {"text": "x"},
        ("POST", f"{C}/ideas/{{idea_id}}/use"): {"day": 1},
        ("DELETE", f"{C}/ideas/{{idea_id}}"): None,
        ("POST", f"{C}/days/swap"): {"a": 5, "b": 6},
        ("PATCH", f"{API}/birthdays/settings"): {"window_days": 31},
        ("POST", f"{API}/people"): {
            "name": "x",
            "group": "other",
            "birth_day": 1,
            "birth_month": 1,
        },
        ("PATCH", P): {"name": "x"},
        ("DELETE", P): None,
        ("PATCH", f"{P}/years/{{year}}"): {"gift": "x", "bought": True},
    },
    foreign_bodies=[
        # Another giver's photo on my own day.
        ("PATCH", f"{C}/doors/{{day}}", lambda own, foreign: {"photo_id": foreign["photo_id"]}),
    ],
    scrub=scrub,
    snapshot=giver_snapshot,
)


@pytest.fixture
def own_data_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    """Photos next to each world's database, so the two worlds share no folder."""
    monkeypatch.delenv(config.DATA_DIR_VAR)


def test_givers_are_kept_apart(tmp_path: Path, clock: Clock, own_data_dir: None) -> None:
    run_isolation(CASE, tmp_path)


def test_census_lists_every_route_the_module_registers(tmp_path: Path, clock: Clock) -> None:
    app = make_app(tmp_path / "census")
    assert route_census(app, "gifts") == ROUTES
    assert set(CASE.exempt) | set(CASE.bodies) | {r for r in ROUTES if r[0] == "GET"} == ROUTES
    for reason in CASE.exempt.values():
        assert "::test_" in reason  # every exemption names the test that covers it


# ---------------------------------------------------------------------------------- the gate


def test_declared_open_to_every_person_private_per_person(app: FastAPI) -> None:
    spec = next(m for m in app.state.modules if m.name == "gifts").spec
    assert (spec.access, spec.spaces) == ("all", "personal")
    assert spec.purge_user is not None and spec.purge_space is not None


@pytest.fixture
def family(tmp_path: Path, clock: Clock) -> Iterator[tuple[FastAPI, TestClient]]:
    """A Hub with an owner and an adult without any grant; the adult has a calendar."""
    app = make_app(tmp_path / "family")
    add_user(app, "zoe", role="owner")
    add_user(app, "kim")  # adult, no grant
    with client_for(app, "kim") as kim:
        yield app, kim


def test_an_adult_without_a_grant_reaches_every_giver_route(
    family: tuple[FastAPI, TestClient],
) -> None:
    app, kim = family
    ids = seed(kim, "KIM")
    cal = f"{API}/calendars/{ids['calendar_id']}"
    for path in (
        f"{API}/calendars",
        f"{API}/idea-seeds",
        f"{API}/birthdays",
        cal,
        f"{cal}/doors/2",
        f"{cal}/ideas",
        f"{cal}/photos/{ids['photo_id']}",
    ):
        assert kim.get(path).status_code == 200, path
    mutate(kim, ids)  # every write answers 2xx (checked inside)
    assert route_census(app, "gifts") == ROUTES


def test_no_route_is_public(family: tuple[FastAPI, TestClient]) -> None:
    """No cookie, a junk cookie or the agent token: every route is a 401."""
    app, kim = family
    ids = seed(kim, "KIM")
    with TestClient(app) as stranger, TestClient(app) as junk, TestClient(app) as agent:
        junk.cookies.set(app.state.settings.cookie_name, "not-a-session")
        agent.headers.update(bearer(TOKEN))
        for method, path in sorted(ROUTES):
            url = path.format(**ids)
            for client in (stranger, junk, agent):
                answer = client.request(method, url)
                assert answer.status_code == 401, (method, path)
                assert b"KIM" not in answer.content


def test_the_reminder_routes_are_gone(family: tuple[FastAPI, TestClient]) -> None:
    """No reminders: no agent status, no nudge switch. Nothing answers."""
    app, kim = family
    seed(kim, "KIM")
    with TestClient(app) as agent:
        for url in (f"{API}/agent/status", f"{API}/agent/status?user=kim"):
            answer = agent.get(url, headers=bearer(TOKEN))
            assert answer.status_code == 404, url
            assert b"KIM" not in answer.content
    assert kim.get(f"{API}/settings").status_code == 404
    assert kim.patch(f"{API}/settings", json={"nudges_on": True}).status_code == 404


# ---------------------------------------------------------------------------------- purge


def _two_givers(alex: TestClient, sam: TestClient) -> None:
    for client, tag in ((alex, "ALEX"), (sam, "SAM")):
        ids = seed(client, tag)
        second = make_calendar(client, title=f"Second {tag}")
        patch_door(client, second["id"], 1, gift_name=f"Book {tag}")
        _ok(upload(client, second["id"], picture("PNG"), day=1), 201)
        _ok(upload(client, ids["calendar_id"], picture(size=(320, 200))), 201)  # on no day


def _old_switches(app: FastAPI) -> None:
    """The nudge switch of gifts0003, on for both givers: purge clears those rows too."""
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as db:
        for uid in db.scalars(select(User.id).where(User.username.in_((ALEX, SAM)))):
            db.merge(GiverSettings(user_id=uid, nudges_on=True, updated_at=datetime(2026, 11, 29)))
        db.commit()


def _deactivate(app: FastAPI, username: str) -> None:
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as db:
        user = db.scalar(select(User).where(User.username == username))
        assert user is not None
        user.is_active = False
        db.commit()


def _sam_folder(app: FastAPI) -> Path:
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as db:
        uid = db.scalar(select(User.id).where(User.username == SAM))
    return config.data_dir(app.state.settings) / "photos" / str(uid)


def test_purge_user_removes_one_giver_and_leaves_the_other_byte_for_byte(
    app: FastAPI, alex: TestClient, sam: TestClient
) -> None:
    _two_givers(alex, sam)
    _old_switches(app)
    alex_before = giver_snapshot(app, ALEX)
    sam_before = giver_snapshot(app, SAM)
    folder = _sam_folder(app)
    assert all(sam_before.values()) and len(sam_before["files"]) == 3
    assert folder.is_dir()

    _deactivate(app, SAM)
    purge.purge_user(app.state.session_factory, app.state.modules, SAM)

    assert giver_snapshot(app, ALEX) == alex_before
    assert not folder.exists()
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as db:
        assert db.scalar(select(User).where(User.username == SAM)) is None
        owners = set(db.scalars(select(Calendar.owner_user_id)))
        assert len(owners) == 1
        for name, table in _tables().items():
            if "owner_user_id" in table.c:
                assert set(db.scalars(select(table.c.owner_user_id))) == owners, name
        assert set(db.scalars(select(_tables()["gifts_settings"].c.user_id))) == owners
        assert len(db.execute(select(_tables()["gifts_doors"])).all()) == 2 * 24
        # Sam's person and both of their years are gone; Alex's are all there.
        kept = set(db.scalars(select(Person.id)))
        assert len(kept) == 1
        years = db.execute(select(PersonYear.person_id, PersonYear.year)).all()
        assert {person_id for person_id, _ in years} == kept
        assert sorted(year for _, year in years) == [2025, 2026]
    assert [p["name"] for p in alex.get(f"{API}/birthdays").json()["people"]] == ["Robin ALEX"]
    assert alex.get(f"{API}/calendars").status_code == 200


def test_a_purge_that_rolls_back_keeps_the_files(
    app: FastAPI, alex: TestClient, sam: TestClient
) -> None:
    _two_givers(alex, sam)
    _old_switches(app)
    sam_before = giver_snapshot(app, SAM)
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as db:
        uid = db.scalar(select(User.id).where(User.username == SAM))
        assert uid is not None
        service.purge_user(db, uid, config.data_dir(app.state.settings))
        db.rollback()
    assert giver_snapshot(app, SAM) == sam_before

    with factory() as db:  # and a plain commit removes them
        service.purge_user(db, uid, config.data_dir(app.state.settings))
        db.commit()
    assert not any(giver_snapshot(app, SAM).values())
    assert not _sam_folder(app).exists()
    assert len(giver_snapshot(app, ALEX)["files"]) == 3
