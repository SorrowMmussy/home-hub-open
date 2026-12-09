"""Regressions of previews and swaps (P1 to P5). Each test failed before its fix.

Synthetic people; Telegram is the fake one. Helpers come from the other tests.
"""

from datetime import date, datetime

from hypothesis import given, settings
from hypothesis import strategies as st

from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import preview as preview_handler
from homehub_fitness.models import ExerciseSwap
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import profile as profile_svc
from homehub_fitness.services import workouts
from homehub_fitness.services.common import require_profile
from tests.bot.fake import ANN_TG, Harness, setup_owner
from tests.bot.test_preview import TUE_18, at, member, rows, sent_preview, summaries
from tests.bot.test_swaps import (
    ANN,
    BENCH,
    HOUR,
    MACHINE,
    _member,
    offer,
    press,
    program,
    say,
    slot_id,
)
from tests.bot.test_swaps import rows as swap_rows
from tests.conftest import EXAMPLE

INCLINE = "incline-dumbbell-press"


# --- P1: Undo never leaves a chain or a cycle -------------------------------------------------


def test_undo_never_leaves_a_cycle(h: Harness) -> None:
    """An options message stays 72 h; picking from an older one, then Undo, put back a row the
    swap had deleted: bench → machine next to machine → bench, and a new program dropped both."""
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    incline, bench = slot_id(p, INCLINE), slot_id(p, BENCH)
    o1, m1 = offer(h, ANN, incline)  # left open
    o2, m2 = offer(h, ANN, bench)
    press(h, ANN, f"swp:{o2.id}:{o2.payload['options'].index(MACHINE)}", message_id=m2)
    press(h, ANN, f"swp:{o1.id}:{o1.payload['options'].index(BENCH)}", message_id=m1)
    o3, m3 = offer(h, ANN, bench)  # the slot now holds the machine press
    press(h, ANN, f"swp:{o3.id}:{o3.payload['options'].index(BENCH)}", message_id=m3)
    press(h, ANN, f"swu:{o1.id}", message_id=m1)  # take incline → bench back
    got = swap_rows(h, ann)
    assert not set(got.values()) & set(got), got
    assert got == {MACHINE: BENCH}  # her last word: the bench press, not the machine


@settings(max_examples=200, deadline=None)
@given(
    st.lists(
        st.tuples(st.sampled_from("abcdef"), st.sampled_from("abcdef"), st.integers(0, 50)),
        max_size=10,
    )
)
def test_settled_swaps_are_one_step_long(edges: list[tuple[str, str, int]]) -> None:
    """Whatever rows an Undo leaves, :func:`workouts.settle_swaps` keeps them one step long:
    no exercise is both swapped away and a replacement; the newest row of each always stays."""
    from types import SimpleNamespace

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine("sqlite://")
    ExerciseSwap.__table__.create(engine)  # type: ignore[attr-defined]
    with Session(engine) as db:
        seen: set[str] = set()
        for old, new, minute in edges:
            if old == new or old in seen:
                continue
            seen.add(old)
            at = datetime(2026, 11, 30, 8, minute)
            db.add(ExerciseSwap(user_id=1, exercise_id=old, replacement_id=new, created_at=at))
        db.flush()
        workouts.settle_swaps(SimpleNamespace(db=db, user_id=1))  # type: ignore[arg-type]
        left = {r.exercise_id: r.replacement_id for r in db.query(ExerciseSwap)}
    assert not set(left) & set(left.values()), left
    assert all(k != v for k, v in left.items())


# --- P2: Undo lives 24 h from the swap, whatever the age of the options message -------------


def test_undo_counts_24_hours_from_the_swap(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    row, mid = offer(h, ANN, slot_id(program(h, ann), BENCH))
    h.clock.advance(60 * HOUR)
    press(h, ANN, f"swp:{row.id}:0", message_id=mid, ago=60 * HOUR)
    h.clock.advance(13 * HOUR)
    press(h, ANN, f"swu:{row.id}", message_id=mid, ago=73 * HOUR)
    assert h.tg.answers()[-1] == texts.DONE
    assert swap_rows(h, ann) == {}


# --- P3: one member's repeated [How to do them] does not hold the bot ------------------------


def test_how_to_do_them_once_in_five_minutes(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    row, summary = sent_preview(h, ann, ANN_TG)
    h.tg.clear()
    for _ in range(14):
        h.tg.press(ANN, f"pv:how:{row.id}", message_id=summary)
    h.step()
    sent = len(h.tg.sent("sendPhoto", ANN_TG)) + len(h.tg.sent("sendMessage", ANN_TG))
    assert 0 < sent <= 8  # one session's cards, not fourteen times over
    assert texts.SENT_A_MOMENT_AGO in h.tg.answers()
    h.clock.advance(preview_handler.HOW_EVERY)
    h.tg.press(ANN, f"pv:how:{row.id}", message_id=summary)
    h.step()
    again = len(h.tg.sent("sendPhoto", ANN_TG)) + len(h.tg.sent("sendMessage", ANN_TG))
    assert again == 2 * sent


# --- P4: a "show it now" that did not go says so ---------------------------------------------


def test_a_failed_show_it_now_says_so(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann")
    at(h, datetime(2026, 12, 1, 13, 0))  # Tuesday 15:00: tomorrow is Lower A
    h.tg.fail("sendMessage", 500)
    say(h, ANN, "/tomorrow now")
    assert h.tg.texts(ANN_TG)[-1] == texts.FAILED


# --- P5: the preview names the level the session was built for -------------------------------


def test_the_preview_names_the_programs_level(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    with h.factory() as db:  # /level: Advanced, without a new program
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        answers = EXAMPLE | {"experience": "experienced"}
        profile_svc.update(ctx, ProfileIn(**answers))
        assert require_profile(ctx).experience == "experienced"
        level = workouts.get_program(ctx)["program"]["experience_label"]
    at(h, TUE_18)
    h.step()
    (body,) = summaries(h, ANN_TG)
    header = body["text"].split("\n")[1]
    assert header.endswith(level) and "Advanced" not in header
    assert [r.for_date for r in rows(h, ann)] == [date(2026, 12, 2)]


# --- held, now with a test: an options message replayed after its Undo does nothing ----------


def test_a_pick_replayed_after_its_undo_does_nothing(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    row, mid = offer(h, ANN, slot_id(program(h, ann), BENCH))
    press(h, ANN, f"swp:{row.id}:0", message_id=mid)
    press(h, ANN, f"swu:{row.id}", message_id=mid)
    before = (swap_rows(h, ann), program(h, ann))
    press(h, ANN, f"swp:{row.id}:0", message_id=mid)
    press(h, ANN, f"swu:{row.id}", message_id=mid)
    assert h.tg.answers()[-2:] == [texts.EXPIRED_BUTTON, texts.EXPIRED_BUTTON]
    assert (swap_rows(h, ann), program(h, ann)) == before
