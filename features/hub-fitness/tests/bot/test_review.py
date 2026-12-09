"""Attacks on the bot.

One test per finding (``F1`` … ``F11``; F12,
the Hub's Decline, is in ``tests/api/test_group.py``) and one per attack that found nothing, so
the defence stays proven. Synthetic people, numbers and
texts only; Telegram is the fake one and the socket guard stays on.
"""

import json
import logging
import re
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import handlers, texts
from homehub_fitness.bot import runner as runner_mod
from homehub_fitness.bot.context import Turn
from homehub_fitness.bot.runner import Runner
from homehub_fitness.bot.telegram import parse_update
from homehub_fitness.models import (
    ACTION_PHOTO_OFFER,
    TELEGRAM_ID_BASE,
    Audit,
    BotAction,
    BotChat,
    BotLinkCode,
    BotOutbox,
    BotPost,
    MealPlan,
    Member,
    MemberAlias,
    Photo,
    Weight,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import group, members, profile, workouts
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    EVE_TG,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    TOKEN,
    Harness,
    add_member,
    make_runtime,
    private,
    setup_owner,
    statements,
    user,
)
from tests.conftest import EXAMPLE, OTHER, login

OWNER = user(OWNER_TG, "Alice", "alice")
ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
CAT_TG = 5004
CAT = user(CAT_TG, "Cat")
OTHER_ID = -1009999999999
OTHER_GROUP = {"id": OTHER_ID, "type": "supergroup", "title": "Somewhere else"}
BENCH = "bench-press"
NOTE = "synthetic: the left knee felt odd on the last set"
CAPTION = "synthetic caption week three"
JPEG = b"\xff\xd8\xff\xe0 synthetic progress photo bytes \xff\xd9"


# --- helpers -----------------------------------------------------------------------------------


def _setup(h: Harness, member_id: int) -> None:
    """A profile through the service, as /setup makes it."""
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        profile.setup(ctx, ProfileIn(**EXAMPLE))


def _member(h: Harness, tg: int, name: str, **settings: bool) -> int:
    member_id = add_member(h, tg, name, "active", **settings)
    _setup(h, member_id)
    return member_id


def _sets(h: Harness, member_id: int) -> list[tuple[str, float | None, int | None]]:
    with h.factory() as db:
        rows = db.execute(
            select(WorkoutExercise.exercise_id, WorkoutSet.weight_kg, WorkoutSet.reps)
            .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
            .join(Workout, Workout.id == WorkoutExercise.workout_id)
            .where(Workout.user_id == member_id, WorkoutSet.done.is_(True))
            .order_by(WorkoutSet.id)
        ).all()
    return [(x, None if w is None else float(w), r) for x, w, r in rows]


def _db_path(h: Harness) -> Path:
    return Path(str(h.factory.kw["bind"].url.database))


