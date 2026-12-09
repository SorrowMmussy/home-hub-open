"""A watch file sent to the bot.

Files are built by ``tests/fit_builder.py``; Telegram is the fake. Monday 30 Nov 2026, 07:30
UTC. A member logs a lift (which opens the day's session), sends the file, and gets the reply
of 3.8 in the private chat.
"""

import logging
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.models import Audit, BotAction, BotOutbox, DeviceActivity, Workout
from homehub_fitness.schemas import WorkoutIn
from homehub_fitness.services import devices, group, workouts
from homehub_fitness.services.common import require_profile
from tests import fit_builder as fb
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    GROUP,
    GROUP_ID,
    Harness,
    add_member,
    setup_owner,
    user,
)
from tests.bot.test_logging import _setup
from tests.bot.test_review import _db_path, _write_lock_free

ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
MORNING = datetime(2026, 11, 30, 6, 0)  # naive UTC: 08:00 in Vilnius, the same Monday
FIT = fb.strength(MORNING)


def member(h: Harness, tg: int, name: str, *, watch: bool = True, setup: bool = True) -> int:
    member_id = add_member(h, tg, name)
    if setup:
        _setup(h, member_id)
    if watch:
        with h.factory() as db:
            devices.set_watch(_ctx(h, db, member_id), True)
    return member_id


def _ctx(h: Harness, db: Any, member_id: int) -> Any:
    return h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)


def activities(h: Harness, member_id: int | None = None) -> list[DeviceActivity]:
    with h.factory() as db:
        q = select(DeviceActivity).order_by(DeviceActivity.id)
        if member_id is not None:
            q = q.where(DeviceActivity.user_id == member_id)
        return list(db.scalars(q))


def fetched(h: Harness) -> list[str]:
    return [c.method for c in h.tg.calls if c.method in ("getFile", "download")]


def audit(h: Harness) -> list[tuple[str, str | None]]:
    with h.factory() as db:
        found = db.execute(
            select(Audit.action, Audit.detail).where(Audit.action.like("watch%")).order_by(Audit.id)
        )
        return [(a, d) for a, d in found]


def send(h: Harness, who: dict[str, Any], data: bytes = FIT, name: str | None = "1_ACTIVITY.fit",
         **kw: Any) -> None:  # fmt: skip
    h.clock.advance(4)
    h.tg.document(who, data, name, **kw)
    h.step()


def say(h: Harness, who: dict[str, Any], text: str, chat: dict[str, Any] | None = None) -> None:
    h.clock.advance(4)
    h.tg.text(who, text, chat)
    h.step()


def press(h: Harness, who: dict[str, Any], data: str) -> None:
    h.clock.advance(4)
    h.tg.press(who, data)
    h.step()


def last(h: Harness, chat_id: int = ANN_TG) -> str:
    return h.tg.texts(chat_id)[-1]


def session_of(h: Harness, member_id: int) -> Workout:
    with h.factory() as db:
        row = db.scalar(select(Workout).where(Workout.user_id == member_id))
        assert row is not None
        return row


def second_session(h: Harness, member_id: int) -> int:
    """Finish the day's session and open another one on the same day."""
    with h.factory() as db:
        ctx = _ctx(h, db, member_id)
        for w in db.scalars(select(Workout).where(Workout.user_id == member_id)):
            workouts.finish(ctx, w.id, None)
        body = WorkoutIn(date=h.runner.bot.today(), client_id="second")
        w2, created = workouts.create_workout(ctx, require_profile(ctx), body)
        assert created
        return w2.id


# --- the switch: off until the member says yes ----------------------------------------


