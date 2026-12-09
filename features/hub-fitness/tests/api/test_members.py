"""Members: Hub ids, Telegram ids, linking, the owner, tombstones."""

from datetime import datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub.core.models import User
from homehub.core.security import hash_password
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import TELEGRAM_ID_BASE, Audit, Member, Weight
from homehub_fitness.runtime import Runtime
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import members
from homehub_fitness.services import profile as profile_svc
from homehub_fitness.services.common import FitnessError
from tests.conftest import EXAMPLE, OTHER, PASSWORD, TODAY, USERNAME, login

API = "/api/fitness"
NOW = datetime(2026, 11, 30, 9)


def _core_user(db: Session, username: str, user_id: int | None = None) -> int:
    user = User(id=user_id, username=username, password_hash=hash_password(PASSWORD))
    db.add(user)
    db.commit()
    return user.id


def _core_id(db: Session, username: str) -> int:
    uid = db.scalar(select(User.id).where(User.username == username))
    assert uid is not None
    return uid


def _weigh_in(db: Session, member_id: int, kg: float) -> None:
    db.add(Weight(user_id=member_id, date=TODAY, kg=Decimal(str(kg))))
    db.commit()


def test_core_user_maps_to_member_with_same_id(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    assert client.get(f"{API}/profile").json() == {"profile": None}
    client.get(f"{API}/today")
    login(client, OTHER)
    client.get(f"{API}/today")
    with factory() as db:
        for name in (USERNAME, OTHER):
            uid = _core_id(db, name)
            m = db.get(Member, uid)
            assert m is not None and m.core_user_id == uid
            assert (m.role, m.status, m.tg_user_id) == ("member", "active", None)
        assert db.scalar(select(func.count()).select_from(Member)) == 2  # one row each


def test_two_first_requests_at_once_share_one_row(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second request read "no member" before the first one committed its row."""
    real = members.by_core_user
    raced: list[int] = []

    def late_read(db: Session, core_user_id: int) -> Member | None:
        if not raced:
            raced.append(core_user_id)
            with factory() as other:  # the other request wins in between
                members.for_core_user(other, core_user_id, NOW)
            return None
        return real(db, core_user_id)

    monkeypatch.setattr(members, "by_core_user", late_read)
    with factory() as db:
        assert members.for_core_user(db, 1, NOW).id == 1
        assert db.scalar(select(func.count()).select_from(Member)) == 1


def test_telegram_members_start_above_one_million(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        assert members.for_core_user(db, 1, NOW).id == 1
        a = members.create_telegram(db, tg_user_id=111, display_name="Ann", now=NOW)
        b = members.create_telegram(db, tg_user_id=222, display_name="Ben", now=NOW)
        db.commit()
        assert (a.id, b.id) == (TELEGRAM_ID_BASE + 1, TELEGRAM_ID_BASE + 2)
        assert (a.status, a.role, a.core_user_id) == ("pending", "member", None)
        assert not any(a.settings.values())
        with pytest.raises(FitnessError) as e:
            members.create_telegram(db, tg_user_id=111, display_name="Ann again", now=NOW)
        assert (e.value.status, e.value.code) == (409, "conflict")
        c = members.create_telegram(
            db, tg_user_id=333, display_name="Cy", now=NOW, status="active",
            consent_version="2026-12", settings={"announce_prs": True},
        )  # fmt: skip
        assert c.consent_at == NOW and c.settings["announce_prs"] is True
        with pytest.raises(ValueError, match="unknown settings"):
            members.create_telegram(
                db, tg_user_id=4, display_name="D", now=NOW, settings={"x": True}
            )


def test_ids_are_never_reused_after_a_tombstone(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        members.create_telegram(db, tg_user_id=111, display_name="Ann", now=NOW)
        top = members.create_telegram(
            db, tg_user_id=222, display_name="Ben", tg_username="ben", now=NOW, status="active",
            consent_version="2026-12", settings={"weekly_summary": True},
        )  # fmt: skip
        members.tombstone(db, top, NOW)
        db.commit()
        gone = db.get(Member, TELEGRAM_ID_BASE + 2)
        assert gone is not None and gone.status == "forgotten"
        personal = ("core_user_id", "tg_user_id", "tg_username", "display_name", "consent_at",
                    "consent_version", "approved_at", "approved_by", "left_at", "delete_after",
                    "last_seen_at")  # fmt: skip
        assert all(getattr(gone, c) is None for c in personal)
        assert not any(gone.settings.values()) and gone.can_dm is False
        again = members.create_telegram(db, tg_user_id=222, display_name="Ben", now=NOW)
        assert again.id == TELEGRAM_ID_BASE + 3  # Ben rejoining is a new member, not the old id


def test_a_forgotten_hub_row_is_deleted_and_comes_back_fresh(
    factory: sessionmaker[Session],
) -> None:
    """A Hub id is the core's: forgetting it deletes the row; the next Hub request remakes it."""
    with factory() as db:
        hub = members.for_core_user(db, 1, NOW)
        members.tombstone(db, hub, NOW)
        db.commit()
        assert db.get(Member, 1) is None
        assert members.for_core_user(db, 1, NOW).id == 1


def test_a_hub_user_never_reads_a_telegram_members_rows(
    app: FastAPI, client: TestClient, factory: sessionmaker[Session]
) -> None:
    runtime: Runtime = app.state.fitness_runtime
    with factory() as db:
        tg = members.create_telegram(db, tg_user_id=111, display_name="Ann", now=NOW)
        db.commit()
        tg_id = tg.id
        profile_svc.setup(runtime.ctx_for(db, tg_id, today=TODAY), ProfileIn(**EXAMPLE))
        _weigh_in(db, tg_id, 80.5)
    assert client.get(f"{API}/profile").json() == {"profile": None}  # alice: a fresh Hub user
    assert client.get(f"{API}/today").json()["profile"] is None
    assert client.get(f"{API}/weights").json()["detail"]["code"] == "no_profile"
    assert client.get(f"{API}/export").json()["tables"]["fitness_weights"] == []

    # Even a core user whose id equals the Telegram member's id never gets that member.
    with factory() as db:
        _core_user(db, "carol", user_id=tg_id)
        with pytest.raises(members.MemberClash):
            members.for_core_user(db, tg_id, NOW)
    login(client, "carol")
    with pytest.raises(members.MemberClash):
        client.get(f"{API}/profile")


def test_linked_member_keeps_its_id(
    app: FastAPI, client: TestClient, factory: sessionmaker[Session]
) -> None:
    runtime: Runtime = app.state.fitness_runtime
    with factory() as db:
        tg = members.create_telegram(db, tg_user_id=111, display_name="Ann", now=NOW)
        db.commit()
        tg_id = tg.id
        profile_svc.setup(runtime.ctx_for(db, tg_id, today=TODAY), ProfileIn(**EXAMPLE))
        _weigh_in(db, tg_id, 80.5)
        dave = _core_user(db, "dave")
    login(client, "dave")
    assert client.get(f"{API}/profile").json() == {"profile": None}  # dave's own empty Hub row
    with factory() as db:
        hub_row = db.get(Member, dave)
        assert hub_row is not None
        members.set_owner(db, hub_row, NOW)  # the owner's role moves with the data
        linked = members.link(db, core_user_id=dave, tg_user_id=111, now=NOW)
        db.commit()
        assert linked.id == tg_id == TELEGRAM_ID_BASE + 1 and linked.role == "owner"
        assert db.get(Member, dave) is None  # the empty Hub row is gone
        found = members.by_core_user(db, dave)
        assert found is not None and found.id == tg_id
    weights = client.get(f"{API}/weights").json()["items"]
    assert [w["kg"] for w in weights] == [80.5]  # dave is served as member 1,000,001


def test_link_rules(client: TestClient, factory: sessionmaker[Session]) -> None:
    client.get(f"{API}/today")  # alice's Hub row
    with factory() as db:
        alice = _core_id(db, USERNAME)
        _weigh_in(db, alice, 82.0)
        # Only the Hub row has data; an empty Telegram row is folded in.
        empty = members.create_telegram(
            db, tg_user_id=111, display_name="Al", now=NOW, consent_version="2026-12",
            settings={"announce_prs": True},
        )  # fmt: skip
        db.commit()
        empty_id = empty.id
        row = members.link(db, core_user_id=alice, tg_user_id=111, now=NOW)
        db.commit()
        assert (row.id, row.tg_user_id, row.display_name) == (alice, 111, "Al")
        assert row.consent_version == "2026-12" and row.settings["announce_prs"] is True
        tomb = db.get(Member, empty_id)
        assert tomb is not None and (tomb.status, tomb.tg_user_id) == ("forgotten", None)
        assert members.link(db, core_user_id=alice, tg_user_id=111, now=NOW).id == alice  # again

        # Linked already, either side: refused.
        bob = _core_id(db, OTHER)
        for core_id, tg_id in ((bob, 111), (alice, 222)):
            with pytest.raises(FitnessError) as e:
                members.link(db, core_user_id=core_id, tg_user_id=tg_id, now=NOW)
            assert (e.value.status, e.value.code) == (409, "link_refused")

        # Both have data: refused, nothing merged, nothing changed.
        members.for_core_user(db, bob, NOW)
        _weigh_in(db, bob, 90.0)
        ben = members.create_telegram(db, tg_user_id=333, display_name="Ben", now=NOW)
        db.commit()
        ben_id = ben.id
        _weigh_in(db, ben_id, 70.0)
        with pytest.raises(FitnessError) as e:
            members.link(db, core_user_id=bob, tg_user_id=333, now=NOW)
        assert e.value.code == "link_refused" and "nothing is merged" in e.value.message
        db.rollback()
        bob_row, ben_row = db.get(Member, bob), db.get(Member, ben_id)
        assert bob_row is not None and bob_row.tg_user_id is None
        assert ben_row is not None and ben_row.core_user_id is None

        # No Telegram row yet: the Hub row just gets the id.
        carol = _core_user(db, "carol")
        row = members.link(db, core_user_id=carol, tg_user_id=444, now=NOW, display_name="C")
        db.commit()
        assert (row.id, row.tg_user_id, row.display_name) == (carol, 444, "C")
        links = db.scalars(select(Audit).where(Audit.action == "link")).all()
        assert len(links) == 2 and links[0].detail == f"tombstone:{empty_id}"


def test_one_owner(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        a = members.for_core_user(db, 1, NOW)
        b = members.create_telegram(db, tg_user_id=111, display_name="Ann", now=NOW)
        assert members.owner(db) is None
        members.set_owner(db, a, NOW)
        members.set_owner(db, a, NOW)  # no change, no second audit row
        members.set_owner(db, b, NOW)
        db.commit()
        owner = members.owner(db)
        assert owner is not None and owner.id == b.id and a.role == "member"
        rows = db.scalars(select(Audit).where(Audit.action == "owner_set")).all()
        assert [(r.subject_id, r.detail) for r in rows] == [(1, None), (b.id, "was:1")]
        a.role = "owner"
        with pytest.raises(IntegrityError):  # the database allows one owner only
            db.flush()


def test_names_are_cleaned() -> None:
    assert members.clean_name("  Ann\n\tMarie\x00 ") == "Ann Marie"
    assert members.clean_name("‮evil‬") == "evil"  # no direction tricks
    assert members.clean_name("👩‍💻 Ana") == "👩‍💻 Ana"  # emoji joiners stay
    assert members.clean_name("x" * 80) == "x" * 64
    assert members.clean_name(" \x07 ") is None and members.clean_name(None) is None


def test_audit_takes_codes_only(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        with pytest.raises(ValueError, match="unknown audit action"):
            members.audit(db, "said hello", NOW)
        with pytest.raises(ValueError, match="120"):
            members.audit(db, "consent", NOW, detail="x" * 121)
        row = members.audit(db, "consent", NOW, actor_id=5, subject_id=5, chat_id=-100123)
        assert row.id is not None and row.chat_id == -100123
