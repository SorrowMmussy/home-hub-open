"""The core's ``homehub purge-user`` with fitness loaded.

The core runs every module's ``purge_user`` hook inside one transaction. Fitness deletes the
member of that Hub login: every row, the photo files, their outbox and "announced" keys, their
link codes, and the member row (a Hub id is the core's: deleted; a Telegram-born id stays a
tombstone). The other person is compared byte for byte, files included.
"""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import FastAPI
from homehub.core import purge
from homehub.core.models import User
from homehub.testing import add_user, client_for
from sqlalchemy import func, select

from homehub_fitness.models import TELEGRAM_ID_BASE, BotLinkCode, BotOutbox, BotPost, Member, Weight
from homehub_fitness.services import group, journal, members, photos
from tests.api.test_family_isolation import API, family_app, seed
from tests.family import NOW, core_user_id, filled, member_id_of, snapshot

JPEG = b"\xff\xd8\xff\xe0" + b"synthetic-photo" * 40


def _extras(app: FastAPI, username: str, tag: str) -> None:
    """What only the bot writes: a journal note, a photo, an outbox row, an announced PR key,
    and a link code from the Hub."""
    with client_for(app, username) as c:  # before the Telegram id: a linked login gets none
        assert c.post(f"{API}/group/link-code").status_code == 201
    runtime = app.state.fitness_runtime
    member_id = member_id_of(app, username)
    assert member_id is not None
    with app.state.session_factory() as db:
        member = members.get(db, member_id)
        assert member is not None
        member.tg_user_id = 6000 + member_id
        ctx = runtime.ctx_for(db, member_id, now=lambda: NOW)
        journal.add(ctx, NOW.date(), f"{tag} felt fine")
        photos.store(ctx, NOW.date(), JPEG, f"u-{tag}", caption=tag)
        group.enqueue(db, member.tg_user_id, "text", {"text": tag}, NOW)
        db.add(BotPost(key=f"pr:{member_id}:bench:2026-11-30", at=NOW))
        db.commit()


def _deactivate(app: FastAPI, username: str) -> None:
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.username == username))
        assert user is not None
        user.is_active = False
        db.commit()


def _codes(app: FastAPI, username: str) -> int:
    uid = core_user_id(app, username)
    with app.state.session_factory() as db:
        q = select(func.count()).select_from(BotLinkCode).where(BotLinkCode.core_user_id == uid)
        return int(db.scalar(q) or 0)


@pytest.fixture
def world(tmp_path: Path) -> FastAPI:
    app = family_app(tmp_path)
    add_user(app, "zoe", role="owner")
    for name, tag in (("ann", "ANN-91c4"), ("bob", "BOB-7f3a")):
        add_user(app, name)
        with client_for(app, name) as c:
            seed(c, tag)
        _extras(app, name, tag)
    return app


def test_purge_deletes_one_person_and_leaves_the_other_byte_for_byte(world: FastAPI) -> None:
    app = world
    ann_before, bob_before = snapshot(app, "ann"), snapshot(app, "bob")
    # Every part the snapshot covers that the API and the bot's services can fill is filled.
    assert {"fitness_journal", "fitness_photos", "photo files", "fitness_device_activities",
            "fitness_workout_sets", "fitness_suggestions", "fitness_bot_outbox (theirs)",
            "fitness_bot_posts (theirs)"} <= filled(bob_before)  # fmt: skip
    bob_id = member_id_of(app, "bob")
    assert bob_id is not None
    folder = photos.folder(app.state.fitness_config.data_dir, bob_id)
    assert folder.is_dir()
    _deactivate(app, "bob")

    purge.purge_user(app.state.session_factory, app.state.modules, "bob")

    assert snapshot(app, "ann") == ann_before  # rows, sealed bytes and photo files
    with app.state.session_factory() as db:
        assert db.get(Member, bob_id) is None  # deleted: the id is the core's
        assert db.scalar(select(User).where(User.username == "bob")) is None
        for model, column in ((BotOutbox, BotOutbox.chat_id), (BotPost, BotPost.key)):
            q = select(func.count()).select_from(model)
            n = db.scalar(q.where(column == 6000 + bob_id) if model is BotOutbox else q)
            assert n == (0 if model is BotOutbox else 1)  # ann's PR key stays, bob's is gone
    assert not folder.exists()
    assert (_codes(app, "ann"), member_id_of(app, "ann") is not None) == (1, True)
    from tests.family import member_snapshot

    assert filled(member_snapshot(app, bob_id)) == set()


def test_the_fitness_owner_is_refused_and_nothing_moves(world: FastAPI) -> None:
    app = world
    bob_id = member_id_of(app, "bob")
    with app.state.session_factory() as db:
        bob = members.get(db, bob_id or 0)
        assert bob is not None
        members.set_owner(db, bob, NOW)
        db.commit()
    before = snapshot(app, "ann"), snapshot(app, "bob"), _codes(app, "bob")
    _deactivate(app, "bob")
    with pytest.raises(purge.PurgeError, match="fitness owner"):
        purge.purge_user(app.state.session_factory, app.state.modules, "bob")
    assert (snapshot(app, "ann"), snapshot(app, "bob"), _codes(app, "bob")) == before
    with app.state.session_factory() as db:
        assert db.scalar(select(User).where(User.username == "bob")) is not None


def test_a_telegram_born_member_stays_a_tombstone(tmp_path: Path) -> None:
    """Linked from Telegram (an id above the base): data gone, the row kept with nothing
    personal, so the id is never handed out again."""
    app = family_app(tmp_path)
    add_user(app, "zoe", role="owner")
    uid = add_user(app, "bob")
    with app.state.session_factory() as db:
        row = members.create_telegram(
            db, tg_user_id=6100, display_name="BOB-7f3a", now=NOW, status="active",
            consent_version="2026-12",
        )  # fmt: skip
        row.core_user_id = uid
        member_id = row.id
        db.add(Weight(user_id=member_id, date=NOW.date(), kg=Decimal("80.5")))
        db.commit()
    assert member_id > TELEGRAM_ID_BASE and member_id_of(app, "bob") == member_id
    _deactivate(app, "bob")
    purge.purge_user(app.state.session_factory, app.state.modules, "bob")
    with app.state.session_factory() as db:
        row = db.get(Member, member_id)
        assert row is not None and row.status == "forgotten"
        assert (row.core_user_id, row.tg_user_id, row.display_name) == (None, None, None)
    from tests.family import member_snapshot

    assert filled(member_snapshot(app, member_id)) == {"fitness_members", "fitness_audit"}


def test_a_person_without_fitness_data_is_purged(tmp_path: Path) -> None:
    app = family_app(tmp_path)
    add_user(app, "zoe", role="owner")
    add_user(app, "bob")
    _deactivate(app, "bob")
    purge.purge_user(app.state.session_factory, app.state.modules, "bob")
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Member)) == 0


def test_an_archived_space_purge_is_not_blocked(tmp_path: Path) -> None:
    """``spaces="personal"`` makes the core ask for a ``purge_space`` hook; fitness has no rows
    per space, so the hook is a no-op and the core's timer purge runs."""
    app = family_app(tmp_path)
    assert purge.purge_due(app.state.session_factory, app.state.modules, timedelta(0)) == 0