def test_first_file_asks_before_anything_is_kept(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", watch=False)
    member(h, BEN_TG, "Ben", watch=False)
    send(h, ANN)
    assert h.tg.texts(ANN_TG) == [texts.watch_consent(devices.WATCH_CONSENT)]
    assert "Not the file, not where you were" in last(h)
    yes, no = h.tg.buttons(ANN_TG)
    assert yes.startswith("wt:y:") and no.startswith("wt:n:")
    assert fetched(h) == [] and activities(h) == [] and audit(h) == []  # not even downloaded
    press(h, BEN, yes)  # somebody else's question
    assert h.tg.answers()[-1] == texts.NOT_YOURS and fetched(h) == [] and audit(h) == []
    press(h, ANN, yes)
    assert audit(h) == [("watch_on", "2026-12")]
    assert fetched(h) == ["getFile", "download"]
    (row,) = activities(h, ann)
    assert row.sport == "strength" and row.device == "Garmin Forerunner 265"
    assert h.tg.texts(ANN_TG)[-2] == texts.WATCH_ON
    assert last(h).startswith("<b>Garmin Forerunner 265</b> · Strength · Mon 30 Nov")
    with h.factory() as db:  # the waiting file's reference is gone
        (offer,) = db.scalars(select(BotAction).where(BotAction.kind == "watch_ask")).all()
        assert offer.payload == {} and offer.undone_at is not None
    press(h, ANN, yes)  # the same button again: nothing twice
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and len(activities(h)) == 1
    h.tg.clear()
    send(h, ANN, fb.strength(MORNING + timedelta(hours=3)))  # from now on: no question
    assert len(activities(h, ann)) == 2 and len(h.tg.texts(ANN_TG)) == 1


def test_no_keeps_nothing(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", watch=False)
    send(h, ANN)
    _, no = h.tg.buttons(ANN_TG)
    press(h, ANN, no)
    assert last(h) == texts.WATCH_NOT_KEPT
    assert fetched(h) == [] and activities(h) == [] and audit(h) == []
    row = h.member(ANN_TG)
    assert row is not None and not row.settings.get("watch") and row.id == ann
    with h.factory() as db:
        (offer,) = db.scalars(select(BotAction).where(BotAction.kind == "watch_ask")).all()
        assert offer.payload == {}
    send(h, ANN)  # the next file asks again
    assert last(h) == texts.watch_consent(devices.WATCH_CONSENT)


def test_an_unanswered_question_forgets_the_file_after_a_day(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann", watch=False)
    send(h, ANN)
    yes, _ = h.tg.buttons(ANN_TG)
    with h.factory() as db:
        assert group.purge(db, h.clock.now() + timedelta(hours=23))["photo_offers"] == 0
        assert group.purge(db, h.clock.now() + timedelta(hours=25))["photo_offers"] == 1
        db.commit()
    assert h.count(BotAction) == 0
    press(h, ANN, yes)
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and fetched(h) == []


def test_switch_off_offers_deleting(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    send(h, ANN)
    send(h, ANN, fb.run(MORNING + timedelta(hours=1)))
    say(h, ANN, "/privacy")
    assert "Watch data: on · 2 activities kept" in last(h)
    assert h.tg.buttons(ANN_TG) == [
        "priv:announce_prs", "priv:weekly_summary", "priv:watch", "wt:da",
    ]  # fmt: skip
    press(h, ANN, "priv:watch")
    row = h.member(ANN_TG)
    assert row is not None and row.settings["watch"] is False
    assert "Watch data: off · 2 activities kept" in last(h)  # off keeps what is there
    assert "wt:da" in h.tg.buttons(ANN_TG)  # and offers to delete it
    assert len(activities(h, ann)) == 2
    send(h, ANN, fb.strength(MORNING + timedelta(hours=5)))  # off: the next file asks again
    assert last(h) == texts.watch_consent(devices.WATCH_CONSENT) and len(activities(h)) == 2
    press(h, ANN, "wt:da")  # one tap
    assert last(h) == "Deleted: 2 activities from your watch. Nothing of it is left."
    assert activities(h) == []
    assert audit(h)[-2:] == [("watch_off", None), ("watch_delete", "n:2")]
    say(h, ANN, "/privacy")
    assert "Watch data: off · nothing kept" in last(h) and "wt:da" not in h.tg.buttons(ANN_TG)
    press(h, ANN, "priv:watch")  # on again needs a yes to the text
    assert last(h) == texts.watch_consent(devices.WATCH_CONSENT)
    row = h.member(ANN_TG)
    assert row is not None and row.settings["watch"] is False
    assert h.tg.buttons(ANN_TG) == ["wt:y:0", "wt:n:0"]
    press(h, ANN, "wt:y:0")
    row = h.member(ANN_TG)
    assert row is not None and row.settings["watch"] is True and last(h) == texts.WATCH_ON_SEND
    press(h, ANN, "wt:da")
    assert last(h) == texts.WATCH_NOTHING


def test_watch_command_explains_the_export(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann", watch=False)
    say(h, ANN, "/watch")
    lines = last(h).split("\n")
    assert lines[0] == texts.WATCH_HEAD and [line[:2] for line in lines[1:5]] == [
        "1.", "2.", "3.", "4.",
    ]  # fmt: skip
    assert "connect.garmin.com" in lines[1] and ".zip or a .fit" in lines[3]
    assert "Watch data: off · nothing kept." in last(h) and devices.WATCH_CONSENT in last(h)
    assert h.tg.buttons(ANN_TG) == ["wt:y:0", "wt:n:0"]
    press(h, ANN, "wt:y:0")
    send(h, ANN)
    say(h, ANN, "/watch")
    assert "Watch data: on · 1 activity kept." in last(h) and h.tg.buttons(ANN_TG) == ["wt:da"]
    say(h, ANN, "/watch", GROUP)
    assert last(h, GROUP_ID) == texts.PRIVATE_ONLY
    assert "/watch" in texts.help_text("active", False)
    assert "watch" in [name for name, _ in texts.COMMANDS]


# --- the reply ------------------------------------------------------------------------


def test_strength_file_gives_sets_rest_and_zones(h: Harness) -> None:
    """The reply of 3.8: the device, the time, heart rate, five zone numbers and a bar, the
    sets, real rest against planned rest, training effect, rough calories, the session."""
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    say(h, ANN, "bench 100x5")  # opens Monday's session
    w = session_of(h, ann)
    h.tg.clear()
    send(h, ANN)
    (row,) = activities(h, ann)
    assert (row.workout_id, row.match) == (w.id, "auto")
    (sent,) = h.tg.sent("sendMessage", ANN_TG)
    assert sent["protect_content"] is True  # heart-rate numbers: not to be forwarded
    lines = sent["text"].split("\n")
    assert lines[0] == "<b>Garmin Forerunner 265</b> · Strength · Mon 30 Nov"
    assert lines[1] == "Time 13:45 · heart rate 118 on average, 156 at most"
    assert lines[2].startswith("Zones 1–5: 4:00 · 5:00 · 3:00 · 1:00 · 0:00  ")
    assert len(lines[2].split("  ")[1]) == 5  # the bar: one block a zone
    with h.factory() as db:
        planned = devices.out(_ctx(h, db, ann), row)["planned_rest_s"]
    assert planned is not None
    minutes, seconds = divmod(planned, 60)
    assert lines[3] == (
        f"Sets on the watch: 4 · rest 2:00 on average (planned {minutes}:{seconds:02d})"
    )
    assert lines[4] == "Training effect: 2.4 aerobic, 1.1 anaerobic"
    assert lines[5] == "About 310 kcal (rough)"
    assert lines[6] == f"Next to: Mon 30 Nov · {w.name}" and len(lines) == 7
    assert h.tg.buttons(ANN_TG) == [f"wt:x:{row.id}", f"wt:d:{row.id}"]


def test_calories_are_marked_rough(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann")
    send(h, ANN, fb.strength(MORNING, aerobic_te=None, anaerobic_te=None))
    assert "About 310 kcal (rough)" in last(h).split("\n")
    assert "Training effect" not in last(h)
    send(h, ANN, fb.strength(MORNING + timedelta(hours=2), kcal=None))
    assert "kcal" not in last(h)


def test_device_name_is_shown(h: Harness) -> None:
    """Garmin's attribution rule; and the file's own name for the watch never is."""
    setup_owner(h)
    member(h, ANN_TG, "Ann")
    evil = "<b>Free</b> watch"
    send(h, ANN, fb.strength(MORNING, product=fb.FENIX7, product_name=evil))
    assert last(h).startswith("<b>Garmin Fenix 7</b> · Strength")
    send(h, ANN, fb.strength(MORNING + timedelta(hours=2), manufacturer=9_999, product_name=evil))
    assert last(h).startswith("<b>Watch</b> · Strength") and "Free" not in last(h)


def test_a_run_is_kept_unmatched(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    say(h, ANN, "bench 100x5")
    send(h, ANN, fb.zipped(("77_ACTIVITY.fit", fb.run(MORNING))), "77.zip")
    (row,) = activities(h, ann)
    assert (row.sport, row.workout_id, row.match, row.sets) == ("run", None, "none", None)
    assert last(h).startswith("<b>Garmin Forerunner 265</b> · Run · Mon 30 Nov")
    assert last(h).endswith(texts.WATCH_NOT_STRENGTH)
    assert h.tg.buttons(ANN_TG) == [f"wt:d:{row.id}"]


def test_same_file_twice_is_one_row(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    send(h, ANN)
    send(h, ANN)
    assert len(activities(h, ann)) == 1 and texts.WATCH_HAVE_IT in last(h)
    send(h, ANN, fb.zipped(("1_ACTIVITY.fit", FIT)), "export.ZIP")  # the zip of the same file
    assert len(activities(h, ann)) == 1 and texts.WATCH_HAVE_IT in last(h)


# --- the right session, or a question -------------------------------------------------


def test_no_session_yet_then_it_lands_when_logged(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    send(h, ANN)
    (row,) = activities(h, ann)
    assert (row.workout_id, row.match) == (None, "none")
    assert last(h).endswith(texts.WATCH_NO_SESSION) and h.tg.buttons(ANN_TG) == [f"wt:d:{row.id}"]
    say(h, ANN, "bench 100x5")  # the session is logged after the file came
    (row,) = activities(h, ann)
    assert (row.workout_id, row.match) == (session_of(h, ann).id, "auto")


def test_two_candidates_ask(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    ben = member(h, BEN_TG, "Ben")
    say(h, ANN, "bench 100x5")
    first = session_of(h, ann).id
    second = second_session(h, ann)
    send(h, ANN)
    (row,) = activities(h, ann)
    assert (row.workout_id, row.match) == (None, "none")
    assert last(h).endswith(texts.WATCH_WHICH)
    assert h.tg.buttons(ANN_TG) == [
        f"wt:m:{row.id}:{first}", f"wt:m:{row.id}:{second}", f"wt:x:{row.id}", f"wt:d:{row.id}",
    ]  # fmt: skip
    press(h, BEN, f"wt:m:{row.id}:{second}")  # not Ben's activity
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and activities(h, ann)[0].workout_id is None
    say(h, BEN, "squat 100x5")  # Ben's own session: Ann's activity can never land on it
    press(h, ANN, f"wt:m:{row.id}:{session_of(h, ben).id}")
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and activities(h, ann)[0].workout_id is None
    press(h, ANN, f"wt:m:{row.id}:{second}")
    (row,) = activities(h, ann)
    assert (row.workout_id, row.match) == (second, "manual")
    assert "Next to: Mon 30 Nov · " in last(h)
    assert h.tg.buttons(ANN_TG) == [f"wt:x:{row.id}", f"wt:d:{row.id}"]


def test_not_this_session_and_delete(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    member(h, BEN_TG, "Ben")
    say(h, ANN, "bench 100x5")
    send(h, ANN)
    (row,) = activities(h, ann)
    assert row.workout_id is not None
    press(h, ANN, f"wt:x:{row.id}")
    (row,) = activities(h, ann)
    assert (row.workout_id, row.match) == (None, "manual")
    assert last(h).endswith(texts.WATCH_ON_ITS_OWN)
    workout_id = session_of(h, ann).id  # still offered: the member may change their mind
    assert h.tg.buttons(ANN_TG) == [f"wt:m:{row.id}:{workout_id}", f"wt:d:{row.id}"]
    say(h, ANN, "squat 100x5")  # another log that day: it is not put back by itself
    assert activities(h, ann)[0].workout_id is None
    press(h, BEN, f"wt:d:{row.id}")
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and len(activities(h, ann)) == 1
    for junk in ("wt:d:", "wt:d:abc", "wt:m:1", f"wt:m:{row.id}:x", "wt:q:1", "wt:", "wt:d:0"):
        press(h, ANN, junk)
        assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and len(activities(h, ann)) == 1
    press(h, ANN, f"wt:d:{row.id}")
    assert activities(h) == [] and last(h) == texts.WATCH_DELETED
    press(h, ANN, f"wt:d:{row.id}")  # gone already
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON


def test_undoing_the_only_log_lets_the_activity_wait(h: Harness) -> None:
    """The session goes when its only log is undone; its watch activity waits for the next."""
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    say(h, ANN, "bench 100x5")
    send(h, ANN)
    assert activities(h, ann)[0].match == "auto"
    say(h, ANN, "/undo")
    assert h.count(Workout) == 0
    (row,) = activities(h, ann)
    assert (row.workout_id, row.match) == (None, "none")
    say(h, ANN, "bench 100x5")
    assert activities(h, ann)[0].workout_id == session_of(h, ann).id


# --- what is not taken ----------------------------------------------------------------


def test_group_documents_are_ignored(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    send(h, ANN, FIT, "1_ACTIVITY.fit", chat=GROUP)
    send(h, ANN, fb.zipped(("a.fit", FIT)), "export.zip", chat=GROUP)
    send(h, ANN, FIT, "1_ACTIVITY.fit", chat=GROUP, caption="progress")
    assert h.tg.calls == [] or [c.method for c in h.tg.calls] == ["getUpdates"] * len(h.tg.calls)
    assert fetched(h) == [] and h.tg.texts() == []
    assert activities(h, ann) == [] and h.count(BotAction) == 0


def test_document_of_another_type_is_not_downloaded(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    for name in ("plan.pdf", "photo.jpg", "1_ACTIVITY.fit.txt", "fit", None):
        h.tg.clear()
        send(h, ANN, FIT, name)
        assert h.tg.texts(ANN_TG) == [texts.PHOTO_FILE], name  # not a watch file
    # a watch file above 8 MB by Telegram's own word: refused before any download
    send(h, ANN, b"x", "big.fit", size=devices.MAX_BYTES + 1)
    assert last(h) == texts.WATCH_REFUSED["too_big"]
    # the message said it was small; Telegram's file service says otherwise
    send(h, ANN, b"\x00" * (devices.MAX_BYTES + 1), "liar.fit", size=1000)
    assert last(h) == texts.WATCH_REFUSED["too_big"]
    assert "download" not in fetched(h) and activities(h, ann) == []


def test_hostile_files_are_refused_and_the_bot_goes_on(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    cases = [
        (b"not a watch file at all, just words", "a.fit", "not_fit"),
        (FIT[:300], "cut.fit", "damaged"),
        (fb.zipped(("a.fit", FIT), ("b.fit", FIT), ("c.fit", FIT), ("d.fit", FIT)), "a.zip",
         "zip_entries"),
        (fb.zipped(("a.fit", b"\x00" * (devices.MAX_BYTES + 1))), "bomb.zip", "too_big"),
        (b"PK\x03\x04 nothing more", "a.zip", "bad_zip"),
        (fb.Fit().message(fb.FILE_ID, [(0, "enum", 5)]).build(), "workout.fit", "no_session"),
        (fb.strength(datetime(2031, 1, 1, 9, 0)), "future.fit", "clock"),
    ]  # fmt: skip
    for data, name, reason in cases:
        send(h, ANN, data, name)
        assert last(h) == texts.WATCH_REFUSED[reason], reason
    assert activities(h) == []
    send(h, ANN)  # and a good one right after
    assert len(activities(h, ann)) == 1


def test_a_failed_download_says_so(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    h.tg.fail("getFile", 400, description="file is gone")
    send(h, ANN)
    assert last(h) == texts.FAILED and activities(h, ann) == []
    h.tg.fail("download", 404)
    send(h, ANN)
    assert last(h) == texts.FAILED and activities(h, ann) == []


def test_ten_files_a_day(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    for _ in range(10):
        h.clock.advance(60)
        send(h, ANN)
    assert texts.WATCH_HAVE_IT in last(h)
    h.clock.advance(60)
    send(h, ANN)
    assert last(h) == texts.WATCH_LIMIT and len(activities(h, ann)) == 1
    assert fetched(h).count("download") == 10


# --- privacy of the reply and of the logs -----------------------------------------------------


def test_the_reply_is_never_kept_for_later(h: Harness) -> None:
    """It holds heart-rate numbers: when it cannot be sent, it is dropped, not queued."""
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    say(h, ANN, "bench 100x5")
    h.tg.fail("sendMessage", 0)  # the connection drops as the reply goes out
    send(h, ANN)
    (row,) = activities(h, ann)
    assert row.workout_id is not None and h.count(BotOutbox) == 0
    # the same for a change of it: "not this session" edits the numbers in place
    h.tg.fail("editMessageText", 0)
    press(h, ANN, f"wt:x:{row.id}")
    assert activities(h, ann)[0].match == "manual" and h.count(BotOutbox) == 0
    # (a plain line without numbers may wait, as every other reply of the bot does)
    h.tg.fail("editMessageText", 0)
    press(h, ANN, f"wt:d:{row.id}")
    with h.factory() as db:
        kept = [str(o.payload) for o in db.scalars(select(BotOutbox))]
    assert activities(h) == [] and len(kept) == 1 and texts.WATCH_DELETED in kept[0]
    assert "118" not in kept[0] and "heart" not in kept[0]


def test_nothing_of_a_file_reaches_a_log_line(h: Harness, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    setup_owner(h)
    member(h, ANN_TG, "Ann", watch=False)
    name = "Ann_evening_at_home_1234.fit"
    position = (652_000_000, 301_000_000)
    send(h, ANN, fb.strength(MORNING, positions=position, product_name="Ann's watch"), name)
    yes, _ = h.tg.buttons(ANN_TG)
    press(h, ANN, yes)
    send(h, ANN, b"\x0e\x10garbage that is not a FIT file", name)
    send(h, ANN, FIT[:500], name)
    logged = caplog.text
    for secret in ("Ann_evening", "at_home", "Ann's watch", "652000", "301000", "heart",
                   "Forerunner", "garbage", "kcal"):  # fmt: skip
        assert secret not in logged, secret
    with h.factory() as db:
        stored = [str(r.payload) + str(r.kind) for r in db.scalars(select(BotAction))]
        details = [str(a.detail) for a in db.scalars(select(Audit))]
    assert not [s for s in stored + details if "Ann_evening" in s or "652000" in s]


def test_no_write_is_open_while_the_file_comes(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann", watch=False)
    path = _db_path(h)
    held: list[str] = []
    probed: list[str] = []

    def probe(method: str) -> None:
        probed.append(method)
        if not _write_lock_free(path):
            held.append(method)

    h.tg.probe = probe
    send(h, ANN)
    yes, _ = h.tg.buttons(ANN_TG)
    press(h, ANN, yes)  # switches on, then fetches the waiting file
    send(h, ANN, fb.strength(MORNING + timedelta(hours=2)))
    assert probed.count("getFile") == 2 and probed.count("download") == 2
    assert held == []


def test_forget_deletes_watch_data(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    ben = member(h, BEN_TG, "Ben")
    send(h, ANN)
    send(h, BEN)
    say(h, ANN, "/forget")
    press(h, ANN, "forget:1")
    press(h, ANN, "forget:2")
    assert activities(h, ann) == [] and len(activities(h, ben)) == 1
