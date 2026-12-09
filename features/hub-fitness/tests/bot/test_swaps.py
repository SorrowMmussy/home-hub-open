"""The bot's swaps and level.

Synthetic people only; Telegram is the fake one and the socket guard stays on. Ann and Ben each
have the example profile: Upper A (Mon) starts with the barbell bench press.
"""

import json
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import BUTTONS, swaps
from homehub_fitness.models import Audit, BotAction, ExerciseSwap, Profile
from homehub_fitness.schemas import ProfileIn, SlotPatchIn
from homehub_fitness.services import profile, workouts
from homehub_fitness.services.common import require_profile
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    EVE_TG,
    GROUP,
    GROUP_ID,
    Harness,
    add_member,
    private,
    setup_owner,
    user,
)
from tests.conftest import EXAMPLE

ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
EVE = user(EVE_TG, "Eve")
BENCH, DB_BENCH, MACHINE = "bench-press", "dumbbell-bench-press", "machine-chest-press"
HOUR = 3600.0


def _member(h: Harness, tg: int, name: str, *, setup: bool = True, **answers: Any) -> int:
    member_id = add_member(h, tg, name, "active")
    if setup:
        with h.factory() as db:
            ctx = h.runner.runtime.ctx_for(
                db, member_id, today=h.runner.bot.today(), now=h.clock.now
            )
            profile.setup(ctx, ProfileIn(**(EXAMPLE | answers)))
    return member_id


def program(h: Harness, member_id: int) -> dict[str, Any]:
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        out: dict[str, Any] = workouts.get_program(ctx)["program"]
        return out


def names(p: dict[str, Any]) -> dict[str, list[str]]:
    return {d["name"]: [s["exercise_id"] for s in d["slots"]] for d in p["days"]}


def slot_id(p: dict[str, Any], exercise_id: str) -> int:
    return next(
        int(s["id"]) for d in p["days"] for s in d["slots"] if s["exercise_id"] == exercise_id
    )


def rows(h: Harness, member_id: int) -> dict[str, str]:
    with h.factory() as db:
        found = db.scalars(select(ExerciseSwap).where(ExerciseSwap.user_id == member_id)).all()
        return {r.exercise_id: r.replacement_id for r in found}


def actions(h: Harness, member_id: int) -> list[BotAction]:
    with h.factory() as db:
        return list(
            db.scalars(
                select(BotAction).where(BotAction.user_id == member_id).order_by(BotAction.id)
            ).all()
        )


def say(h: Harness, who: dict[str, Any], text: str, chat: dict[str, Any] | None = None) -> None:
    h.clock.advance(4)
    h.tg.text(who, text, chat)
    h.step()


def press(h: Harness, who: dict[str, Any], data: str, **kw: Any) -> None:
    h.clock.advance(4)
    h.tg.press(who, data, **kw)
    h.step()


def last(h: Harness, chat_id: int) -> dict[str, Any]:
    """The last message the bot sent or edited in that chat (its body)."""
    sent = [
        c.body
        for c in h.tg.calls
        if c.method in ("sendMessage", "editMessageText") and int(c.body["chat_id"]) == chat_id
    ]
    return sent[-1]


def button_labels(body: dict[str, Any]) -> list[str]:
    markup = body.get("reply_markup") or {"inline_keyboard": []}
    if isinstance(markup, str):
        markup = json.loads(markup)
    return [b["text"] for row in markup["inline_keyboard"] for b in row]


def offer(h: Harness, who: dict[str, Any], slot: int, **kw: Any) -> tuple[BotAction, int]:
    """Press [exercise] (``sw:<slot>``): the action row of the options and their message id."""
    before = {a.id for a in actions(h, h.member(who["id"]).id)}  # type: ignore[union-attr]
    press(h, who, f"sw:{slot}", **kw)
    new = [a for a in actions(h, h.member(who["id"]).id) if a.id not in before]  # type: ignore[union-attr]
    assert len(new) == 1, h.tg.answers()
    return new[0], new[0].message_id


# --- /swap -------------------------------------------------------------------------------------