def _raw_database(h: Harness) -> bytes:
    """Every byte SQLite keeps on disk for the test database (the file and its WAL)."""
    path = _db_path(h)
    wal = path.with_name(path.name + "-wal")
    return path.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def _write_lock_free(path: Path) -> bool:
    """Could another process (the Hub) start writing right now, without waiting?"""
    con = sqlite3.connect(path, timeout=0, isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        con.close()


def _count(h: Harness, model: Any, *where: Any) -> int:
    with h.factory() as db:
        return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def _plan_versions(h: Harness, member_id: int) -> list[tuple[str, int]]:
    with h.factory() as db:
        rows = db.execute(
            select(MealPlan.week, MealPlan.version)
            .where(MealPlan.user_id == member_id, MealPlan.is_current.is_(True))
            .order_by(MealPlan.week)
        ).all()
    return [(w, v) for w, v in rows]


class Crash(BaseException):
    """The process is killed here (SIGKILL, a power cut): nothing after this line runs."""


# --- F1: the edit path honours gate step 8 ----------------------------------------------------


def test_an_edit_of_a_message_sent_via_a_bot_is_never_a_log(h: Harness) -> None:
    """F1. An inline bot can edit what it sent "via" itself, so its edits are not the member's."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    via: dict[str, Any] = {"via_bot": {"id": 4242, "is_bot": True, "first_name": "Inline"}}
    in_group = h.tg.text(ANN, "nice weather", GROUP, **via)
    in_private = h.tg.text(ANN, "hello", **via)
    h.step()
    h.tg.clear()
    h.tg.edit(in_group, "bench 100x5")
    h.tg.edit(in_private, "82.4 kg")
    h.step()
    assert _sets(h, ann) == [] and _count(h, Weight, Weight.user_id == ann) == 0
    assert _count(h, BotAction) == 0
    assert {c.method for c in h.tg.calls} <= {"getUpdates"}


# --- F2: sealed words never wait in a plain table -------------------------------------------------


def test_journal_text_never_waits_in_the_outbox(h: Harness) -> None:
    """F2. A /journal reply lost to the network is not written to the outbox (a plain table);
    other replies still wait there."""
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "journal: " + NOTE)
    h.step()
    h.tg.fail("sendMessage", 0)  # the connection drops while the notes go out
    h.tg.text(ANN, "/journal")
    h.step()
    with h.session() as db:
        assert db.scalars(select(BotOutbox)).all() == []
    assert NOTE.encode() not in _raw_database(h)
    h.tg.fail("sendMessage", 0)
    h.tg.text(ANN, "/help")
    h.step()  # a reply with nothing sealed in it waits and goes in the same cycle's drain
    with h.session() as db:
        kept = db.scalars(select(BotOutbox)).all()
    assert [(r.chat_id, r.sent_at is not None) for r in kept] == [(ANN_TG, True)]


# --- F3: the 30-day deletion job ---------------------------------------------------------------


def test_the_30_day_deletion_goes_on_when_one_member_fails(
    h: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """F3. Each expired member is deleted in their own transaction: one that fails is logged
    (id and exception type), keeps their rows for tomorrow, and stops nobody else."""
    caplog.set_level(logging.INFO)
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Zebulonia", status="left")
    ben = add_member(h, BEN_TG, "Ben", status="left")
    today = h.runner.bot.today()
    with h.session() as db:
        for member_id in (ann, ben):
            row = db.get(Member, member_id)
            assert row is not None
            row.delete_after = today - timedelta(days=1)
            db.add(MemberAlias(user_id=member_id, alias="flat", exercise_id=BENCH))
        members.audit(db, "export", h.clock.now() - timedelta(days=800), subject_id=ben)
        db.commit()
    real = group.forget
    broken = {"on": True}

    def forget(ctx: Any, member: Member, actor_id: int | None, detail: str | None = None) -> int:
        if broken["on"] and member.id == ann:
            raise RuntimeError("disk said no for Zebulonia")
        return real(ctx, member, actor_id, detail)

    monkeypatch.setattr(group, "forget", forget)
    h.step()
    with h.session() as db:
        gone, kept = db.get(Member, ben), db.get(Member, ann)
        assert gone is not None and gone.status == "forgotten"
        assert kept is not None and kept.status == "left"
        assert db.scalars(select(MemberAlias.user_id)).all() == [ann]
        assert db.scalars(select(Audit).where(Audit.action == "export")).all() == []  # purged
        assert group.get_state(db, "daily") is not None
    assert f"deleting member {ann} failed: RuntimeError at test_review.py:" in caplog.text
    assert "Zebulonia" not in caplog.text and "disk said no" not in caplog.text
    assert "members deleted 1" in caplog.text and "members failed 1" in caplog.text
    caplog.clear()
    h.step()  # the same day: not tried again every cycle
    assert "deleting member" not in caplog.text
    broken["on"] = False
    h.clock.advance(24 * 3600)
    h.step()  # tomorrow it goes
    with h.session() as db:
        row = db.get(Member, ann)
        assert row is not None and row.status == "forgotten"
        assert db.scalars(select(MemberAlias)).all() == []


# --- F4: one bad step never starves the next ones -------------------------------------------


def test_a_broken_outbox_row_or_step_does_not_stop_the_loop(
    h: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """F4. A row the bot cannot render, a failing clean-up or a failing drain is logged; the
    other rows, the daily job and the weekly job still run, and the loop goes on."""
    setup_owner(h)
    now = h.clock.now()
    with h.session() as db:
        bad = BotOutbox(chat_id=OWNER_TG, method="notice", payload=["not", "a", "dict"],
                        created_at=now)  # fmt: skip
        db.add(bad)
        db.flush()
        bad_id = bad.id
        group.enqueue(db, OWNER_TG, "sendMessage", {"text": "still goes"}, now)
        db.commit()
    ran: list[str] = []
    monkeypatch.setattr(runner_mod, "CYCLE_JOBS", [lambda runner: ran.append("weekly")])

    def purge(db: Session, at: datetime) -> dict[str, int]:
        raise RuntimeError("purge broke")

    monkeypatch.setattr(group, "purge", purge)
    h.step()
    assert "still goes" in h.tg.texts(OWNER_TG)
    with h.session() as db:
        row = db.get(BotOutbox, bad_id)
        assert row is not None and row.sent_at is None and row.error == "bug AttributeError"
        assert row.attempts >= group.OUTBOX_MAX_ATTEMPTS  # never tried again
        state = group.get_state(db, "daily")
        assert state is not None and state.value == h.runner.bot.today().isoformat()
    assert ran == ["weekly"]
    assert f"outbox row {bad_id}: AttributeError at" in caplog.text
    assert "daily clean-up failed: RuntimeError at" in caplog.text
    # A drain that fails as a whole: the weekly job still runs, the cycle still counts.

    def drain() -> int:
        raise RuntimeError("drain broke")

    monkeypatch.setattr(h.runner, "drain_outbox", drain)
    h.step()
    assert ran == ["weekly", "weekly"] and "drain broke" not in caplog.text


# --- F5: a setup's taps are not a flood ---------------------------------------------------------


def test_button_presses_have_their_own_minute(h: Harness) -> None:
    """F5. 30 quick toggles all work; presses have a cap of their own (60 a
    minute, one "slow down" toast); messages keep their 20 a minute untouched."""
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    for _ in range(30):
        h.tg.press(ANN, "priv:announce_prs")
    h.step()
    assert h.tg.answers() == [texts.DONE] * 30
    h.tg.text(ANN, "/help")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.help_text("active", False)
    h.clock.advance(61)
    h.tg.clear()
    for _ in range(62):  # answered without an edit, so no send waits: all in one second
        h.tg.press(ANN, "priv:nothing")
    h.step()
    assert h.tg.answers() == [texts.EXPIRED_BUTTON] * 60 + [texts.SLOW_DOWN, None]
    with h.session() as db:
        blocks = db.scalars(select(Audit).where(Audit.action == "flood_block")).all()
    assert len(blocks) == 1
    h.tg.text(ANN, "/help")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.help_text("active", False)


# --- F6: an unanswered photo offer ----------------------------------------------------------------


def test_an_unanswered_photo_offer_forgets_the_file_id(h: Harness) -> None:
    """F6. The offer's Telegram file id could fetch the photo again: it goes with the button."""
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, JPEG)
    h.step()
    save, _ = h.tg.buttons(ANN_TG)
    with h.session() as db:
        (offer,) = db.scalars(select(BotAction).where(BotAction.kind == ACTION_PHOTO_OFFER))
        assert offer.payload["file_id"]
    h.clock.advance(25 * 3600)
    h.step()  # the next day's clean-up
    assert _count(h, BotAction, BotAction.kind == ACTION_PHOTO_OFFER) == 0
    h.tg.clear()
    h.tg.press(ANN, save)
    h.step()
    assert h.tg.answers() == [texts.EXPIRED_BUTTON]
    assert [c for c in h.tg.calls if c.method in ("getFile", "download")] == []


