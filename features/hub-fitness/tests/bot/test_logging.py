"""Posting progress: lifts, weight and journal notes.

Synthetic people and numbers only; Telegram is the fake one, the socket guard stays on.
"""

import logging
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import logs
from homehub_fitness.bot.runner import Runner
from homehub_fitness.models import (
    Audit,
    BotAction,
    BotChat,
    BotPost,
    JournalNote,
    Member,
    MemberAlias,
    Weight,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import group, journal, profile, progress
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    Harness,
    add_member,
    setup_owner,
    user,
)
from tests.conftest import EXAMPLE, TODAY

ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
OWNER = user(OWNER_TG, "Alice", "alice")
CAT_TG = 5004
CAT = user(CAT_TG, "Cat")
BENCH = "bench-press"
NOTE = "synthetic: left knee felt odd on the last set"


def _setup(h: Harness, member_id: int) -> None:
    """A profile through the service, as /setup will make it."""
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        profile.setup(ctx, ProfileIn(**EXAMPLE))


def _member(h: Harness, tg: int, name: str, *, setup: bool = True, **settings: bool) -> int:
    member_id = add_member(h, tg, name, "active", **settings)
    if setup:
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


def _action(h: Harness, chat_id: int, message_id: int) -> BotAction:
    with h.factory() as db:
        row = db.scalar(
            select(BotAction).where(
                BotAction.chat_id == chat_id, BotAction.message_id == message_id
            )
        )
    assert row is not None
    return row


def _replies(h: Harness, chat_id: int) -> list[dict[str, Any]]:
    return h.tg.sent("sendMessage", chat_id)


def _all_bodies(h: Harness) -> str:
    return " ".join(str(c.body) for c in h.tg.calls)


# --- lifts ---------------------------------------------------------------------------


