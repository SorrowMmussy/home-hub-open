"""The helpers of ``homehub.testing``: users, spaces, snapshot, census, raw-SQL scan and gate."""

import subprocess
import sys
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from sqlalchemy import Integer, String, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

import homehub.testing as kit
from homehub import migrate
from homehub.app import create_app
from homehub.core import spaces
from homehub.core.db import make_engine
from homehub.core.models import ModuleGrant, User
from homehub.core.scope import SpaceScoped
from homehub.modules import GROUP, LoadedModule
from homehub.testing import (
    add_user,
    assert_gated,
    assert_no_raw_sql,
    client_for,
    grant,
    personal_space,
    route_census,
    share,
    snapshot,
)
from tests.conftest import make_settings
from tests.fake_scoped_module import PREFIX, Note, NoteLine
from tests.fake_scoped_module.case import make_app, seed

FAKE_PACKAGE = Path(__file__).parent / "fake_scoped_module"
NOTE_COLUMNS = [c.name for c in Note.__table__.columns]
LINE_COLUMNS = [c.name for c in NoteLine.__table__.columns]


class AbsentBase(DeclarativeBase):
    pass


class Absent(SpaceScoped, AbsentBase):
    """A scoped model whose table is in no test database: snapshot must leave it out."""

    __tablename__ = "tt_absent"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(10))


