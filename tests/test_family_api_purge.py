"""Deleting for real (``homehub.core.purge``) and the CLI: invite, reset-link, purge, purge-user."""

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, update

from homehub import cli
from homehub.core import gate, invites, purge, spaces
from homehub.core.config import get_settings
from homehub.core.models import (
    AuditEvent,
    HomeLayout,
    Invite,
    ModuleGrant,
    Space,
    SpaceMember,
    User,
    UserSession,
)
from homehub.core.scope import unscoped_session
from homehub.core.security import utcnow
from homehub.modules import LoadedModule, ModuleSpec
from tests.test_family_api_support import NOTES_SPEC, FakeNote, Hub

NOTES = LoadedModule("famnotes", None, NOTES_SPEC)
HOOKLESS = LoadedModule("famhookless", None, ModuleSpec(access="all", spaces="personal"))
SYSTEM = LoadedModule("famsystem", None, ModuleSpec())  # spaces="none": needs no hook


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    return Hub(tmp_path)


def private(hub: Hub, username: str) -> int:
    with hub.factory() as db:
        sid = spaces.personal_space_id(db, hub.user(username).id)
        assert sid is not None
        return sid


def note(hub: Hub, space_id: int, text: str, user_id: int | None = None) -> None:
    with unscoped_session(hub.factory) as db:
        db.add(FakeNote(space_id=space_id, text=text, user_id=user_id))
        db.commit()


def notes(hub: Hub) -> list[str]:
    with unscoped_session(hub.factory) as db:
        return sorted(db.scalars(select(FakeNote.text)))


def count(hub: Hub, model: type) -> int:
    with hub.factory() as db:
        return db.scalar(select(func.count()).select_from(model)) or 0


def household(hub: Hub) -> dict[str, int]:
    """ana (inactive) and bo, a shared Home ana manages with bo, notes everywhere, ana's rows."""
    ids = {"ana": hub.add_user("ana"), "bo": hub.add_user("bo")}
    with hub.factory() as db:
        ana, bo = db.get_one(User, ids["ana"]), db.get_one(User, ids["bo"])
        home = spaces.create_shared(db, ana, "Home", [bo.id])
        spaces.accept(db, home.id, bo)
        trip = spaces.create_shared(db, bo, "Trip", [ana.id])  # ana only invited
        ids["home"], ids["trip"] = home.id, trip.id
        gate.grant(db, ana.id, "famgrant", hub.owner_id)
        db.add(HomeLayout(user_id=ana.id, widgets=[{"id": "a:b"}]))
        invites.make_reset(db, db.get_one(User, hub.owner_id), ana, timedelta(hours=1))
        db.commit()
    note(hub, private(hub, "ana"), "ana private")
    note(hub, private(hub, "bo"), "bo private")
    note(hub, ids["home"], "home shared")
    note(hub, private(hub, "bo"), "ana keyed", user_id=ids["ana"])
    hub.login("ana")  # a session
    with hub.factory() as db:
        db.execute(update(User).where(User.id == ids["ana"]).values(is_active=False))
        db.commit()
    return ids


def test_purge_user_removes_the_person_and_keeps_everyone_elses(hub: Hub) -> None:
    ids = household(hub)
    ana_private = private(hub, "ana")
    purge.purge_user(hub.factory, [NOTES, SYSTEM], "ana")

    assert notes(hub) == ["bo private", "home shared"]
    with hub.factory() as db:
        assert db.get(User, ids["ana"]) is None
        assert db.get(Space, ana_private) is None
        for column in (
            Invite.user_id,
            ModuleGrant.user_id,
            UserSession.user_id,
            HomeLayout.user_id,
            SpaceMember.user_id,
        ):
            assert db.scalars(select(column).where(column == ids["ana"])).all() == [], column
        home = db.get_one(Space, ids["home"])
        assert home.archived_at is None
        bo_home = spaces.membership(db, ids["home"], ids["bo"])
        assert bo_home is not None and bo_home.role == "manager"  # handed over
        assert db.get(Space, ids["trip"]) is not None
        last = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc())).first()
        assert last is not None
        assert (last.action, last.subject_user_id, last.detail) == (
            "person_purged",
            ids["ana"],
            "ana",
        )
    hub.login("bo")  # bo is untouched