def test_group_lift_is_logged_with_reply_and_undo(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    posted = h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    assert _sets(h, ann) == [(BENCH, 100.0, 5)]
    reply = _replies(h, GROUP_ID)[-1]
    assert reply["text"].startswith("Logged: Barbell bench press 100 kg × 5")
    assert reply["reply_parameters"]["message_id"] == posted["message"]["message_id"]
    row = _action(h, GROUP_ID, posted["message"]["message_id"])
    assert h.tg.buttons(GROUP_ID) == [f"undo:{row.id}"]
    assert row.reply_message_id is not None  # the sent reply is remembered for edits
    h.tg.clear()
    h.tg.press(ANN, f"undo:{row.id}", GROUP, message_id=row.reply_message_id)
    h.step()
    assert _sets(h, ann) == []
    assert h.tg.texts(GROUP_ID) == [texts.UNDONE]
    assert h.tg.answers() == [texts.DONE]
    with h.factory() as db:  # the session the bot opened for it is gone too
        assert db.scalars(select(Workout).where(Workout.user_id == ann)).all() == []


def test_undo_removes_exactly_those_sets(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    first = h.tg.text(ANN, "bench 100x5, 95x6", GROUP)
    h.tg.text(ANN, "squat 140 3x5", GROUP)
    h.tg.text(ANN, "bench 90x8", GROUP)
    h.step()
    assert len(_sets(h, ann)) == 6
    row = _action(h, GROUP_ID, first["message"]["message_id"])
    h.tg.press(ANN, f"undo:{row.id}", GROUP, message_id=row.reply_message_id or 0)
    h.step()
    assert _sets(h, ann) == [("back-squat", 140.0, 5)] * 3 + [(BENCH, 90.0, 8)]
    h.tg.text(ANN, "/undo", GROUP)  # the last one of the last 24 h in this chat
    h.step()
    assert _sets(h, ann) == [("back-squat", 140.0, 5)] * 3
    assert h.tg.texts(GROUP_ID)[-1] == texts.UNDONE
    h.tg.press(ANN, f"undo:{row.id}", GROUP, message_id=row.reply_message_id or 0)
    h.step()  # pressed twice: nothing more goes
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    assert len(_sets(h, ann)) == 3


def test_editing_the_message_corrects_the_log(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    posted = h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    reply_id = _action(h, GROUP_ID, posted["message"]["message_id"]).reply_message_id
    h.tg.clear()
    h.tg.edit(posted, "bench 102.5x5\nsquat 3x5 @ 140")
    h.step()
    assert _sets(h, ann) == [(BENCH, 102.5, 5)] + [("back-squat", 140.0, 5)] * 3
    assert h.tg.sent("sendMessage", GROUP_ID) == []  # the earlier reply is edited, not a new one
    edits = h.tg.sent("editMessageText", GROUP_ID)
    assert [e["message_id"] for e in edits] == [reply_id]
    assert "102.5 kg × 5" in edits[0]["text"] and "back squat 3 × 5 at 140 kg" in edits[0]["text"]


def test_edit_to_nonsense_undoes_the_log(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    posted = h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    h.tg.edit(posted, "great session everyone")
    h.step()
    assert _sets(h, ann) == []
    assert h.tg.texts(GROUP_ID)[-1] == texts.UNDONE_EDIT
    assert _action(h, GROUP_ID, posted["message"]["message_id"]).undone_at is not None
    h.tg.edit(posted, "bench 100x5")  # and back again: logged again
    h.step()
    assert _sets(h, ann) == [(BENCH, 100.0, 5)]


def test_edited_group_weigh_in_moves_its_reaction(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    posted = h.tg.text(ANN, "82.4 kg", GROUP)
    h.step()
    h.tg.clear()
    h.tg.edit(posted, "bench 100x5")  # now a lift: the 👍 goes, a reply comes
    h.step()
    reactions = [r["reaction"] for r in h.tg.sent("setMessageReaction", GROUP_ID)]
    assert reactions == [[]]
    assert h.tg.texts(GROUP_ID)[-1].startswith("Logged: Barbell bench press 100 kg × 5")
    with h.factory() as db:
        assert db.scalars(select(Weight).where(Weight.user_id == ann)).all() == []
    assert _sets(h, ann) == [(BENCH, 100.0, 5)]


def test_lifts_and_weight_need_setup_but_the_journal_does_not(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann", setup=False)
    h.tg.text(ANN, "bench 100x5")
    h.tg.text(ANN, "82.4 kg")
    h.tg.text(ANN, "journal: " + NOTE)
    h.step()
    assert h.tg.texts(ANN_TG)[:2] == [texts.NEED_SETUP, texts.NEED_SETUP]
    assert _sets(h, ann) == []
    with h.factory() as db:
        assert db.scalars(select(Weight).where(Weight.user_id == ann)).all() == []
        assert len(db.scalars(select(JournalNote).where(JournalNote.user_id == ann)).all()) == 1


def test_a_second_log_13_hours_later_joins_the_same_day(h: Harness) -> None:
    """The day's session is auto-closed after 12 h; the bot still logs into it (edit=True), and
    adds a new exercise to the finished session too."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    h.clock.advance(13 * 3600)  # 20:30 UTC, 22:30 in Vilnius: the same date
    h.tg.text(ANN, "bench 100x4\ndeadlift 140x5", GROUP)
    h.step()
    with h.factory() as db:
        days = db.scalars(select(Workout).where(Workout.user_id == ann)).all()
    assert len(days) == 1 and days[0].status == "finished"
    assert _sets(h, ann) == [(BENCH, 100.0, 5), (BENCH, 100.0, 4), ("deadlift", 140.0, 5)]


def test_a_program_day_exercise_takes_the_sets(h: Harness) -> None:
    """Monday is a training day of the example program: its exercises are pre-filled, and a
    logged lift of one of them fills that row, not a second one."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "journal: warm-up first")  # a journal note opens no session
    h.step()
    with h.factory() as db:
        assert db.scalars(select(Workout).where(Workout.user_id == ann)).all() == []
        from homehub_fitness.services import workouts

        ctx = h.runner.runtime.ctx_for(db, ann, today=TODAY, now=h.clock.now)
        program = workouts.active_program(ctx)
        assert program is not None
        day = workouts.scheduled_day(ctx, program, TODAY)
        assert day is not None
        planned = [s.exercise_id for s in workouts.day_slots(ctx, day)]
    xid = planned[0]
    h.tg.text(ANN, f"{xid.replace('-', ' ')} 3x10", GROUP)
    h.step()
    with h.factory() as db:
        rows = db.scalars(
            select(WorkoutExercise)
            .join(Workout, Workout.id == WorkoutExercise.workout_id)
            .where(Workout.user_id == ann)
        ).all()
    assert [r.exercise_id for r in rows] == planned  # no second row for it
    assert {x for x, _, _ in _sets(h, ann)} == {xid}


def test_unclear_word_asks_and_the_choice_is_remembered(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "press 50x5\njournal: " + NOTE)
    h.step()
    assert _sets(h, ann) == []
    buttons = h.tg.buttons(ANN_TG)
    assert len(buttons) == 4 and buttons[-1].endswith(":x")
    assert texts.esc(NOTE) not in _all_bodies(h)
    with h.factory() as db:  # the clear journal line is saved at once
        assert len(db.scalars(select(JournalNote).where(JournalNote.user_id == ann)).all()) == 1
    h.tg.press(ANN, buttons[1])  # the overhead press
    h.step()
    assert _sets(h, ann) == [("overhead-press", 50.0, 5)]
    with h.factory() as db:
        assert db.get(MemberAlias, (ann, "pres")) is not None
    h.tg.text(ANN, "press 52.5x5")  # her word now: no question
    h.step()
    assert _sets(h, ann)[-1] == ("overhead-press", 52.5, 5)


def test_update_handled_twice_changes_nothing(h: Harness) -> None:
    """Even when the saved offset is lost, the message's natural key stops a second log."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    posted = h.tg.text(ANN, "bench 100x5\n82.4 kg", GROUP)
    h.step()
    with h.factory() as db:
        group.put_state(db, "offset", posted["update_id"], h.clock.now())
        db.commit()
    h.tg.redeliver = [posted]
    h.tg.clear()
    again = Runner(h.runner.runtime, h.tg.client, h.clock, poll_timeout=0)
    h.runner.release()
    assert again.start(tries=1)
    h.tg.clear()
    assert again.cycle()
    assert _sets(h, ann) == [(BENCH, 100.0, 5)]
    assert h.tg.sent("sendMessage", GROUP_ID) == []
    assert h.count(BotAction) == 1


def test_forwarded_log_is_ignored(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "bench 100x5", GROUP, forward_origin={"type": "hidden_user", "date": 1})
    h.tg.text(ANN, "bench 100x5", via_bot={"id": 77, "is_bot": True, "first_name": "x"})
    h.step()
    assert _sets(h, ann) == [] and h.count(BotAction) == 0


def test_old_message_is_not_logged(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    old = h.tg.text(ANN, "bench 100x5", GROUP, ago=25 * 3600)
    h.step()
    h.tg.edit(old, "bench 105x5")  # an edit of it today is not a log either
    h.step()
    assert _sets(h, ann) == [] and h.count(BotAction) == 0


def test_button_pressed_by_someone_else(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    _member(h, BEN_TG, "Ben")
    posted = h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    row = _action(h, GROUP_ID, posted["message"]["message_id"])
    h.tg.press(BEN, f"undo:{row.id}", GROUP, message_id=row.reply_message_id or 0)
    h.tg.press(OWNER, f"undo:{row.id}", GROUP, message_id=row.reply_message_id or 0)
    h.step()
    assert h.tg.answers()[-2:] == [texts.NOT_YOURS, texts.NOT_YOURS]
    assert _sets(h, ann) == [(BENCH, 100.0, 5)]


# --- records -------------------------------------------------------------------------


def _baseline(h: Harness, who: dict[str, Any], text_: str = "bench 100x5") -> None:
    h.tg.text(who, text_, GROUP)
    h.step()
    h.clock.advance(24 * 3600)  # the next day: yesterday's session is auto-closed (history)


def test_pr_line_once_and_only_with_consent(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann", announce_prs=True)
    _member(h, BEN_TG, "Ben", announce_prs=False)
    h.tg.text(ANN, "bench 100x5", GROUP)  # the first session is a baseline: no record
    h.tg.text(BEN, "bench 100x5", GROUP)
    h.step()
    assert not any("PR!" in t for t in h.tg.texts())
    h.clock.advance(24 * 3600)
    h.tg.clear()
    h.tg.text(ANN, "bench 105x5", GROUP)
    h.tg.text(BEN, "bench 105x5", GROUP)
    h.step()
    ann_line, ben_line = h.tg.texts(GROUP_ID)
    assert "(PR!)" in ann_line and "heaviest yet" in ann_line
    assert "PR!" not in ben_line and "yet" not in ben_line  # Ben said no
    h.tg.text(BEN, "bench 107.5x5")  # in private the record always shows
    h.step()
    assert "(PR!)" in h.tg.texts(BEN_TG)[-1]
    h.tg.clear()
    h.tg.text(ANN, "bench 110x5", GROUP)  # heavier again today: announced once a day
    h.step()
    assert "PR!" not in h.tg.texts(GROUP_ID)[-1]
    with h.factory() as db:
        keys = sorted(db.scalars(select(BotPost.key).where(BotPost.key.like(f"pr:{ann}:%"))))
    day = (TODAY + timedelta(days=1)).isoformat()
    assert keys == [f"pr:{ann}:{BENCH}:e1rm:{day}", f"pr:{ann}:{BENCH}:weight:{day}"]
    with h.factory() as db:  # the chat's switch: off means no line for anyone
        chat = db.get(BotChat, GROUP_ID)
        assert chat is not None
        chat.announce_prs = False
        db.commit()
    h.clock.advance(24 * 3600)
    h.tg.text(ANN, "bench 115x5", GROUP)
    h.step()
    assert "PR!" not in h.tg.texts(GROUP_ID)[-1]


def test_second_equal_set_is_not_a_second_pr(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann", announce_prs=True)
    _baseline(h, ANN)
    h.tg.text(ANN, "bench 105x5, 105x5", GROUP)
    h.step()
    with h.factory() as db:
        sets = list(
            db.scalars(
                select(WorkoutSet)
                .join(WorkoutExercise, WorkoutExercise.id == WorkoutSet.workout_exercise_id)
                .join(Workout, Workout.id == WorkoutExercise.workout_id)
                .where(Workout.user_id == ann, Workout.status == "in_progress")
                .order_by(WorkoutSet.set_index)
            )
        )
    first, second = sets
    # The app's rule gives both sets the same kinds against history; only the first also beats
    # every other set of the session.
    assert logs._beats(sets, first, "e1rm") is False  # the equal second set is in the session now
    assert logs._beats(sets, second, "e1rm") is False
    assert logs._beats([first], first, "weight") is True
    line = h.tg.texts(GROUP_ID)[-1]
    assert line.count("PR!") == 1


def test_pr_matches_the_hub_finish_summary(h: Harness, client: TestClient, clock: Any) -> None:
    """The owner (Hub user 1, linked) logs in the group; the Hub finishes that session: the
    kinds announced are the kinds of the Hub's finish summary."""
    owner = setup_owner(h)
    with h.factory() as db:
        me = db.get(Member, owner)
        assert me is not None
        me.settings = dict(me.settings) | {"announce_prs": True}
        db.commit()
    _setup(h, owner)
    _baseline(h, OWNER)
    posted = h.tg.text(OWNER, "bench 105x5, 100x8\nsquat 100x5", GROUP)
    h.step()
    row = _action(h, GROUP_ID, posted["message"]["message_id"])
    announced = {x: set(k) for x, k in row.payload["prs"].items()}
    assert announced == {BENCH: {"e1rm", "weight", "reps"}}
    clock.set(TODAY + timedelta(days=1), 12)
    got = client.post(f"/api/fitness/workouts/{row.payload['workout']}/finish", json={})
    assert got.status_code == 200, got.text
    hub: dict[str, set[str]] = {}
    for pr in got.json()["summary"]["prs"]:
        hub.setdefault(pr["exercise_id"], set()).add(pr["kind"])
    assert hub == announced


# --- weight and journal -------------------------------------------------------


def test_weight_in_group_gets_only_a_reaction(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    posted = h.tg.text(ANN, "82.4 kg", GROUP)
    h.step()
    with h.factory() as db:
        kg = db.scalar(select(Weight.kg).where(Weight.user_id == ann, Weight.date == TODAY))
    assert kg == Decimal("82.40")
    assert h.tg.sent("sendMessage", GROUP_ID) == []
    reaction = h.tg.sent("setMessageReaction", GROUP_ID)
    assert reaction == [
        {"chat_id": GROUP_ID, "message_id": posted["message"]["message_id"],
         "reaction": [{"type": "emoji", "emoji": "👍"}]}
    ]  # fmt: skip
    assert "82" not in " ".join(h.tg.texts(GROUP_ID))
    private = h.tg.texts(ANN_TG)  # the details and Undo, in private only
    assert len(private) == 1 and private[0].startswith("Logged 82.4 kg")


def test_weight_undo_restores_the_previous_value(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, ann, today=TODAY, now=h.clock.now)
        progress.put_weight(ctx, TODAY, 83.0)
    h.tg.text(ANN, "82.4 kg")
    h.step()
    assert h.tg.texts(ANN_TG)[-1].startswith("Logged 82.4 kg · trend")
    data = h.tg.buttons(ANN_TG)[0]
    h.tg.press(ANN, data)
    h.step()
    with h.factory() as db:
        kg = db.scalar(select(Weight.kg).where(Weight.user_id == ann, Weight.date == TODAY))
    assert kg == Decimal("83.00")
    h.clock.advance(24 * 3600)  # a day with no weigh-in before: Undo removes it
    h.tg.text(ANN, "weight 81,9")
    h.step()
    h.tg.text(ANN, "/undo")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.UNDONE
    with h.factory() as db:
        left = db.execute(select(Weight.date, Weight.kg).where(Weight.user_id == ann)).all()
    assert left == [(TODAY, Decimal("83.00"))]


def test_journal_is_never_echoed(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    group_note = h.tg.text(ANN, "journal: " + NOTE, GROUP)
    h.tg.text(ANN, "j " + NOTE + " (private)")
    h.step()
    assert h.tg.sent("sendMessage", GROUP_ID) == []
    assert (
        h.tg.sent("setMessageReaction", GROUP_ID)[0]["message_id"]
        == (group_note["message"]["message_id"])
    )
    assert h.tg.texts(ANN_TG) == [texts.JOURNAL_SAVED]
    assert NOTE not in _all_bodies(h)
    h.tg.text(ANN, "/journal")  # read back: in private, protected
    h.step()
    shown = h.tg.sent("sendMessage", ANN_TG)[-1]
    assert NOTE in shown["text"] and shown["protect_content"] is True
    with h.factory() as db:
        notes = db.scalars(select(JournalNote).where(JournalNote.user_id == ann)).all()
    assert len(notes) == 2 and all(NOTE.encode() not in n.body for n in notes)


def test_database_holds_no_readable_journal(h: Harness, factory: Any) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "journal: " + NOTE)
    h.step()
    engine = factory.kw["bind"]
    folder = Path(str(engine.url.database)).parent
    engine.dispose()  # every page on disk, the WAL too
    raw = b"".join(p.read_bytes() for p in sorted(folder.glob("test.db*")))
    assert NOTE.encode() not in raw and b"left knee" not in raw
    with h.factory() as db:
        note = db.scalar(select(JournalNote).where(JournalNote.user_id == ann))
        assert note is not None and note.body.startswith(b"HFB\x01")
        ctx = h.runner.runtime.ctx_for(db, ann, today=TODAY)
        assert journal.text_of(ctx, note) == NOTE


def test_blob_of_one_member_does_not_open_for_another(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    ben = _member(h, BEN_TG, "Ben", setup=False)
    h.tg.text(ANN, "journal: " + NOTE)
    h.step()
    with h.factory() as db:
        note = db.scalar(select(JournalNote).where(JournalNote.user_id == ann))
        assert note is not None
        stolen = JournalNote(
            user_id=ben, date=TODAY, body=note.body, key_id=note.key_id,
            source_chat_id=1, source_message_id=1,
        )  # fmt: skip
        db.add(stolen)
        db.commit()
        ctx = h.runner.runtime.ctx_for(db, ben, today=TODAY)
        assert journal.text_of(ctx, stolen) is None
    h.tg.text(BEN, "/journal")
    h.step()
    assert texts.NOT_OPENED in h.tg.texts(BEN_TG)[-1]
    assert NOTE not in " ".join(h.tg.texts(BEN_TG))


def test_export_opens_the_journal_for_its_owner(h: Harness) -> None:
    setup_owner(h)
    _member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "journal: " + NOTE)
    h.tg.text(ANN, "/export")
    h.step()
    doc = next(c for c in h.tg.calls if c.method == "sendDocument")
    import json

    tables = json.loads(doc.files["document"])["tables"]
    assert [r["body"] for r in tables["fitness_journal"]] == [NOTE]


def test_no_log_line_holds_a_number_a_note_or_a_name(
    h: Harness, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)
    setup_owner(h)
    zeb = user(ANN_TG, "Zebulonia", "zeb_user")
    _member(h, ANN_TG, "Zebulonia")
    audits = h.count(Audit)
    posted = h.tg.text(zeb, "bench 117.5x5\n82.4 kg\njournal: " + NOTE, GROUP)
    h.tg.photo(zeb, b"synthetic photo bytes", caption="progress: secret caption")
    h.step()
    h.tg.edit(posted, "bench 118.5x3")
    h.step()

    def boom(*args: object, **kwargs: object) -> None:
        raise ValueError(f"broke on {NOTE} 82.4 Zebulonia")

    monkeypatch.setattr(logs, "apply", boom)
    h.tg.text(zeb, "squat 141x5", GROUP)
    h.step()
    assert texts.FAILED in h.tg.texts(GROUP_ID)
    logged = caplog.text
    assert "ValueError" in logged
    for needle in ("Zebulonia", "zeb_user", "117.5", "118.5", "141", "82.4", "knee", "secret"):
        assert needle not in logged, needle
    assert h.count(Audit) == audits  # logging writes no audit row at all


# --- the weekly summary --------------------------------------------------------------


def _week(h: Harness) -> None:
    """Ann 2 sessions (one with records), Ben 1, Cat 1 but not in the summary; weights too."""
    setup_owner(h)
    _member(h, ANN_TG, "Ann", weekly_summary=True)
    _member(h, BEN_TG, "Ben", weekly_summary=True)
    _member(h, CAT_TG, "Cat", weekly_summary=False)
    for who in (ANN, BEN, CAT):
        h.tg.text(who, "bench 100x5\n82.4 kg", GROUP)
    h.step()
    h.clock.advance(2 * 24 * 3600)  # Wednesday
    h.tg.text(ANN, "bench 105x5\nsquat 100x5", GROUP)
    h.step()


def _to_sunday_evening(h: Harness, hour_utc: int = 18) -> None:
    now = h.clock.now()
    sunday = now.date() + timedelta(days=6 - now.weekday())
    target = now.replace(year=sunday.year, month=sunday.month, day=sunday.day, hour=hour_utc)
    h.clock.advance((target - now).total_seconds())


def test_weekly_summary_only_opted_in_never_weight(h: Harness) -> None:
    _week(h)
    _to_sunday_evening(h, hour_utc=17)  # 19:00 in Vilnius: not yet
    h.tg.clear()
    h.step()
    assert h.tg.texts(GROUP_ID) == []
    h.clock.advance(3600)  # 20:00 in Vilnius
    h.step()
    (summary,) = h.tg.texts(GROUP_ID)
    assert summary == "<b>This week</b>\nAnn: 2 sessions, 2 PRs\nBen: 1 session, 0 PRs"
    assert "Cat" not in summary and "82" not in summary and "kg" not in summary


def test_weekly_summary_needs_two_members(h: Harness) -> None:
    setup_owner(h)
    _member(h, ANN_TG, "Ann", weekly_summary=True)
    h.tg.text(ANN, "bench 100x5", GROUP)
    h.step()
    _to_sunday_evening(h)
    h.tg.clear()
    h.step(2)
    assert h.tg.texts(GROUP_ID) == []


def test_weekly_summary_posts_once(h: Harness) -> None:
    _week(h)
    _to_sunday_evening(h)
    h.tg.clear()
    h.step(3)
    again = Runner(h.runner.runtime, h.tg.client, h.clock, poll_timeout=0)  # a restart
    h.runner.release()
    assert again.start(tries=1)
    assert again.cycle() and again.cycle()
    summaries = [t for t in h.tg.texts(GROUP_ID) if t.startswith("<b>This week</b>")]
    assert len(summaries) == 1
    with h.factory() as db:
        assert db.get(BotPost, f"weekly:{GROUP_ID}:2026-W49") is not None