# --- F7: export completeness ------------------------------------------------------------------


def test_export_holds_the_rows_about_me_in_shared_tables(h: Harness) -> None:
    """F7. The PR keys and the waiting messages of a member are theirs too: exported, and
    deleted by /forget; another member's (even one whose id starts the same) are not."""
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    ben = add_member(h, BEN_TG, "Ben")
    now = h.clock.now()
    mine = f"pr:{ann}:{BENCH}:e1rm:2026-11-30"
    with h.session() as db:
        for key in (mine, f"pr:{ben}:{BENCH}:e1rm:2026-11-30", f"pr:{ann}1:{BENCH}:e1rm:x"):
            db.add(BotPost(key=key, at=now))
        group.enqueue(db, ANN_TG, "sendMessage", {"text": "for Ann"}, now)
        group.enqueue(db, BEN_TG, "sendMessage", {"text": "for Ben"}, now)
        db.commit()
    h.tg.text(ANN, "/export")
    h.step()
    (call,) = [c for c in h.tg.calls if c.method == "sendDocument"]
    shared = json.loads(call.files["document"])["shared_tables"]
    assert [p["key"] for p in shared["fitness_bot_posts"]] == [mine]
    assert [(r["chat_id"], r["payload"]["text"]) for r in shared["fitness_bot_outbox"]] == [
        (ANN_TG, "for Ann")
    ]
    h.tg.text(ANN, "/forget")
    h.tg.press(ANN, "forget:1")
    h.tg.press(ANN, "forget:2")
    h.step()
    with h.session() as db:
        keys = sorted(db.scalars(select(BotPost.key)))
        chats = sorted(db.scalars(select(BotOutbox.chat_id)))
    assert mine not in keys and f"pr:{ben}:{BENCH}:e1rm:2026-11-30" in keys
    assert ANN_TG not in chats and BEN_TG in chats