def test_the_next_person_never_gets_a_purged_persons_id(hub: Hub) -> None:
    """SQLite reuses the highest rowid unless the table is AUTOINCREMENT. A new person on the id
    of a purged one would read the old person's security log, inherit rows a module keyed by
    the user id, and the browser storage kept under ``hub:u<id>:``."""
    gone = hub.add_user("ana", display_name="Ana Old")  # the newest person
    with hub.factory() as db:
        spaces.audit(db, "person_renamed", actor_id=gone, subject_user_id=gone, detail="Ana Old")
        db.execute(update(User).where(User.id == gone).values(is_active=False))
        db.commit()
    purge.purge_user(hub.factory, [NOTES, SYSTEM], "ana")

    newcomer = hub.add_user("cleo")
    assert newcomer != gone
    lines = hub.login("cleo").get("/api/auth/security-log").json()
    assert [line["detail"] for line in lines if line["detail"]] == []


def test_a_purged_space_id_is_never_given_out_again(hub: Hub) -> None:
    hub.add_user("bo")
    with hub.factory() as db:
        bo = hub.user("bo")
        trip = spaces.create_shared(db, bo, "Trip", [])  # the newest space
        trip_id = trip.id
    purge.purge_space(hub.factory, [NOTES, SYSTEM], trip_id)
    with hub.factory() as db:
        again = spaces.create_shared(db, hub.user("bo"), "Again", [])
        assert again.id != trip_id
    assert private(hub, "kira") != trip_id


@pytest.mark.parametrize("who", ["active", "owner", "nobody"])
def test_purge_user_refuses(hub: Hub, who: str) -> None:
    hub.add_user("bo")
    if who == "owner":
        with hub.factory() as db:
            db.execute(update(User).where(User.id == hub.owner_id).values(is_active=False))
            db.commit()
    name = {"active": "bo", "owner": "kira", "nobody": "ghost"}[who]
    with pytest.raises(purge.PurgeError, match="nothing was deleted"):
        purge.purge_user(hub.factory, [NOTES], name)
    assert count(hub, User) == 2


def test_every_purge_refuses_without_a_hook_and_deletes_nothing(hub: Hub) -> None:
    ids = household(hub)
    before = (notes(hub), count(hub, User), count(hub, Space), count(hub, AuditEvent))
    message = "module famhookless cannot purge; nothing was deleted"
    with pytest.raises(purge.PurgeError, match=message):
        purge.purge_user(hub.factory, [NOTES, HOOKLESS], "ana")
    with pytest.raises(purge.PurgeError, match=message):
        purge.purge_space(hub.factory, [HOOKLESS], ids["home"])
    with pytest.raises(purge.PurgeError, match=message):
        purge.purge_due(hub.factory, [HOOKLESS], timedelta(0))
    assert (notes(hub), count(hub, User), count(hub, Space), count(hub, AuditEvent)) == before


def test_a_failing_hook_rolls_everything_back(hub: Hub) -> None:
    household(hub)

    def boom(_db: object, _space_id: int) -> None:
        raise RuntimeError("boom")

    broken = LoadedModule(
        "famzz", None, ModuleSpec(access="all", spaces="personal", purge_space=boom)
    )
    before = (notes(hub), count(hub, User), count(hub, SpaceMember), count(hub, AuditEvent))
    with pytest.raises(RuntimeError, match="boom"):
        purge.purge_user(hub.factory, [NOTES, broken], "ana")
    assert (
        notes(hub),
        count(hub, User),
        count(hub, SpaceMember),
        count(hub, AuditEvent),
    ) == before


def test_purge_due_takes_only_spaces_archived_long_enough(hub: Hub) -> None:
    ana_id = hub.add_user("ana")
    with hub.factory() as db:
        ana = db.get_one(User, ana_id)
        old = spaces.create_shared(db, ana, "Old", [])
        recent = spaces.create_shared(db, ana, "Recent", [])
        live = spaces.create_shared(db, ana, "Live", [])
        spaces.archive(db, old, ana)
        spaces.archive(db, recent, ana)
        db.execute(
            update(Space)
            .where(Space.id == old.id)
            .values(archived_at=utcnow() - timedelta(days=31))
        )
        db.commit()
    for space in (old, recent, live):
        note(hub, space.id, space.name)
    assert purge.purge_due(hub.factory, [NOTES]) == 1
    assert notes(hub) == ["Live", "Recent"]
    with hub.factory() as db:
        assert db.get(Space, old.id) is None
        assert spaces.membership(db, old.id, ana_id) is None
        assert db.get(Space, recent.id) is not None
        purged = db.scalars(select(AuditEvent).where(AuditEvent.action == "space_purged")).all()
        assert [(a.space_id, a.detail) for a in purged] == [(old.id, "Old")]
    assert purge.purge_due(hub.factory, [NOTES]) == 0