def test_bot_swap_in_three_taps(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    say(h, ANN, "/swap")
    body = last(h, ANN_TG)
    assert body["text"] == texts.SWAP_WHICH_DAY
    assert h.tg.buttons(ANN_TG) == [f"swd:{d['id']}" for d in p["days"]]
    assert button_labels(body)[0] == "Mon · Upper A"
    asked = h.tg.sent("sendMessage", ANN_TG)[-1]

    # Tap 1: the day. The same message now lists its exercises.
    upper_a = p["days"][0]
    h.tg.clear()
    press(h, ANN, f"swd:{upper_a['id']}", message_id=5001)
    body = last(h, ANN_TG)
    assert h.tg.calls[-1].method == "editMessageText" and body["message_id"] == 5001
    assert h.tg.buttons(ANN_TG) == [f"sw:{s['id']}" for s in upper_a["slots"]] + ["swd:all"]
    assert button_labels(body)[0] == "Barbell bench press"

    # Tap 2: the exercise. The options come as a new message with a row keyed on its own id.
    bench = slot_id(p, BENCH)
    h.tg.clear()
    row, message_id = offer(h, ANN, bench, message_id=5001)
    body = last(h, ANN_TG)
    assert [c.method for c in h.tg.calls if c.method != "getUpdates"] == [
        "sendMessage",
        "answerCallbackQuery",
    ]
    assert (row.kind, row.chat_id, row.message_id) == (swaps.SWAP_ASK, ANN_TG, h.tg.next_message)
    assert row.payload["slot_id"] == bench
    assert row.payload["options"][:3] == [DB_BENCH, MACHINE, "push-up"]
    assert body["text"].startswith("<b>Swap barbell bench press</b> (Upper A) for:")
    assert "Same movement: dumbbell bench press, machine chest press" in body["text"]
    assert "a new program keeps your choice" in body["text"]
    data = h.tg.buttons(ANN_TG)
    assert data == [f"swp:{row.id}:{n}" for n in range(len(row.payload["options"]))] + [
        f"swp:{row.id}:x"
    ]
    assert button_labels(body)[0] == "Dumbbell bench press" and button_labels(body)[-1] == "Keep it"
    assert rows(h, ann) == {} and names(program(h, ann)) == names(p)  # nothing changed yet

    # Tap 3: the option. Swapped from now on; the options message becomes the confirmation.
    h.tg.clear()
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id)
    body = last(h, ANN_TG)
    assert h.tg.calls[-1].method == "editMessageText" and body["message_id"] == message_id
    assert body["text"] == "Swapped barbell bench press → dumbbell bench press, from now on."
    assert h.tg.buttons(ANN_TG) == [f"swu:{row.id}"]
    assert h.tg.answers() == [texts.DONE]
    assert rows(h, ann) == {BENCH: DB_BENCH}
    assert names(program(h, ann))["Upper A"][0] == DB_BENCH
    done = actions(h, ann)[-1]
    assert done.id == row.id and done.kind == swaps.SWAP and done.undone_at is None
    with h.factory() as db:
        audit = db.scalars(select(Audit).where(Audit.action == "swap")).all()
        assert [(a.actor_id, a.subject_id, a.detail) for a in audit] == [(ann, ann, None)]
    assert asked["text"] == texts.SWAP_WHICH_DAY  # three taps after the command, no typing

    # A new program keeps the choice (through the bot).
    say(h, ANN, "/program new")
    fresh = names(program(h, ann))
    assert fresh["Upper A"][0] == DB_BENCH and all(BENCH not in day for day in fresh.values())


def test_swap_needs_a_private_chat_a_profile_and_a_program(h: Harness) -> None:
    setup_owner(h)
    _member(h, ANN_TG, "Ann")
    _member(h, BEN_TG, "Ben", setup=False)
    say(h, ANN, "/swap", GROUP)
    assert h.tg.texts(GROUP_ID)[-1] == texts.PRIVATE_ONLY
    for command in ("/swap", "/swaps", "/level"):
        say(h, BEN, command)
        expected = texts.NO_SWAPS if command == "/swaps" else texts.NEED_SETUP
        assert h.tg.texts(BEN_TG)[-1] == expected
    press(h, BEN, "sw:1")
    press(h, BEN, "swd:1")
    assert h.tg.answers()[-2:] == [texts.NEED_SETUP, texts.NEED_SETUP]