# --- F8: ids near 1,000,000 ---------------------------------------------------------------------


@pytest.mark.filterwarnings("ignore:New instance:sqlalchemy.exc.SAWarning")  # the clash
def test_ids_near_one_million(factory: sessionmaker[Session]) -> None:
    """F8. Hub ids and Telegram ids never meet; a forgotten Hub id comes back empty, even one
    past the base; a forgotten Telegram id stays taken; a clash is refused, never served."""
    now = datetime(2026, 11, 30, 9)
    with factory() as db:
        low = members.for_core_user(db, 999_999, now)
        base = members.for_core_user(db, 1_000_000, now)
        first = members.create_telegram(db, tg_user_id=11, display_name="T1", now=now)
        db.commit()
        assert (low.id, base.id, first.id) == (999_999, TELEGRAM_ID_BASE, TELEGRAM_ID_BASE + 1)
        late = members.for_core_user(db, TELEGRAM_ID_BASE + 2, now)  # a core user made later
        second = members.create_telegram(db, tg_user_id=12, display_name="T2", now=now)
        db.commit()
        assert (late.id, second.id) == (TELEGRAM_ID_BASE + 2, TELEGRAM_ID_BASE + 3)
        with pytest.raises(members.MemberClash):  # that id is a Telegram member's: no Ctx
            members.for_core_user(db, TELEGRAM_ID_BASE + 3, now)
        for row in (base, late, first):
            members.tombstone(db, row, now)
        db.commit()
        assert db.get(Member, TELEGRAM_ID_BASE) is None
        assert db.get(Member, TELEGRAM_ID_BASE + 2) is None  # a Hub id: deleted, not held
        tomb = db.get(Member, TELEGRAM_ID_BASE + 1)
        assert tomb is not None and tomb.status == "forgotten" and tomb.tg_user_id is None
        assert members.for_core_user(db, TELEGRAM_ID_BASE + 2, now).id == TELEGRAM_ID_BASE + 2
        third = members.create_telegram(db, tg_user_id=11, display_name="T1 again", now=now)
        db.commit()
        assert third.id == TELEGRAM_ID_BASE + 4  # the forgotten one's id is never handed out


# --- F9, F10 and the consent text against what is stored -----------------------------------------