# --- CLI --------------------------------------------------------------------------------------


@pytest.fixture
def cli_hub(hub: Hub, monkeypatch: pytest.MonkeyPatch) -> Iterator[Hub]:
    monkeypatch.setenv("HUB_DATABASE_URL", hub.settings.database_url.get_secret_value())
    monkeypatch.setattr(cli, "loaded_modules", lambda settings, engine: [NOTES])
    get_settings.cache_clear()
    yield hub
    get_settings.cache_clear()


def test_cli_invite_prints_a_working_join_path(
    cli_hub: Hub, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["invite", "--hours", "2"])
    line = capsys.readouterr().out.strip()
    assert line.startswith("/join/") and "\n" not in line
    token = line.removeprefix("/join/")
    r = cli_hub.anon().get(f"/api/auth/invites/{token}")
    assert r.json() == {"kind": "join", "username": None}
    with cli_hub.factory() as db:
        invite = invites.find_open(db, token)
        assert invite is not None
        assert invite.expires_at - utcnow() < timedelta(hours=2, minutes=1)
    assert "invite_made" in cli_hub.actions()


def test_cli_reset_link(cli_hub: Hub, capsys: pytest.CaptureFixture[str]) -> None:
    cli_hub.add_user("ana")
    cli.main(["reset-link", "ana"])
    token = capsys.readouterr().out.strip().removeprefix("/join/")
    r = cli_hub.anon().get(f"/api/auth/invites/{token}")
    assert r.json() == {"kind": "reset", "username": "ana"}
    with pytest.raises(SystemExit, match="No user 'ghost'"):
        cli.main(["reset-link", "ghost"])


def test_cli_invite_without_an_owner(cli_hub: Hub) -> None:
    with cli_hub.factory() as db:
        db.execute(update(User).values(role="adult"))
        db.commit()
    with pytest.raises(SystemExit, match="no owner"):
        cli.main(["invite"])


def test_cli_purge_prints_the_count(cli_hub: Hub, capsys: pytest.CaptureFixture[str]) -> None:
    ana_id = cli_hub.add_user("ana")
    with cli_hub.factory() as db:
        ana = db.get_one(User, ana_id)
        old = spaces.create_shared(db, ana, "Old", [])
        spaces.archive(db, old, ana)
        db.execute(
            update(Space)
            .values(archived_at=utcnow() - timedelta(days=40))
            .where(Space.id == old.id)
        )
        db.commit()
    cli.main(["purge"])
    assert capsys.readouterr().out.strip() == "1"


def test_cli_purge_user_needs_yes(cli_hub: Hub, capsys: pytest.CaptureFixture[str]) -> None:
    ids = household(cli_hub)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["purge-user", "ana"])
    assert stopped.value.code == 2
    out = capsys.readouterr().out
    assert "Would delete user 'ana'" in out and "--yes" in out
    assert cli_hub.user("ana").id == ids["ana"]  # still there
    cli.main(["purge-user", "ana", "--yes"])
    assert "Purged user 'ana'" in capsys.readouterr().out
    with cli_hub.factory() as db:
        assert db.get(User, ids["ana"]) is None


def test_cli_purge_user_refusals(cli_hub: Hub, monkeypatch: pytest.MonkeyPatch) -> None:
    cli_hub.add_user("bo")
    with pytest.raises(SystemExit, match="active"):
        cli.main(["purge-user", "bo", "--yes"])
    with pytest.raises(SystemExit, match="active"):
        cli.main(["purge-user", "bo"])  # the dry run checks too
    monkeypatch.setattr(cli, "loaded_modules", lambda settings, engine: [NOTES, HOOKLESS])
    with pytest.raises(SystemExit, match="module famhookless cannot purge; nothing was deleted"):
        cli.main(["purge"])
    assert cli_hub.user("bo").is_active
