"""The spaces service (``homehub.core.spaces``): each function, each refusal, the audit lines."""

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub import migrate
from homehub.core import spaces
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import AuditEvent, Space, SpaceMember, User
from homehub.core.spaces import SpaceError
from tests.conftest import make_settings


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine)
    factory = make_session_factory(engine)
    with factory() as db:
        for name in ("ann", "ben", "cat", "dan"):
            db.add(User(username=name, password_hash="x"))
        db.add(User(username="gone", password_hash="x", is_active=False))
        db.commit()
    yield factory
    engine.dispose()


@pytest.fixture
def db(factory: sessionmaker[Session]) -> Iterator[Session]:
    with factory() as session:
        yield session


def user(db: Session, name: str) -> User:
    found = db.scalar(select(User).where(User.username == name))
    assert found is not None
    return found


def actions(db: Session) -> list[str]:
    return list(db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)))


def refused(code: str) -> pytest.RaisesExc[SpaceError]:
    """``pytest.raises`` for one refusal code (``check`` asserts the status)."""
    return pytest.raises(SpaceError, match=f"^{code}$")


def check(exc: pytest.ExceptionInfo[SpaceError], status: int) -> None:
    assert exc.value.status == status


def test_ensure_personal_space_once(db: Session) -> None:
    ann = user(db, "ann")
    first = spaces.ensure_personal_space(db, ann)
    again = spaces.ensure_personal_space(db, ann)
    assert first.id == again.id
    assert (first.kind, first.name, first.owner_user_id) == ("personal", "", ann.id)
    member = spaces.membership(db, first.id, ann.id)
    assert member is not None
    assert (member.role, member.status) == ("manager", "active")
    assert spaces.personal_space_id(db, ann.id) == first.id
    assert spaces.personal_space_id(db, 999) is None