def test_keep_it_and_back_to_the_days(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    press(h, ANN, "swd:all", message_id=5001)
    assert last(h, ANN_TG)["text"] == texts.SWAP_WHICH_DAY
    press(h, ANN, "swd:999999", message_id=5001)  # a day of no program of hers
    assert h.tg.answers()[-1] == texts.SWAP_GONE
    row, message_id = offer(h, ANN, slot_id(p, BENCH))
    press(h, ANN, f"swp:{row.id}:x", message_id=message_id)
    assert last(h, ANN_TG)["text"] == texts.SWAP_KEPT
    assert rows(h, ann) == {} and names(program(h, ann)) == names(p)
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id)  # the offer is closed
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and rows(h, ann) == {}
    press(h, ANN, f"swp:{row.id}:99", message_id=message_id)
    press(h, ANN, "swp:abc:0", message_id=message_id)
    assert h.tg.answers()[-2:] == [texts.EXPIRED_BUTTON, texts.EXPIRED_BUTTON]


def test_nothing_to_offer_is_said(h: Harness) -> None:
    """A beginner with no equipment: the bench dip has no other exercise of its kind."""
    setup_owner(h)
    ben = _member(
        h, BEN_TG, "Ben", equipment=["bodyweight"], experience="new", training_days=2,
        training_weekdays=[1, 4],
    )  # fmt: skip
    press(h, BEN, f"sw:{slot_id(program(h, ben), 'bench-dip')}")
    assert h.tg.answers()[-1] == texts.SWAP_NONE
    assert actions(h, ben) == [] and h.tg.sent("sendMessage", BEN_TG) == []


