import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select

from homehub import cli
from homehub.core import spaces
from homehub.core.config import get_settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import AuditEvent, User
from homehub.core.security import verify_password


def test_create_user_reads_password_from_stdin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    get_settings.cache_clear()
    try:
        cli.main(["migrate"])
        monkeypatch.setattr("sys.stdin", io.StringIO("a-long-enough-password\n"))
        cli.main(["create-user", "bob"])
        engine = make_engine(get_settings())
        with make_session_factory(engine)() as db:
            user = db.scalar(select(User).where(User.username == "bob"))
        engine.dispose()
    finally:
        get_settings.cache_clear()
    assert user is not None
    assert verify_password(user.password_hash, "a-long-enough-password")


def test_short_password_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    with pytest.raises(SystemExit):
        cli.read_password()


@pytest.fixture
def hub_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    monkeypatch.delenv("HUB_OWNER", raising=False)
    get_settings.cache_clear()
    cli.main(["migrate"])
    yield
    get_settings.cache_clear()


def make(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("a-long-enough-password\n"))
    cli.main(["create-user", *args])


def users() -> list[tuple[str, str, str | None]]:
    engine = make_engine(get_settings())
    try:
        with make_session_factory(engine)() as db:
            return [
                (u.username, u.role, u.display_name)
                for u in db.scalars(select(User).order_by(User.id))
            ]
    finally:
        engine.dispose()


def test_first_user_is_owner_and_everyone_gets_a_private_space(
    hub_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    make(monkeypatch, "kira", "--display-name", "Kira")
    make(monkeypatch, "ann")
    assert users() == [("kira", "owner", "Kira"), ("ann", "adult", None)]
    engine = make_engine(get_settings())
    with make_session_factory(engine)() as db:
        for user in db.scalars(select(User)):
            assert spaces.personal_space_id(db, user.id) is not None
        assert list(db.scalars(select(AuditEvent.action))) == ["user_created", "user_created"]
    engine.dispose()


@pytest.mark.parametrize("name", ["A", "x", "Ann", "-ann", "a b", "a" * 33, "ann!", "ąžuolas"])
def test_create_user_refuses_bad_usernames(
    hub_env: None, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    with pytest.raises(SystemExit):
        make(monkeypatch, name)
    assert users() == []


def test_create_user_refuses_a_duplicate(hub_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    make(monkeypatch, "ann")
    with pytest.raises(SystemExit, match="already exists"):
        make(monkeypatch, "ann")


def test_people(
    hub_env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make(monkeypatch, "kira")
    make(monkeypatch, "ann")
    capsys.readouterr()
    cli.main(["people"])
    assert capsys.readouterr().out.splitlines() == [
        "1\tkira\towner\tactive",
        "2\tann\tadult\tactive",
    ]


def test_set_owner(hub_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    make(monkeypatch, "kira")
    make(monkeypatch, "ann")
    cli.main(["set-owner", "ann"])
    assert [(u, r) for u, r, _ in users()] == [("kira", "adult"), ("ann", "owner")]
    cli.main(["set-owner", "ann"])  # already the owner: no change
    with pytest.raises(SystemExit, match="No user"):
        cli.main(["set-owner", "nobody"])
    engine = make_engine(get_settings())
    with make_session_factory(engine)() as db:
        events = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "owner_changed")))
        assert [(e.subject_user_id, e.detail) for e in events] == [(2, "from user 1")]
    engine.dispose()


def test_downgrade(hub_env: None) -> None:
    cli.main(["downgrade", "core@core0002"])
    engine = make_engine(get_settings())
    with engine.connect() as conn:
        assert (
            conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "core0002"
        )
    engine.dispose()
    cli.main(["migrate"])


def test_create_user_function_keeps_its_signature(hub_env: None) -> None:
    cli.create_user(get_settings(), "qa", "a-long-enough-password")
    cli.create_user(get_settings(), "qa-home-a", "a-long-enough-password")
    assert [(u, r) for u, r, _ in users()] == [("qa", "owner"), ("qa-home-a", "adult")]


def test_plain_user_rows_follow_the_first_user_rule(hub_env: None) -> None:
    """Code that builds ``User(username=..., password_hash=...)`` (module tests) still gets an
    owner: the first such user while there is none. An explicit role is never changed."""
    engine = make_engine(get_settings())
    with make_session_factory(engine)() as db:
        db.add(User(username="adult-first", password_hash="x", role="adult"))
        db.commit()
        db.add_all(
            [User(username="one", password_hash="x"), User(username="two", password_hash="x")]
        )
        db.commit()
        db.add(User(username="three", password_hash="x"))
        db.commit()
    engine.dispose()
    assert [(u, r) for u, r, _ in users()] == [
        ("adult-first", "adult"),
        ("one", "owner"),
        ("two", "adult"),
        ("three", "adult"),
    ]