def test_import_pulls_in_neither_pytest_nor_the_test_client() -> None:
    code = (
        "import sys, homehub.testing, homehub.testing.isolation;"
        "bad = [m for m in ('pytest', 'fastapi.testclient', 'httpx') if m in sys.modules];"
        "print(','.join(bad))"
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == ""


def test_public_api_is_exactly_this() -> None:
    import homehub.testing.isolation as isolation

    assert set(kit.__all__) == {
        "PASSWORD",
        "add_user",
        "client_for",
        "personal_space",
        "share",
        "grant",
        "snapshot",
        "route_census",
        "assert_no_raw_sql",
        "assert_gated",
    }
    assert set(isolation.__all__) == {"IsolationCase", "run_isolation", "run_shared"}
    assert kit.PASSWORD == "correct horse battery"


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    built = make_app()(tmp_path)
    add_user(built, "zoe", role="owner")
    add_user(built, "ann")
    add_user(built, "bob")
    return built


def test_add_user_makes_a_person_with_a_private_space(app: FastAPI) -> None:
    with app.state.session_factory() as db:
        users = {u.username: u for u in db.scalars(select(User))}
        assert users["zoe"].role == "owner" and users["ann"].role == "adult"
        # Hashed once per process: every user of the kit carries the same cached hash.
        assert users["ann"].password_hash == users["bob"].password_hash
        for user in users.values():
            assert spaces.personal_space_id(db, user.id) == personal_space(app, user.username)
    assert personal_space(app, "ann") != personal_space(app, "bob")
    with pytest.raises(AssertionError, match="no user named 'nobody'"):
        personal_space(app, "nobody")


def test_client_for_logs_in_with_its_own_cookie_jar(app: FastAPI) -> None:
    ann, bob = client_for(app, "ann"), client_for(app, "bob")
    assert ann.get("/api/auth/me").json()["username"] == "ann"
    assert bob.get("/api/auth/me").json()["username"] == "bob"
    with pytest.raises(AssertionError, match="login as 'ann' answered 401"):
        client_for(app, "ann", "wrong password")


def test_client_for_says_when_the_cookie_is_secure(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, cookie_secure=True)
    engine = make_engine(settings)
    migrate.upgrade(engine)
    engine.dispose()
    app = create_app(settings, eps=[])
    add_user(app, "ann")
    with pytest.raises(AssertionError, match="cookie_secure=False"):
        client_for(app, "ann")


def test_share_and_grant(app: FastAPI) -> None:
    add_user(app, "cat")
    active = share(app, "ann", ["bob"], roles={"bob": "viewer"})
    pending = share(app, "ann", ["cat"], name="Trip", accept=False)
    with app.state.session_factory() as db:
        ids = {u.username: u.id for u in db.scalars(select(User))}
        members = {m.user_id: (m.role, m.status) for m, _ in spaces.members_of(db, active)}
        assert members == {ids["ann"]: ("manager", "active"), ids["bob"]: ("viewer", "active")}
        member = spaces.membership(db, pending, ids["cat"])
        assert member is not None and (member.role, member.status) == ("editor", "invited")
    grant(app, "bob", "fakescoped")
    grant(app, "bob", "fakescoped")  # idempotent
    with app.state.session_factory() as db:
        row = db.get(ModuleGrant, (ids["bob"], "fakescoped"))
        assert row is not None and row.granted_by == ids["zoe"]


def test_snapshot_holds_one_space_raw_and_ordered(app: FastAPI) -> None:
    ann, bob = client_for(app, "ann"), client_for(app, "bob")
    seed(bob, "B")
    empty = snapshot(app, personal_space(app, "ann"))
    assert empty == {"fakescoped_note_lines": [], "fakescoped_notes": []}  # no tt_absent
    ids = seed(ann, "A")
    ann.post(f"{PREFIX}/notes", json={"title": "third"})
    dump = snapshot(app, personal_space(app, "ann"))
    space = personal_space(app, "ann")
    notes = [dict(zip(NOTE_COLUMNS, row, strict=True)) for row in dump["fakescoped_notes"]]
    assert [n["id"] for n in notes] == sorted(n["id"] for n in notes)
    assert {n["space_id"] for n in notes} == {space}
    assert [n["title"] for n in notes] == ["shopping A", "chores A", "third"]
    (line,) = dump["fakescoped_note_lines"]
    assert dict(zip(LINE_COLUMNS, line, strict=True)) == {
        "id": ids["line_id"],
        "space_id": space,
        "note_id": ids["note_id"],
        "text": "A",
        "blob": b"A",  # bytes kept raw
    }
    assert snapshot(app, 999) == {"fakescoped_note_lines": [], "fakescoped_notes": []}


def test_route_census_lists_every_route_of_the_module(app: FastAPI) -> None:
    p = PREFIX
    assert route_census(app, "fakescoped") == {
        ("GET", f"{p}/notes"),
        ("GET", f"{p}/notes/{{note_id}}"),
        ("POST", f"{p}/notes"),
        ("PATCH", f"{p}/notes/{{note_id}}"),
        ("DELETE", f"{p}/notes/{{note_id}}"),
        ("POST", f"{p}/notes/delete-done"),
        ("GET", f"{p}/count"),
        ("GET", f"{p}/search"),
        ("POST", f"{p}/lines"),
        ("GET", f"{p}/notes/{{note_id}}/lines"),
        ("DELETE", f"{p}/lines/{{line_id}}"),
        ("GET", f"{p}/agent/summary"),
    }
    with pytest.raises(AssertionError, match="'nope' is not loaded"):
        route_census(app, "nope")


def test_route_census_sees_a_new_route_and_leaves_out_head_and_options(tmp_path: Path) -> None:
    assert ("POST", f"{PREFIX}/notes/{{note_id}}/archive") in route_census(
        make_app("new_route")(tmp_path), "fakescoped"
    )
    app = FastAPI()
    router = APIRouter(prefix="/api/x")
    router.add_api_route("/a", lambda: None, methods=["GET", "HEAD", "OPTIONS"])
    router.add_api_route("/b/{item_id}", lambda: None, methods=["PUT"])
    before = len(app.router.routes)
    app.include_router(router)
    app.state.modules = [LoadedModule("x", None, routes=tuple(app.router.routes[before:]))]
    assert route_census(app, "x") == {("GET", "/api/x/a"), ("PUT", "/api/x/b/{item_id}")}


PLANTED = """\
from sqlalchemy import text
rows = db.execute(text("select 1"))
db.connection().exec_driver_sql("delete from x")
count = select(func.count()).select_from(Note.__table__)
t = sa.table("budget_tx")
other = table("budget_tx")
# text( in a comment is fine
ctx = ssl.create_default_context()
"""


def test_assert_no_raw_sql_finds_each_needle(tmp_path: Path) -> None:
    (tmp_path / "pkg" / "migrations" / "versions").mkdir(parents=True)
    (tmp_path / "pkg" / "routes.py").write_text(PLANTED)
    (tmp_path / "pkg" / "clean.py").write_text("from sqlalchemy import select\n")
    (tmp_path / "pkg" / "migrations" / "versions" / "m1.py").write_text(PLANTED)
    with pytest.raises(AssertionError) as info:
        assert_no_raw_sql(tmp_path / "pkg")
    message = str(info.value)
    for hit in (
        "routes.py:2: text(",
        "routes.py:3: .exec_driver_sql(",
        "routes.py:4: .__table__",
        "routes.py:5: sa.table(",
        "routes.py:6:  table(",
    ):
        assert hit in message, message
    assert "5 hits" in message  # not the import, the comment, ssl's context(, or migrations/
    assert "select 1" not in message and "budget_tx" not in message
    allow = [f"routes.py:{n}" for n in ("text(", ".exec_driver_sql(", ".__table__", "sa.table(")]
    with pytest.raises(AssertionError, match="1 hits"):
        assert_no_raw_sql(tmp_path / "pkg", allow=allow)
    assert_no_raw_sql(tmp_path / "pkg", allow=[*allow, "routes.py: table("])


def test_assert_no_raw_sql_catches_the_fake_count(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match=r"leaks\.py:\d+: \.__table__"):
        assert_no_raw_sql(FAKE_PACKAGE)
    assert_no_raw_sql(FAKE_PACKAGE, allow=["leaks.py:.__table__"])
    with pytest.raises(AssertionError, match="is not a folder"):
        assert_no_raw_sql(tmp_path / "missing")


def gate_app(tmp_path: Path, func: str) -> FastAPI:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine)
    engine.dispose()
    app = create_app(settings, eps=[EntryPoint("fake", f"tests.fake_module:{func}", GROUP)])
    add_user(app, "zoe", role="owner")
    add_user(app, "adam")
    return app