def test_a_kept_slot_is_said(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    upper_b = next(d for d in p["days"] if d["name"] == "Upper B")
    with h.factory() as db:  # the editor put a second bench press into Upper B
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        raise_slot = next(s for s in upper_b["slots"] if s["exercise_id"] == "lateral-raise")
        workouts.patch_slot(
            ctx, require_profile(ctx), raise_slot["id"], SlotPatchIn(exercise_id=BENCH)
        )
    row, message_id = offer(h, ANN, slot_id(p, BENCH))
    n = row.payload["options"].index("incline-dumbbell-press")
    press(h, ANN, f"swp:{row.id}:{n}", message_id=message_id)
    text = last(h, ANN_TG)["text"]
    assert text.startswith("Swapped barbell bench press → incline dumbbell press, from now on.")
    assert "Barbell bench press stays in Upper B: incline dumbbell press is already there." in text
    after = names(program(h, ann))
    assert BENCH in after["Upper B"] and after["Upper A"][0] == "incline-dumbbell-press"


# --- Undo --------------------------------------------------------------------------------------


def test_bot_undo_puts_the_program_and_the_rows_back(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    row, message_id = offer(h, ANN, slot_id(p, BENCH))
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id)
    assert rows(h, ann) == {BENCH: DB_BENCH}
    h.clock.advance(23 * HOUR)
    h.tg.clear()
    press(h, ANN, f"swu:{row.id}", message_id=message_id, ago=23 * HOUR)
    assert last(h, ANN_TG)["text"] == "Undone: barbell bench press is back in your program."
    assert h.tg.buttons(ANN_TG) == [] and h.tg.answers() == [texts.DONE]
    assert rows(h, ann) == {} and program(h, ann) == p
    assert actions(h, ann)[-1].undone_at is not None
    press(h, ANN, f"swu:{row.id}", message_id=message_id, ago=23 * HOUR)  # once only
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON


def test_undo_is_refused_after_24_hours_and_after_a_new_program(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    row, message_id = offer(h, ANN, slot_id(p, BENCH))
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id)
    h.clock.advance(25 * HOUR)
    press(h, ANN, f"swu:{row.id}", message_id=message_id, ago=25 * HOUR)
    assert h.tg.answers()[-1] == texts.SWAP_UNDO_LATE
    assert rows(h, ann) == {BENCH: DB_BENCH}

    # A fresh swap, then a new program: the snapshot is of another program.
    p = program(h, ann)
    row, message_id = offer(h, ANN, slot_id(p, DB_BENCH))
    n = row.payload["options"].index(MACHINE)
    press(h, ANN, f"swp:{row.id}:{n}", message_id=message_id)
    assert rows(h, ann) == {BENCH: MACHINE, DB_BENCH: MACHINE}
    say(h, ANN, "/program new")
    press(h, ANN, f"swu:{row.id}", message_id=message_id)
    assert h.tg.answers()[-1] == texts.CHANGED_SINCE
    assert rows(h, ann) == {BENCH: MACHINE, DB_BENCH: MACHINE}
    assert actions(h, ann)[-2].undone_at is None  # still not undone ([-1] is the new program)


# --- other people's buttons and links ----------------------------------------------------------


def test_swap_button_of_another_member_does_nothing(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    ben = _member(h, BEN_TG, "Ben")
    p_ann, p_ben = program(h, ann), program(h, ben)
    row, message_id = offer(h, ANN, slot_id(p_ann, BENCH))
    h.tg.clear()
    # Ben presses Ann's option button (a forwarded message, a crafted press): not his.
    press(h, BEN, f"swp:{row.id}:0", message_id=message_id)
    press(h, BEN, f"swp:{row.id}:0", chat=private(ANN_TG), message_id=message_id)
    assert h.tg.answers() == [texts.NOT_YOURS, texts.NOT_YOURS]
    # Ben asks for the options of Ann's slot: nothing of hers is shown, nothing is written.
    press(h, BEN, f"sw:{slot_id(p_ann, BENCH)}")
    assert h.tg.answers()[-1] == texts.SWAP_GONE
    assert h.tg.sent("sendMessage") == [] and actions(h, ben) == []
    press(h, BEN, f"swd:{p_ann['days'][0]['id']}")
    assert h.tg.answers()[-1] == texts.SWAP_GONE
    assert rows(h, ann) == {} and rows(h, ben) == {}
    assert names(program(h, ann)) == names(p_ann) and names(program(h, ben)) == names(p_ben)

    # After Ann's swap, Ben cannot undo it or forget it either.
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id)
    press(h, BEN, f"swu:{row.id}", message_id=message_id)
    assert h.tg.answers()[-1] == texts.NOT_YOURS
    press(h, BEN, f"swf:{BENCH}")
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    assert rows(h, ann) == {BENCH: DB_BENCH}
    # In the group nobody swaps: the buttons are private.
    press(h, ANN, f"sw:{slot_id(p_ann, BENCH)}", chat=GROUP)
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON


def test_start_sw_works_only_for_the_slots_owner(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    ben = _member(h, BEN_TG, "Ben")
    add_member(h, EVE_TG, "Eve", "pending")
    p = program(h, ann)
    bench = slot_id(p, BENCH)
    # The owner of the slot taps the mail's link: the same options as the button gives.
    say(h, ANN, f"/start sw_{bench}")
    body = last(h, ANN_TG)
    assert body["text"].startswith("<b>Swap barbell bench press</b> (Upper A) for:")
    row = actions(h, ann)[-1]
    assert (row.kind, row.payload["slot_id"]) == (swaps.SWAP_ASK, bench)
    assert row.message_id == h.tg.next_message  # keyed on the options message, not on /start
    # Anyone else with the same link (a forwarded mail) gets nothing of hers and changes nothing.
    h.tg.clear()
    say(h, BEN, f"/start sw_{bench}")
    assert h.tg.texts(BEN_TG) == [texts.SWAP_GONE]
    assert actions(h, ben) == [] and rows(h, ann) == {} and rows(h, ben) == {}
    say(h, EVE, f"/start sw_{bench}")  # not approved yet: the usual answer
    assert h.tg.texts(EVE_TG) == [texts.WAITING]
    stranger = user(7777, "Zed")
    say(h, stranger, f"/start sw_{bench}")  # not a member: the join path, no options
    assert h.tg.texts(7777) == [texts.NOT_IN_GROUP]
    for junk in ("sw_", "sw_abc", "sw_-5", "sw_99999999999999999999"):
        say(h, ANN, f"/start {junk}")
        assert h.tg.texts(ANN_TG)[-1] == texts.SWAP_GONE
    say(h, ANN, "/start")
    assert h.tg.texts(ANN_TG)[-1] == texts.ALREADY_MEMBER  # plain /start is what it was
    # Ann takes her option; Ben's program never moved.
    press(h, ANN, f"swp:{row.id}:0", message_id=row.message_id)
    assert rows(h, ann) == {BENCH: DB_BENCH} and names(program(h, ben))["Upper A"][0] == BENCH


def test_two_swaps_from_one_message_both_work(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    summary = 7001  # one message (a day's exercise list, later a preview) with two buttons
    first, m1 = offer(h, ANN, slot_id(p, BENCH), message_id=summary)
    second, m2 = offer(h, ANN, slot_id(p, "barbell-curl"), message_id=summary)
    assert first.id != second.id and m1 != m2  # two rows, each keyed on its own message
    assert {(a.chat_id, a.message_id) for a in actions(h, ann)} == {(ANN_TG, m1), (ANN_TG, m2)}
    press(h, ANN, f"swp:{second.id}:0", message_id=m2)
    press(h, ANN, f"swp:{first.id}:0", message_id=m1)
    assert rows(h, ann) == {BENCH: DB_BENCH, "barbell-curl": second.payload["options"][0]}
    upper_a = names(program(h, ann))["Upper A"]
    assert upper_a[0] == DB_BENCH and second.payload["options"][0] in upper_a
    # Each has its own Undo.
    press(h, ANN, f"swu:{first.id}", message_id=m1)
    assert rows(h, ann) == {"barbell-curl": second.payload["options"][0]}
    press(h, ANN, f"swu:{second.id}", message_id=m2)
    assert rows(h, ann) == {} and program(h, ann) == p
    # The same exercise asked twice: two messages, and the second pick finds the slot changed.
    a, ma = offer(h, ANN, slot_id(p, BENCH), message_id=summary)
    b, mb = offer(h, ANN, slot_id(p, BENCH), message_id=summary)
    press(h, ANN, f"swp:{a.id}:0", message_id=ma)
    press(h, ANN, f"swp:{b.id}:0", message_id=mb)  # dumbbell press for itself: refused
    assert h.tg.answers()[-1] == texts.SWAP_GONE
    assert rows(h, ann) == {BENCH: DB_BENCH}


def test_swap_buttons_work_for_72_hours(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    bench = slot_id(p, BENCH)
    assert {v for v, b in BUTTONS.items() if b.max_age == timedelta(hours=72)} == {
        "sw",
        "swp",
        "pv",  # a preview's own buttons
        "phow",  # [How to do them] under a /program day (as pv)
        "hw",  # the how-to picker, the cards and a plan's exercise buttons (as pv)
    }
    assert BUTTONS["swu"].max_age == timedelta(hours=72 + 24)  # Undo: 24 h past that
    # [Swap] under a message sent 71 hours ago (a preview from the evening before, and more).
    row, message_id = offer(h, ANN, bench, message_id=7001, ago=71 * HOUR)
    h.clock.advance(70 * HOUR)
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id, ago=70 * HOUR)
    assert rows(h, ann) == {BENCH: DB_BENCH}
    h.clock.advance(1 * HOUR)
    press(h, ANN, f"swu:{row.id}", message_id=message_id, ago=71 * HOUR)  # 1 h after the swap
    assert rows(h, ann) == {} and h.tg.answers()[-1] == texts.DONE
    # Past 72 hours every one of them has expired.
    h.tg.clear()
    press(h, ANN, f"sw:{bench}", message_id=7001, ago=73 * HOUR)
    assert h.tg.answers() == [texts.EXPIRED_BUTTON] and h.tg.sent("sendMessage") == []
    row, message_id = offer(h, ANN, bench)
    h.clock.advance(73 * HOUR)
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id, ago=73 * HOUR)
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and rows(h, ann) == {}
    # The action row has its own 72 hours, whatever date the pressed message claims.
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id, ago=0)
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and rows(h, ann) == {}
    # Other buttons keep their 24 hours.
    press(h, ANN, "swd:all", message_id=7001, ago=25 * HOUR)
    press(h, ANN, "lvl:new", message_id=7001, ago=25 * HOUR)
    assert h.tg.answers()[-2:] == [texts.EXPIRED_BUTTON, texts.EXPIRED_BUTTON]


def test_a_failed_send_leaves_no_row(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    h.tg.fail("sendMessage", 500)
    press(h, ANN, f"sw:{slot_id(p, BENCH)}")
    assert h.tg.answers()[-1] == texts.FAILED and actions(h, ann) == []
    row, _ = offer(h, ANN, slot_id(p, BENCH))  # the next try works
    assert row.message_id > 0


# --- /swaps ------------------------------------------------------------------------------------


def test_swaps_lists_what_is_remembered_and_forgets(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    say(h, ANN, "/swaps")
    assert h.tg.texts(ANN_TG)[-1] == texts.NO_SWAPS
    row, message_id = offer(h, ANN, slot_id(p, BENCH))
    press(h, ANN, f"swp:{row.id}:0", message_id=message_id)
    say(h, ANN, "/swaps")
    body = last(h, ANN_TG)
    assert body["text"] == (
        "<b>Remembered swaps</b>\nA new program keeps these.\n"
        "• Barbell bench press → dumbbell bench press"
    )
    assert h.tg.buttons(ANN_TG) == [f"swf:{BENCH}"]
    assert button_labels(body) == ["Forget barbell bench press"]
    # The options of that slot say what is hidden and where to bring it back.
    offer(h, ANN, slot_id(program(h, ann), DB_BENCH))
    assert "you swapped them away: barbell bench press (/swaps)" in last(h, ANN_TG)["text"]
    h.tg.clear()
    press(h, ANN, f"swf:{BENCH}", message_id=8001)
    assert last(h, ANN_TG)["text"] == texts.NO_SWAPS
    assert h.tg.answers() == [texts.swap_forgotten("Barbell bench press")]
    assert rows(h, ann) == {}
    assert names(program(h, ann))["Upper A"][0] == DB_BENCH  # the program stays as it is
    press(h, ANN, f"swf:{BENCH}", message_id=8001)
    press(h, ANN, "swf:no-such-exercise", message_id=8001)
    assert h.tg.answers()[-2:] == [texts.EXPIRED_BUTTON, texts.EXPIRED_BUTTON]


# --- /level ------------------------------------------------------------------------------------


def test_level_changes_the_profile_and_offers_a_new_program(h: Harness) -> None:
    setup_owner(h)
    ann = _member(h, ANN_TG, "Ann")
    p = program(h, ann)
    say(h, ANN, "/level")
    body = last(h, ANN_TG)
    assert body["text"].startswith("<b>Your training level: Intermediate</b>")
    for line in (
        "• <b>Beginner</b>: under 6 months of steady lifting",
        "• <b>Intermediate</b>: 6 months to 2 years",
        "• <b>Advanced</b>: 2 years or more",
    ):
        assert line in body["text"]
    assert h.tg.buttons(ANN_TG) == ["lvl:new", "lvl:some", "lvl:experienced"]
    assert button_labels(body) == ["Beginner", "✓ Intermediate", "Advanced"]

    def stored() -> tuple[str, int]:
        with h.factory() as db:
            row = db.scalars(select(Profile).where(Profile.user_id == ann)).one()
            return row.experience, row.version

    assert stored() == ("some", 1)
    press(h, ANN, "lvl:some", message_id=9001)
    assert h.tg.answers()[-1] == texts.LEVEL_SAME and stored() == ("some", 1)
    press(h, ANN, "lvl:expert", message_id=9001)
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and stored() == ("some", 1)

    h.tg.clear()
    press(h, ANN, "lvl:experienced", message_id=9001)
    assert stored() == ("experienced", 2)
    text = last(h, ANN_TG)["text"]
    assert text.startswith("<b>Level: Advanced</b>")
    assert "all exercises, 4/3/3 sets (main/second/small lifts) and 12 to 20 sets a muscle" in text
    assert "/program new" in text and "your swaps are kept" in text
    assert h.tg.buttons(ANN_TG) == []
    assert program(h, ann) == p  # the program changes only when she asks
    with h.factory() as db:  # the daily targets did not move: the level is not one of their inputs
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        assert profile.targets(ctx)["history_count"] == 1

    say(h, ANN, "/program new")
    new = program(h, ann)
    assert (new["experience"], new["experience_label"]) == ("experienced", "Advanced")
    assert "· Advanced" in "\n".join(h.tg.texts(ANN_TG))  # the program header says the level
    assert new["days"][0]["slots"][0]["sets"] == 4

    press(h, ANN, "lvl:new", message_id=9002)
    text = last(h, ANN_TG)["text"]
    assert stored()[0] == "new" and text.startswith("<b>Level: Beginner</b>")
    assert "beginner exercises only, 3/2/2 sets" in text and "8 to 12 sets a muscle" in text
    assert "At most 4 lifting days; more chosen days become walks." in text