def test_consent_text_matches_what_is_stored(h: Harness) -> None:
    """Each line of the consent text against the code: weight, journal and photos never
    in the group; journal and photos sealed on disk; no AI; what a Hub login keeps; the
    owner's /forget says what is true."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann", announce_prs=True, weekly_summary=True)
    h.tg.text(ANN, "82.4 kg", GROUP)
    h.tg.text(ANN, "journal: " + NOTE, GROUP)
    h.tg.photo(ANN, JPEG, GROUP, caption="progress: " + CAPTION)
    h.step()
    to_group = [c for c in h.tg.calls if int(c.body.get("chat_id", 0) or 0) == GROUP_ID]
    assert {c.method for c in to_group} == {"setMessageReaction"}
    bodies = " ".join(json.dumps(c.body) for c in to_group)
    assert "82.4" not in bodies and "knee" not in bodies and "week three" not in bodies
    raw = _raw_database(h)
    assert NOTE.encode() not in raw and CAPTION.encode() not in raw
    with h.session() as db:
        (photo,) = db.scalars(select(Photo).where(Photo.user_id == ann))
    folder = h.runner.runtime.config.data_dir / "photos" / str(ann)
    assert JPEG not in (folder / photo.file).read_bytes()
    assert "anthropic" not in sys.modules  # "Nothing goes to an AI service"
    with h.session() as db:  # the row names the text Ann read: the Telegram-only one
        stored = db.get(Member, ann)
        assert stored is not None and texts.CONSENTS[str(stored.consent_version)] == texts.CONSENT
    assert "deleted after 30 days" in texts.CONSENT  # Telegram-only: _delete_after's 30 days
    for owner in (False, True):  # a Hub login's data stays in the Hub, and only that
        shown = texts.linked(owner)
        assert "stays in the Hub" in shown and "30 days" not in shown
        version = texts.consent_version(hub=True, owner=owner)
        assert texts.CONSENTS[version] in shown and len(version) <= 12  # String(12)
    h.tg.text(OWNER, "/forget")
    h.step()
    told = h.tg.texts(OWNER_TG)[-1]
    assert "/export" in told and "delete your data in the Hub" not in told  # (F9)


# --- F11: crafted button data ----------------------------------------------------------------


def test_crafted_button_data_reads_as_an_old_button(
    h: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    """F11. Numbers too big for SQLite or non-ASCII digits in button data and owner commands
    are an old button or a usage line, not a failed update."""
    setup_owner(h)
    _member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "press 50x5")  # unclear: a pick button waits
    h.step()
    action = h.tg.buttons(ANN_TG)[0].split(":")[1]
    h.tg.clear()
    for data in ("undo:" + "9" * 40, f"pick:{action}:²", f"pick:{action}:" + "9" * 30,
                 "psave:" + "9" * 25, "pundo:" + "9" * 19, "pick:٣:0"):  # fmt: skip
        h.tg.press(ANN, data)
    h.tg.press(OWNER, "approve:" + "9" * 30)
    h.tg.text(OWNER, "/approve " + "9" * 30)
    h.step()
    assert h.tg.answers() == [texts.EXPIRED_BUTTON] * 7
    assert texts.FAILED not in h.tg.texts()
    assert "failed" not in caplog.text


# --- attacks that found nothing: kept proven ------------------------------------------------------


def test_no_write_is_open_while_telegram_answers(h: Harness) -> None:
    """SQLite has one writer: whenever the bot waits for Telegram (any call, any handler, the
    jobs), the Hub can write at once. The probe tries a write from outside at every call."""
    setup_owner(h)
    path = _db_path(h)
    with h.session() as db:  # the probe itself sees a held write
        group.put_state(db, "probe", 1, h.clock.now())
        assert not _write_lock_free(path)
        db.rollback()
    held: list[str] = []
    probed: set[str] = set()

    def probe(method: str) -> None:
        probed.add(method)
        if not _write_lock_free(path):
            held.append(method)

    h.tg.probe = probe

    def stale_seen(member_id: int) -> None:  # the next turn of this member writes first
        with h.session() as db:
            row = db.get(Member, member_id)
            assert row is not None
            row.last_seen_at = None
            db.commit()

    # Joining: greeting, /start (getChatMember), consent, the check again, the owner approves.
    h.tg.in_chat[(GROUP_ID, CAT_TG)] = "member"
    h.tg.text(CAT, "hi", GROUP)
    h.tg.text(CAT, "/start join")
    h.tg.press(CAT, "join:ok")
    h.tg.press(CAT, "join:r1")
    h.step()
    h.clock.advance(601)  # the membership check is asked again
    h.tg.press(CAT, "join:r1w1")
    h.step()
    cat = h.member(CAT_TG)
    assert cat is not None and cat.status == "pending"
    h.tg.press(OWNER, f"approve:{cat.id}")
    h.step(2)  # the approval notice goes through the outbox
    # Logging, a photo, generations, reading back.
    ann = _member(h, ANN_TG, "Ann", weekly_summary=True, announce_prs=True)
    _member(h, BEN_TG, "Ben", weekly_summary=True)
    h.tg.text(ANN, "bench 100x5", GROUP)
    h.tg.text(BEN, "squat 100x5", GROUP)
    h.tg.text(ANN, "82.4 kg", GROUP)
    h.tg.text(ANN, "journal: " + NOTE)
    h.step()
    stale_seen(ann)
    h.tg.photo(ANN, JPEG, caption="progress")
    h.step()
    stale_seen(ann)
    h.tg.text(ANN, "/plan new")
    h.step()
    for command in ("/program new", "/export", "/journal", "/records", "/photos"):
        h.tg.text(ANN, command)
    h.step()
    # The weekly summary (Sunday 20:00 Vilnius), then a member leaves the group.
    h.clock.advance((6 * 24 + 11) * 3600)
    h.step()
    assert any(t.startswith("<b>This week</b>") for t in h.tg.texts(GROUP_ID))
    h.tg.in_chat[(GROUP_ID, BEN_TG)] = "left"
    h.tg.service(BEN, GROUP, left_chat_member=BEN)
    h.step(2)
    assert (h.member(BEN_TG) or Member()).status == "left"
    assert held == []
    assert {"getChatMember", "getFile", "download", "sendMessage", "editMessageText",
            "sendDocument", "setMessageReaction", "sendPhoto"} <= probed  # fmt: skip


def test_the_hub_and_the_bot_write_at_once(
    h: Harness, anon: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bot and Hub writing at the same moment: each waits for the other (busy timeout), then
    both writes land; nobody reads "That did not work"."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    hub = login(anon, OTHER)
    # 1. The Hub writes while the bot's turn holds its write (in the middle of a lift log).
    real = workouts.put_set
    took: list[tuple[int, float]] = []
    threads: list[threading.Thread] = []

    def hub_request() -> None:
        start = time.monotonic()
        status = hub.post("/api/fitness/group/link-code").status_code
        took.append((status, time.monotonic() - start))

    def put_set(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        if not threads:  # the turn now holds the write; the Hub asks to write meanwhile
            threads.append(threading.Thread(target=hub_request))
            threads[0].start()
            time.sleep(0.3)
        return out

    monkeypatch.setattr(workouts, "put_set", put_set)
    h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    threads[0].join(20)
    assert _sets(h, ann) == [(BENCH, 100.0, 5)]
    ((status, seconds),) = took
    assert status == 201 and seconds >= 0.2  # it waited for the bot's commit, then wrote
    assert _count(h, BotLinkCode) == 1
    # 2. The bot writes while the Hub holds a write.
    monkeypatch.setattr(workouts, "put_set", real)
    con = sqlite3.connect(_db_path(h), isolation_level=None, check_same_thread=False)
    con.execute("BEGIN IMMEDIATE")
    release = threading.Timer(0.3, lambda: con.execute("COMMIT"))
    h.tg.text(ANN, "squat 100x5", GROUP)
    start = time.monotonic()
    release.start()
    h.step()
    waited = time.monotonic() - start
    release.join()
    con.close()
    assert waited >= 0.2 and _sets(h, ann)[-1] == ("back-squat", 100.0, 5)
    assert texts.FAILED not in h.tg.texts()


def test_a_crash_in_the_middle_of_a_multi_set_log(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killed after two of three sets: nothing is half-written; the next process replays the
    message and writes each set once. Killed after the commit: nothing is replayed."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    real = workouts.put_set
    calls = {"n": 0}

    def dies_at_the_third(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 3:
            raise Crash
        return real(*args, **kwargs)

    monkeypatch.setattr(workouts, "put_set", dies_at_the_third)
    posted = h.tg.text(ANN, "bench 100x5, 95x6, 90x8", GROUP)
    with pytest.raises(Crash):
        h.runner.cycle()
    assert _sets(h, ann) == [] and _count(h, BotAction) == 0
    monkeypatch.setattr(workouts, "put_set", real)

    def restart() -> None:  # systemd starts a new process once the old heartbeat is stale
        h.clock.advance(91)
        again = Runner(make_runtime(h.factory), h.tg.client, h.clock, poll_timeout=0)
        assert again.start(tries=1)
        h.runner = again

    restart()
    h.step()
    three = [(BENCH, 100.0, 5), (BENCH, 95.0, 6), (BENCH, 90.0, 8)]
    assert _sets(h, ann) == three
    h.tg.redeliver = [posted]  # Telegram sends it once more: still those three
    h.step()
    assert _sets(h, ann) == three and _count(h, BotAction) == 1
    # Killed after the commit, while replying: the log and the offset are saved together.

    def killed(out: Any) -> Any:
        raise Crash

    h.tg.text(ANN, "squat 100x5", GROUP)
    monkeypatch.setattr(h.runner.sender, "send", killed)
    with pytest.raises(Crash):
        h.runner.cycle()
    restart()
    h.tg.clear()
    h.step()
    assert _sets(h, ann) == [*three, ("back-squat", 100.0, 5)]
    assert h.tg.texts(GROUP_ID) == []  # not handled again (its reply was lost with the process)


def test_buttons_replayed_after_undo_after_forget_or_by_another_member(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    _member(h, BEN_TG, "Ben")
    h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    (undo,) = h.tg.buttons(GROUP_ID)
    h.tg.text(ANN, "press 50x5")
    h.step()
    picks = h.tg.buttons(ANN_TG)
    pick, pick_none = picks[0], picks[-1]
    h.tg.photo(ANN, JPEG)
    h.step()
    psave, pskip = h.tg.buttons(ANN_TG)
    plans_before = _plan_versions(h, ann)
    h.tg.text(ANN, "/plan new")
    h.step()
    pundo = next(b for b in h.tg.buttons(ANN_TG) if b.startswith("pundo:"))
    plans_new = _plan_versions(h, ann)
    assert plans_new != plans_before
    mine = [undo, pick, psave, pskip, pundo]
    # Ben presses each of Ann's buttons (crafted, or seen in the group): not his.
    h.tg.clear()
    h.tg.press(BEN, undo, GROUP)
    for data in mine[1:]:
        h.tg.press(BEN, data)
    h.step()
    assert h.tg.answers() == [texts.NOT_YOURS] * 5
    assert _sets(h, ann) == [(BENCH, 100.0, 5)] and _plan_versions(h, ann) == plans_new
    assert _count(h, Photo) == 0 and not [c for c in h.tg.calls if c.method == "getFile"]
    # Ann presses each twice (a double tap, a replay): the second does nothing.
    h.tg.clear()
    for data in (undo, undo, pick_none, pick, pskip, psave, pundo, pundo):
        h.tg.press(ANN, data, GROUP if data == undo else None)
    h.step()
    assert h.tg.answers() == [
        texts.DONE, texts.EXPIRED_BUTTON, None, texts.EXPIRED_BUTTON, None, texts.EXPIRED_BUTTON,
        texts.DONE, texts.EXPIRED_BUTTON,
    ]  # fmt: skip
    assert _sets(h, ann) == [] and _count(h, Photo) == 0 and _plan_versions(h, ann) == plans_before
    # After /forget every old button is a stranger's: nothing is read or written for her.
    h.tg.text(ANN, "/forget")
    h.tg.press(ANN, "forget:1")
    h.tg.press(ANN, "forget:2")
    h.step()
    assert h.member(ANN_TG) is None
    rows = _count(h, Member), _count(h, BotAction), _count(h, Audit)
    h.tg.clear()
    after = [*mine, "priv:announce_prs", "share:r1w1", "su:goal:lose", "forget:2"]
    after.append("pday:2026-11-30")
    for data in after:
        h.tg.press(ANN, data)
    h.step()
    assert h.tg.answers() == [texts.NOT_YOURS] * len(after)
    assert (_count(h, Member), _count(h, BotAction), _count(h, Audit)) == rows


def test_owner_only_actions_from_a_member_or_a_waiting_one(h: Harness) -> None:
    setup_owner(h)
    ben = add_member(h, BEN_TG, "Ben")
    cat = add_member(h, CAT_TG, "Cat", status="pending")
    h.tg.press(CAT, f"approve:{cat}")  # the waiting member approves themselves
    h.tg.text(CAT, f"/approve {cat}")
    h.tg.press(BEN, f"decline:{cat}")
    h.tg.text(BEN, f"/decline {cat}", GROUP)
    h.tg.text(BEN, f"/remove {ben}")
    h.tg.text(BEN, "/members")
    h.tg.text(BEN, "/botstatus", GROUP)
    h.tg.bot_added(BEN, OTHER_GROUP)  # a member adds the bot elsewhere: it leaves
    h.tg.text(BEN, "/here", OTHER_GROUP)
    h.step()
    cat_row, ben_row = h.member(CAT_TG), h.member(BEN_TG)
    assert cat_row is not None and cat_row.status == "pending"
    assert ben_row is not None and ben_row.status == "active"
    assert h.tg.answers() == [texts.WAITING, texts.NOT_YOURS]
    assert h.tg.texts(CAT_TG) == [texts.WAITING]
    assert h.tg.texts(BEN_TG) == [texts.OWNER_ONLY] * 2
    assert h.tg.texts(GROUP_ID) == [] and h.tg.sent("leaveChat") == [{"chat_id": OTHER_ID}]
    with h.session() as db:
        chat = db.get(BotChat, OTHER_ID)
        assert chat is None
        assert {a.action for a in db.scalars(select(Audit))} <= {"chat_refused", "owner_set",
                                                                "link", "chat_allowed"}  # fmt: skip


def test_every_handler_failure_logs_ids_only(
    h: Harness, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every command, button and log with its services broken by an exception that holds
    a name, a weight, a note and the token: the log has the update id, the exception type and
    ``file:line`` only, and each member reads "That did not work, nothing was saved"."""
    caplog.set_level(logging.DEBUG)
    setup_owner(h)
    ann = _member(h, ANN_TG, "Zebulonia")
    pending = add_member(h, CAT_TG, "Quintavius", status="pending")
    zeb = user(ANN_TG, "Zebulonia", "zeb_user")
    secret = "Zebulonia 82.4 kg sore knee"

    def broken(self: Turn, member: Member) -> Any:
        raise RuntimeError(f"{secret} {TOKEN}")

    monkeypatch.setattr(Turn, "ctx", broken)
    updates: list[tuple[dict[str, Any], str]] = []
    for name in sorted(handlers.COMMANDS):
        updates.append((zeb, f"/{name} {secret}"))
    updates += [(zeb, "bench 100x5"), (zeb, "82.4 kg"), (zeb, "journal: " + secret)]
    updates.append((OWNER, f"/decline {pending}"))
    for n, (who, text) in enumerate(updates):
        if n % 10 == 0:
            h.step()
            h.clock.advance(61)
        h.tg.text(who, text)
    h.step()
    for verb in sorted(handlers.BUTTONS):
        h.tg.press(zeb, f"{verb}:1")
    h.step()
    failed = re.findall(r"update \d+ failed: RuntimeError at \S+:\d+", caplog.text)
    told = (
        h.tg.texts(ANN_TG).count(texts.FAILED)
        + h.tg.texts(OWNER_TG).count(texts.FAILED)
        + h.tg.answers().count(texts.FAILED)
    )
    assert len(failed) >= 12 and told == len(failed)
    for needle in (TOKEN, "Zebulonia", "zeb_user", "Quintavius", "82.4", "knee", str(ann)):
        assert needle not in caplog.text, needle