def test_assert_gated_passes_on_a_closed_module(tmp_path: Path) -> None:
    app = gate_app(tmp_path, "register")
    assert_gated(app, "fake", outsider="adam")
    assert_gated(app, "fake", outsider="adam", exempt={("POST", "/api/fake/echo"): "test"})


def test_assert_gated_fails_on_an_open_route(tmp_path: Path) -> None:
    app = gate_app(tmp_path, "register_open")
    with pytest.raises(AssertionError) as info:
        assert_gated(app, "fake", outsider="adam")
    assert "GET /api/fake/ping answered 200" in str(info.value)
    assert "POST /api/fake/echo answered 422" in str(info.value)


def test_assert_gated_fails_for_a_person_with_a_grant(tmp_path: Path) -> None:
    app = gate_app(tmp_path / "a", "register")
    grant(app, "adam", "fake")
    with pytest.raises(AssertionError, match="GET /api/fake/ping answered 200"):
        assert_gated(app, "fake", outsider="adam")


def test_assert_gated_fills_params_and_refuses_stale_exemptions(app: FastAPI) -> None:
    # An ``access="all"`` module is open to every adult: every route fails, with its params filled.
    with pytest.raises(AssertionError) as info:
        assert_gated(app, "fakescoped", outsider="ann", params={"note_id": 999})
    assert f"GET {PREFIX}/notes/{{note_id}} answered 404" in str(info.value)
    with pytest.raises(AssertionError, match="stale exemptions"):
        assert_gated(app, "fakescoped", outsider="ann", exempt={("GET", "/gone"): "x"})