def test_ensure_personal_space_race(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two sessions both see no space; one insert wins, the other reads the winner's row."""
    with factory() as one, factory() as two:
        ann_one, ann_two = user(one, "ann"), user(two, "ann")
        real_select = spaces._select_personal
        barrier = threading.Barrier(2)
        calls: dict[int, int] = {}

        def slow_select(db: Session, user_id: int) -> Space | None:
            calls[id(db)] = calls.get(id(db), 0) + 1
            result = real_select(db, user_id)
            if calls[id(db)] == 1:
                barrier.wait(timeout=10)  # both have looked before either inserts
            return result

        results: dict[str, int] = {}
        errors: list[BaseException] = []

        def run(label: str, db: Session, ann: User) -> None:
            try:
                results[label] = spaces.ensure_personal_space(db, ann).id
            except BaseException as exc:  # pragma: no cover - reported below
                errors.append(exc)

        monkeypatch.setattr(spaces, "_select_personal", slow_select)
        threads = [
            threading.Thread(target=run, args=("one", one, ann_one)),
            threading.Thread(target=run, args=("two", two, ann_two)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        monkeypatch.undo()
        assert not errors
        assert results["one"] == results["two"]
        assert sorted(calls.values()) == [1, 2]  # the loser rolled back and looked again
    with factory() as db:
        count = db.scalar(select(func.count()).select_from(Space).where(Space.kind == "personal"))
        assert count == 1


def test_create_shared(db: Session) -> None:
    ann, ben, cat = user(db, "ann"), user(db, "ben"), user(db, "cat")
    space = spaces.create_shared(db, ann, "  Home  ", [ben.id, cat.id, ben.id])
    assert (space.kind, space.name, space.owner_user_id) == ("shared", "Home", None)
    roles = {(m.user_id, m.role, m.status) for m, _ in spaces.members_of(db, space.id)}
    assert roles == {
        (ann.id, "manager", "active"),
        (ben.id, "editor", "invited"),
        (cat.id, "editor", "invited"),
    }
    assert actions(db) == ["space_created", "member_invited", "member_invited"]
    assert [s.id for s, _ in spaces.invitations_of(db, ben.id)] == [space.id]
    assert spaces.spaces_of(db, ben.id) == []


@pytest.mark.parametrize("name", ["", "   ", "x" * 65])
def test_create_shared_bad_name(db: Session, name: str) -> None:
    with refused("bad_name") as exc:
        spaces.create_shared(db, user(db, "ann"), name, [])
    check(exc, 422)


@pytest.mark.parametrize("who", ["self", "inactive", "missing"])
def test_create_shared_bad_member(db: Session, who: str) -> None:
    ann = user(db, "ann")
    member_id = {"self": ann.id, "inactive": user(db, "gone").id, "missing": 999}[who]
    with refused("bad_member") as exc:
        spaces.create_shared(db, ann, "Home", [member_id])
    check(exc, 422)
    assert db.scalar(select(func.count()).select_from(Space)) == 0


def test_spaces_of_lists_personal_first(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    shared = spaces.create_shared(db, ben, "Ben's", [ann.id])
    spaces.accept(db, shared.id, ann)
    personal = spaces.ensure_personal_space(db, ann)
    archived = spaces.create_shared(db, ann, "Old", [])
    spaces.archive(db, archived, ann)
    assert [s.id for s, _ in spaces.spaces_of(db, ann.id)] == [personal.id, shared.id]


def test_accept_and_decline(db: Session) -> None:
    ann, ben, cat = user(db, "ann"), user(db, "ben"), user(db, "cat")
    space = spaces.create_shared(db, ann, "Home", [ben.id, cat.id])
    member = spaces.accept(db, space.id, ben)
    assert member.status == "active"
    with refused("not_invited") as exc:
        spaces.accept(db, space.id, ben)
    check(exc, 409)
    spaces.decline(db, space.id, cat)
    assert spaces.membership(db, space.id, cat.id) is None
    with refused("space_not_found") as exc404:
        spaces.decline(db, space.id, cat)
    check(exc404, 404)
    with refused("space_not_found"):
        spaces.accept(db, 999, ben)
    assert actions(db)[-2:] == ["member_joined", "member_declined"]


def test_invitation_to_archived_space_is_gone(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    space = spaces.create_shared(db, ann, "Home", [ben.id])
    spaces.archive(db, space, ann)
    assert spaces.invitations_of(db, ben.id) == []
    with refused("space_not_found"):
        spaces.accept(db, space.id, ben)


def test_add_member(db: Session) -> None:
    ann, ben, cat = user(db, "ann"), user(db, "ben"), user(db, "cat")
    space = spaces.create_shared(db, ann, "Home", [ben.id])
    spaces.accept(db, space.id, ben)
    member = spaces.add_member(db, space, ann, cat.id, role="viewer")
    assert (member.role, member.status, member.invited_by) == ("viewer", "invited", ann.id)
    assert actions(db)[-1] == "member_invited"
    with refused("bad_member"):
        spaces.add_member(db, space, ann, cat.id)  # already in
    with refused("bad_member"):
        spaces.add_member(db, space, ann, user(db, "dan").id, role="owner")
    with refused("bad_member"):
        spaces.add_member(db, space, ann, user(db, "gone").id)
    with refused("not_manager") as exc:
        spaces.add_member(db, space, ben, user(db, "dan").id)
    check(exc, 403)
    with refused("space_not_found"):
        spaces.add_member(db, space, user(db, "dan"), cat.id)  # not a member at all


def test_personal_space_refuses_members_rename_archive(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    personal = spaces.ensure_personal_space(db, ann)
    for call in (
        lambda: spaces.add_member(db, personal, ann, ben.id),
        lambda: spaces.set_member_role(db, personal, ann, ann.id, "viewer"),
        lambda: spaces.remove_member(db, personal, ann, ann.id),
        lambda: spaces.rename(db, personal, ann, "Mine"),
        lambda: spaces.archive(db, personal, ann),
    ):
        with refused("personal_space") as exc:
            call()
        check(exc, 409)
    assert personal.archived_at is None


def test_set_member_role(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    space = spaces.create_shared(db, ann, "Home", [ben.id])
    spaces.accept(db, space.id, ben)
    assert spaces.set_member_role(db, space, ann, ben.id, "viewer").role == "viewer"
    assert actions(db)[-1] == "member_role"
    with refused("bad_member"):
        spaces.set_member_role(db, space, ann, ben.id, "boss")
    with refused("bad_member"):
        spaces.set_member_role(db, space, ann, 999, "editor")
    with refused("not_manager"):
        spaces.set_member_role(db, space, ben, ben.id, "manager")
    # The last manager cannot step down...
    with refused("bad_member"):
        spaces.set_member_role(db, space, ann, ann.id, "editor")
    # ...but can once there is another one.
    spaces.set_member_role(db, space, ann, ben.id, "manager")
    assert spaces.set_member_role(db, space, ann, ann.id, "editor").role == "editor"


def test_rename_and_archive(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    space = spaces.create_shared(db, ann, "Home", [ben.id])
    spaces.accept(db, space.id, ben)
    with refused("not_manager"):
        spaces.rename(db, space, ben, "Ours")
    with refused("bad_name"):
        spaces.rename(db, space, ann, " ")
    assert spaces.rename(db, space, ann, " Ours ").name == "Ours"
    with refused("not_manager"):
        spaces.archive(db, space, ben)
    spaces.archive(db, space, ann)
    assert space.archived_at is not None
    assert actions(db)[-2:] == ["space_renamed", "space_archived"]
    with refused("space_not_found"):
        spaces.rename(db, space, ann, "Again")
    assert spaces.spaces_of(db, ben.id) == []


def test_manager_removes_member(db: Session) -> None:
    ann, ben, cat = user(db, "ann"), user(db, "ben"), user(db, "cat")
    space = spaces.create_shared(db, ann, "Home", [ben.id, cat.id])
    spaces.accept(db, space.id, ben)
    with refused("not_manager"):
        spaces.remove_member(db, space, ben, cat.id)
    spaces.remove_member(db, space, ann, ben.id)
    spaces.remove_member(db, space, ann, cat.id)  # an invitation can be withdrawn
    assert spaces.membership(db, space.id, ben.id) is None
    assert actions(db)[-2:] == ["member_removed", "member_removed"]
    with refused("bad_member"):
        spaces.remove_member(db, space, ann, ben.id)
    with refused("space_not_found"):
        spaces.remove_member(db, space, ben, ben.id)
    assert space.archived_at is None


def test_member_leaves(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    space = spaces.create_shared(db, ann, "Home", [ben.id])
    spaces.accept(db, space.id, ben)
    spaces.remove_member(db, space, ben, ben.id)
    assert spaces.membership(db, space.id, ben.id) is None
    assert actions(db)[-1] == "member_left"


def test_last_manager_leaving_hands_over_to_the_oldest_member(db: Session) -> None:
    ann, ben, cat, dan = (user(db, n) for n in ("ann", "ben", "cat", "dan"))
    space = spaces.create_shared(db, ann, "Home", [])
    spaces.add_member(db, space, ann, cat.id)
    spaces.add_member(db, space, ann, ben.id)
    spaces.add_member(db, space, ann, dan.id)
    spaces.accept(db, space.id, ben)
    spaces.accept(db, space.id, cat)
    # cat was added before ben, so cat is the longest-standing active member; dan is invited.
    cat_member = spaces.membership(db, space.id, cat.id)
    ben_member = spaces.membership(db, space.id, ben.id)
    assert cat_member and ben_member
    assert cat_member.created_at <= ben_member.created_at
    spaces.remove_member(db, space, ann, ann.id)
    assert cat_member.role == "manager"
    assert ben_member.role == "editor"
    assert space.archived_at is None
    assert actions(db)[-2:] == ["member_left", "member_role"]


def test_space_is_archived_when_the_last_member_leaves(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    space = spaces.create_shared(db, ann, "Home", [ben.id])  # ben only invited
    spaces.remove_member(db, space, ann, ann.id)
    assert space.archived_at is not None
    assert actions(db)[-2:] == ["member_left", "space_archived"]
    assert spaces.invitations_of(db, ben.id) == []


def test_audit_detail_is_capped_and_never_required(db: Session) -> None:
    spaces.audit(db, "x", actor_id=None, detail="y" * 500)
    spaces.audit(db, "z", actor_id=1)
    db.commit()
    details = list(db.scalars(select(AuditEvent.detail).order_by(AuditEvent.id)))
    assert details == ["y" * 200, None]


def test_members_of_includes_users(db: Session) -> None:
    ann, ben = user(db, "ann"), user(db, "ben")
    space = spaces.create_shared(db, ann, "Home", [ben.id])
    rows = spaces.members_of(db, space.id)
    assert [(type(m), u.username) for m, u in rows] == [(SpaceMember, "ann"), (SpaceMember, "ben")]