def test_nothing_is_read_before_the_allowlist_and_the_member_check(h: Harness) -> None:
    """Gate steps 3 to 5 for every kind of update that carries text: an edit, a photo with a
    caption, a button, a reply from an anonymous admin. No SQL statement runs for them."""
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    h.step()  # the directory is loaded
    eve = user(EVE_TG, "Eve")
    anonymous: dict[str, Any] = {
        "sender_chat": {"id": GROUP_ID, "type": "supergroup", "title": "Gym friends"}
    }
    raw = [
        h.tg.edit(h.tg.text(eve, "hi", GROUP), "bench 100x5"),
        h.tg.edit(h.tg.text(eve, "hi"), "82.4 kg"),
        h.tg.photo(eve, JPEG, GROUP, caption="bench 100x5"),
        h.tg.photo(eve, JPEG, caption="progress"),
        h.tg.edit(h.tg.text(ANN, "hi", OTHER_GROUP), "bench 100x5"),
        h.tg.photo(ANN, JPEG, OTHER_GROUP, caption="progress"),
        h.tg.text(user(1087654321, "Group"), "bench 100x5", GROUP, **anonymous),
        h.tg.press(eve, "undo:1"),
        h.tg.press(ANN, "undo:1", OTHER_GROUP),
        h.tg.text(user(EVE_TG + 1, "Bot") | {"is_bot": True}, "/start", private(EVE_TG + 1)),
    ]
    updates = [u for u in map(parse_update, raw) if u is not None]
    assert len(updates) == len(raw)
    with contextmanager(statements)(h.factory) as seen:
        for update in updates:
            h.runner.handle(update)
    assert seen == []
