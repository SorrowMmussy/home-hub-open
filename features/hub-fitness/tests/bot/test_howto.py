"""How to do an exercise without spelling its name.

Typing /how and spelling an exercise name is hard. So: a button per exercise
under every plan, a picker behind ``/how`` that is edited in place, a card that walks its list,
typed words that forgive mistakes, and nothing of it in the group. Each flow is pressed here as
a member would, and as someone who should not.

Synthetic people (the example profile: Upper A on Monday, Lower A on Wednesday, Upper B on
Friday, Lower B on Saturday; the clock starts on Monday 30 Nov 2026); Telegram is the fake one.
"""

import json
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import limits, render_media, texts
from homehub_fitness.bot import render_howto as rh
from homehub_fitness.bot.handlers import BUTTONS, COMMANDS, howto
from homehub_fitness.bot.handlers import preview as preview_handler
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.models import BotAction, BotFile, Workout
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    BOT_NAME,
    GROUP,
    GROUP_ID,
    Call,
    Harness,
    add_member,
    make_harness,
    setup_owner,
)
from tests.bot.test_preview import at, member, sent_preview
from tests.bot.test_swaps import ANN, BEN, program

C = default_catalog()
TUE = datetime(2026, 12, 1, 9, 0)  # a rest day; Lower A is tomorrow
NO_PICTURE = "reverse-nordic"  # a card that is text (media_exempt)
QUIET = ("getUpdates", "answerCallbackQuery")


# --- helpers ----------------------------------------------------------------------------------


def markup(body: dict[str, Any]) -> list[list[tuple[str, str]]]:
    """The buttons of a call, row by row: (label, callback data or URL)."""
    raw = body.get("reply_markup") or {"inline_keyboard": []}
    raw = json.loads(raw) if isinstance(raw, str) else raw
    return [
        [(b["text"], b.get("callback_data") or b.get("url") or "") for b in row]
        for row in raw.get("inline_keyboard", [])
    ]


def data(body: dict[str, Any]) -> list[str]:
    return [d for row in markup(body) for _, d in row]


def did(h: Harness) -> list[Call]:
    """What the bot did since the last ``clear``, without the polling and the press answers."""
    return [c for c in h.tg.calls if c.method not in QUIET]


def methods(h: Harness) -> list[str]:
    return [c.method for c in did(h)]


def words(call: Call) -> str:
    """The text a call shows: a message's text, a card's caption, an edited card's caption."""
    body = call.body
    if "media" in body:
        media = body["media"]
        media = json.loads(media) if isinstance(media, str) else media
        return str(media.get("caption", ""))
    return str(body.get("text") or body.get("caption") or "")


def say(h: Harness, who: dict[str, Any], text: str, chat: dict[str, Any] | None = None) -> None:
    h.clock.advance(11)  # slower than any limit here
    h.tg.text(who, text, chat)
    h.step()


def press(h: Harness, who: dict[str, Any], what: str, **kw: Any) -> None:
    h.clock.advance(11)
    h.tg.press(who, what, **kw)
    h.step()


def world(h: Harness) -> tuple[int, dict[str, Any]]:
    """The owner, and Ann with the example profile. Her member id and her program."""
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    p = program(h, ann)
    h.tg.clear()
    return ann, p


def slots_of(day: dict[str, Any]) -> list[tuple[int, str]]:
    return [(int(s["id"]), str(s["exercise_id"])) for s in day["slots"]]


def numbered(day: dict[str, Any], verb: str) -> list[tuple[str, str]]:
    return [
        (f"{n} · {C.exercises[xid].name_en}", f"hw:{verb}:{slot_id}")
        for n, (slot_id, xid) in enumerate(slots_of(day), 1)
    ]


# --- 1. a button per exercise under every plan ------------------------------------------------


def test_program_has_a_button_per_exercise_then_how_to_do_them(h: Harness) -> None:
    _, p = world(h)
    say(h, ANN, "/program")
    days = h.tg.sent("sendMessage", ANN_TG)[1:]  # the header, then one message per day
    assert len(days) == len(p["days"]) == 4
    for body, day in zip(days, p["days"], strict=True):
        rows = markup(body)
        assert all(len(row) == 1 for row in rows)  # one a row: the whole name can be read
        assert [row[0] for row in rows[:-1]] == numbered(day, "x")
        assert rows[-1] == [("How to do them", f"phow:{day['id']}")]  # kept, last
        for n, slot in enumerate(day["slots"], 1):  # numbered as the lines above
            assert f"{n}. {texts.esc(slot['name_en'])}:" in body["text"]


def test_today_has_the_sessions_exercises_and_a_rest_day_has_none(h: Harness) -> None:
    _, p = world(h)
    say(h, ANN, "/today")  # Monday: Upper A
    (body,) = h.tg.sent("sendMessage", ANN_TG)
    upper_a = p["days"][0]
    assert "Workout: Upper A" in body["text"]
    assert [row[0] for row in markup(body)] == [
        *numbered(upper_a, "x"),
        ("How to do them", f"phow:{upper_a['id']}"),
    ]
    at(h, TUE)
    h.tg.clear()
    say(h, ANN, "/today")
    (rest,) = h.tg.sent("sendMessage", ANN_TG)
    assert "Rest day" in rest["text"] and "reply_markup" not in rest


def test_the_preview_has_them_above_its_own_four(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    lower_a = program(h, ann)["days"][1]
    row, summary_id = sent_preview(h, ann, ANN_TG)
    (summary,) = [b for b in h.tg.sent("sendMessage", ANN_TG) if "Lower A" in b["text"]]
    rows = markup(summary)
    assert [r[0] for r in rows[:-2]] == numbered(lower_a, "x")
    assert [d for r in rows[-2:] for _, d in r] == [
        f"pv:how:{row.id}", f"pv:swap:{row.id}", "pv:time", "pv:off",
    ]  # fmt: skip
    # [Swap an exercise] and back: the exercise buttons are there again
    h.tg.clear()
    press(h, ANN, f"pv:swap:{row.id}", message_id=summary_id)
    press(h, ANN, f"pv:back:{row.id}", message_id=summary_id)
    assert data(h.tg.sent("editMessageReplyMarkup", ANN_TG)[-1]) == data(summary)


def test_a_tap_under_a_plan_sends_that_card_and_leaves_the_plan(h: Harness) -> None:
    _, p = world(h)
    day = p["days"][0]
    ids = [s for s, _ in slots_of(day)]
    press(h, ANN, f"hw:x:{ids[1]}", message_id=700)
    assert methods(h) == ["sendPhoto"]  # one new message; the plan is not edited or deleted
    (card,) = did(h)
    row = C.exercises["barbell-row"]
    assert words(card).startswith(f"<b>{row.name_en}</b>\n<i>{row.name_lt}</i>\nUpper A · 2 of 6\n")
    assert card.body.get("disable_notification") in (True, "true", "True")
    rows = markup(card.body)
    video = C.media.items["barbell-row"].video
    assert video is not None and rows[0][0] == (rows[0][0][0], video.url)
    assert rows[0][0][0].startswith("▶ Video")
    assert rows[0][1] == ("Swap", f"sw:{ids[1]}")
    assert rows[1] == [("◀ Prev", f"hw:o:{ids[0]}"), ("Next ▶", f"hw:o:{ids[2]}")]
    assert rows[2] == [("← Back", f"hw:d:{day['id']}")]
    assert h.tg.answers() == [None]  # answered, nothing to say


def test_the_first_and_the_last_card_have_one_way_on(h: Harness) -> None:
    _, p = world(h)
    ids = [s for s, _ in slots_of(p["days"][0])]
    press(h, ANN, f"hw:x:{ids[0]}")
    press(h, ANN, f"hw:x:{ids[-1]}")
    first, last = did(h)
    assert markup(first.body)[1] == [("Next ▶", f"hw:o:{ids[1]}")]
    assert markup(last.body)[1] == [("◀ Prev", f"hw:o:{ids[-2]}")]
    assert "Upper A · 1 of 6" in words(first) and "Upper A · 6 of 6" in words(last)


def test_a_swap_shows_on_the_card(h: Harness) -> None:
    ann, p = world(h)
    bench = slots_of(p["days"][0])[0][0]
    press(h, ANN, f"sw:{bench}")
    (action,) = _actions(h, ann)
    press(h, ANN, f"swp:{action}:0", message_id=1001)
    now = program(h, ann)["days"][0]["slots"][0]
    assert now["id"] == bench and now["exercise_id"] != "bench-press"
    h.tg.clear()
    press(h, ANN, f"hw:x:{bench}")
    assert words(did(h)[0]).startswith(f"<b>{now['name_en']}</b>")


def _actions(h: Harness, member_id: int) -> list[int]:
    from sqlalchemy import select

    with h.factory() as db:
        return list(db.scalars(select(BotAction.id).where(BotAction.user_id == member_id)))


# --- 2. the picker ----------------------------------------------------------------------------


def test_how_opens_on_todays_session(h: Harness) -> None:
    _, p = world(h)
    say(h, ANN, "/how")
    (picker,) = did(h)
    assert picker.method == "sendMessage"
    assert words(picker).split("\n")[:3] == [
        texts.HOW_TITLE, "Today · Mon 30 Nov · Upper A", texts.HOW_TAP,
    ]  # fmt: skip
    rows = markup(picker.body)
    assert rows[0] == [("• Today", "hw:t"), ("This week", "hw:w")]
    assert [r[0] for r in rows[1:-1]] == numbered(p["days"][0], "o")
    assert rows[-1] == [("By muscle", "hw:m"), ("🔎 Search", "hw:s")]


def test_on_a_rest_day_it_opens_on_the_next_session(h: Harness) -> None:
    _, p = world(h)
    at(h, TUE)
    say(h, ANN, "/how")
    (picker,) = did(h)
    assert "Rest day today. Next: Wed 2 Dec · Lower A" in words(picker)
    assert [r[0] for r in markup(picker.body)[1:-1]] == numbered(p["days"][1], "o")


def test_this_week_and_its_days_edit_the_same_message(h: Harness) -> None:
    _, p = world(h)
    press(h, ANN, "hw:w", message_id=800)
    press(h, ANN, f"hw:d:{p['days'][2]['id']}", message_id=800)
    press(h, ANN, "hw:t", message_id=800)
    assert methods(h) == ["editMessageText"] * 3  # no new message, whatever is tapped
    week, friday, today = did(h)
    assert {c.body["message_id"] for c in did(h)} == {800}
    rows = markup(week.body)
    assert rows[0] == [("Today", "hw:t"), ("• This week", "hw:w")]
    assert rows[1] == [
        ("• Mon", f"hw:d:{p['days'][0]['id']}"), ("Wed", f"hw:d:{p['days'][1]['id']}"),
        ("Fri", f"hw:d:{p['days'][2]['id']}"), ("Sat", f"hw:d:{p['days'][3]['id']}"),
    ]  # fmt: skip
    assert "Mon · Upper A" in words(week)
    rows = markup(friday.body)
    assert ("• Fri", f"hw:d:{p['days'][2]['id']}") in rows[1] and "Fri · Upper B" in words(friday)
    assert [r[0] for r in rows[2:-1]] == numbered(p["days"][2], "o")
    assert markup(today.body)[0][0] == ("• Today", "hw:t")


def test_a_member_without_a_program_starts_at_the_muscles(h: Harness) -> None:
    setup_owner(h)
    add_member(h, BEN_TG, "Ben")  # joined, no /setup yet
    h.tg.clear()
    say(h, BEN, "/how")
    (picker,) = did(h)
    assert texts.HOW_NO_PROGRAM in words(picker)
    rows = markup(picker.body)
    assert [name for row in rows[:-1] for name, _ in row] == [name for _, name in rh.GROUPS]
    assert rows[-1] == [("🔎 Search", "hw:s")]  # no day to go back to
    press(h, BEN, "hw:t", message_id=801)  # an old [Today]: the muscles again, no crash
    assert texts.HOW_NO_PROGRAM in words(did(h)[-1])


def test_by_muscle_lists_every_exercise_eight_a_page(h: Harness) -> None:
    world(h)
    press(h, ANN, "hw:m", message_id=802)
    (muscles,) = did(h)
    rows = markup(muscles.body)
    assert [d for row in rows[:-1] for _, d in row] == [f"hw:m:{key}:0" for key, _ in rh.GROUPS]
    assert all(len(row) <= rh.MUSCLES_A_ROW for row in rows)
    assert rows[-1] == [("← Back", "hw:r"), ("🔎 Search", "hw:s")]
    lists = rh.group_lists(C)
    for key, name in rh.GROUPS:
        ids = lists[key]
        seen: list[str] = []
        for page in range(rh.pages(len(ids))):
            h.tg.clear()
            press(h, ANN, f"hw:m:{key}:{page}", message_id=802)
            (call,) = did(h)
            assert call.method == "editMessageText" and call.body["message_id"] == 802
            rows = markup(call.body)
            shown = [d for row in rows for _, d in row if d.startswith("hw:c:")]
            assert 1 <= len(shown) <= rh.PAGE
            seen += [d.removeprefix(f"hw:c:{key}:") for d in shown]
            turn = [d for row in rows for label, d in row if label in ("◀", "▶")]
            want = [f"hw:m:{key}:{page - 1}"] if page > 0 else []
            want += [f"hw:m:{key}:{page + 1}"] if page < rh.pages(len(ids)) - 1 else []
            assert turn == want
            assert rows[-1] == [("← Muscles", "hw:m"), ("🔎 Search", "hw:s")]
            assert words(call).startswith(f"<b>{texts.esc(name)}</b> · {len(ids)} exercise")
        assert seen == list(ids)  # each once, in order, none lost between pages


def test_a_page_past_the_end_is_the_last_page(h: Harness) -> None:
    world(h)
    press(h, ANN, "hw:m:chest:99", message_id=803)
    assert "page 3 of 3" in words(did(h)[0])


def test_search_says_what_to_type_and_the_page_number_does_nothing(h: Harness) -> None:
    world(h)
    press(h, ANN, "hw:s", message_id=804)
    (hint,) = did(h)
    assert hint.method == "editMessageText" and words(hint) == texts.HOW_SEARCH_TEXT
    assert markup(hint.body) == [[("← Back", "hw:r")]]
    h.tg.clear()
    press(h, ANN, "hw:n", message_id=804)
    assert did(h) == [] and h.tg.answers() == [None]


# --- 3. the card: in place where Telegram can -------------------------------------------------


def test_from_the_picker_the_card_takes_the_pickers_place(h: Harness) -> None:
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    press(h, ANN, f"hw:o:{slot}", message_id=810)  # the picker, a text message
    assert methods(h) == ["editMessageMedia"]  # the same message becomes the card
    (card,) = did(h)
    assert int(card.body["message_id"]) == 810 and "Upper A · 1 of 6" in words(card)
    assert card.files["card"] == _png("bench-press")


def test_a_change_telegram_refuses_becomes_a_new_message(h: Harness) -> None:
    """Not in place, then: the card is sent, and only then the picker deleted."""
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    h.tg.fail("editMessageMedia", 400, description="Bad Request: message can't be edited")
    press(h, ANN, f"hw:o:{slot}", message_id=811)
    assert methods(h) == ["editMessageMedia", "sendPhoto", "deleteMessage"]
    _, card, gone = did(h)
    assert "Upper A · 1 of 6" in words(card) and card.body.get("disable_notification")
    assert gone.body == {"chat_id": ANN_TG, "message_id": 811}
    h.tg.clear()
    h.tg.fail("editMessageText", 400, description="Bad Request: message to edit not found")
    press(h, ANN, "hw:m", message_id=811)  # the same for a text
    assert methods(h) == ["editMessageText", "sendMessage", "deleteMessage"]


def test_a_second_tap_on_the_same_button_changes_nothing(h: Harness) -> None:
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    unchanged = "Bad Request: message is not modified: specified new message content is the same"
    h.tg.fail("editMessageMedia", 400, description=unchanged)
    h.tg.fail("editMessageText", 400, description=unchanged)
    press(h, ANN, f"hw:o:{slot}", message_id=812, photo=True)
    press(h, ANN, "hw:m", message_id=813)
    assert methods(h) == ["editMessageMedia", "editMessageText"]  # no new message, no delete


def test_a_card_that_could_not_be_sent_leaves_the_picker(h: Harness) -> None:
    _, p = world(h)
    h.tg.fail("editMessageMedia", 400, description="Bad Request: nope")
    h.tg.fail("sendPhoto", 400, description="Bad Request: nope")
    press(h, ANN, f"hw:o:{slots_of(p['days'][0])[0][0]}", message_id=811)
    assert methods(h) == ["editMessageMedia", "sendPhoto"]  # refused twice: nothing is deleted
    h.tg.clear()
    h.tg.fail("editMessageMedia", 429, parameters={"retry_after": 1})  # busy is not "refused"
    h.tg.fail("editMessageMedia", 429, parameters={"retry_after": 1})
    h.tg.fail("editMessageMedia", 429, parameters={"retry_after": 1})
    press(h, ANN, f"hw:o:{slots_of(p['days'][0])[0][0]}", message_id=811)
    assert set(methods(h)) == {"editMessageMedia"}  # tried again, never doubled as a new message


def test_prev_and_next_change_the_picture_in_place(h: Harness) -> None:
    _, p = world(h)
    ids = [s for s, _ in slots_of(p["days"][0])]
    press(h, ANN, f"hw:o:{ids[1]}", message_id=812, photo=True)
    press(h, ANN, f"hw:o:{ids[2]}", message_id=812, photo=True)
    press(h, ANN, f"hw:o:{ids[1]}", message_id=812, photo=True)
    assert methods(h) == ["editMessageMedia"] * 3
    row_card, press_card, again = did(h)
    assert {int(c.body["message_id"]) for c in did(h)} == {812}
    assert "Upper A · 2 of 6" in words(row_card) and "Upper A · 3 of 6" in words(press_card)
    assert row_card.files["card"] == _png("barbell-row")  # uploaded once…
    media = json.loads(again.body["media"]) if isinstance(again.body["media"], str) else {}
    media = media or again.body["media"]
    assert media["media"] == "pic-1" and again.files == {}  # …then Telegram's own file id
    assert markup(press_card.body)[1] == [
        ("◀ Prev", f"hw:o:{ids[1]}"),
        ("Next ▶", f"hw:o:{ids[3]}"),
    ]
    with h.factory() as db:
        assert db.get(BotFile, _file("barbell-row")).file_id == "pic-1"  # type: ignore[union-attr]


def _file(exercise_id: str) -> str:
    found = C.media.picture(exercise_id)
    assert found is not None
    return found[0].file


def _png(exercise_id: str) -> bytes:
    return C.media.paths[_file(exercise_id)].read_bytes()


def test_back_from_a_card_shows_its_day_in_the_picker(h: Harness) -> None:
    _, p = world(h)
    day = p["days"][1]
    press(h, ANN, f"hw:d:{day['id']}", message_id=813, photo=True)
    assert methods(h) == ["sendMessage", "deleteMessage"]
    picker, gone = did(h)
    assert "Wed · Lower A" in words(picker) and gone.body["message_id"] == 813
    assert [r[0] for r in markup(picker.body)[2:-1]] == numbered(day, "o")


def test_a_card_without_a_picture_is_text_and_edits_as_text(h: Harness) -> None:
    world(h)
    assert C.media.picture(NO_PICTURE) is None
    (group,) = rh.groups_of(C.exercises[NO_PICTURE])
    ids = rh.group_lists(C)[group]
    at_ = ids.index(NO_PICTURE)
    press(h, ANN, f"hw:c:{group}:{NO_PICTURE}", message_id=814)  # from the list: text to text
    assert methods(h) == ["editMessageText"]
    (card,) = did(h)
    assert words(card).startswith(f"<b>{C.exercises[NO_PICTURE].name_en}</b>")
    assert "/credits" not in words(card)  # no picture, no picture licence
    assert markup(card.body)[-1] == [("← Back", f"hw:m:{group}:{rh.page_of(at_)}")]
    h.tg.clear()
    press(h, ANN, f"hw:c:{group}:{NO_PICTURE}", message_id=815, photo=True)  # from a picture:
    assert methods(h) == ["sendMessage", "deleteMessage"]  # a picture cannot become a text
    assert did(h)[1].body == {"chat_id": ANN_TG, "message_id": 815}
    h.tg.clear()
    neighbour = ids[at_ - 1]
    assert C.media.picture(neighbour) is not None
    press(h, ANN, f"hw:c:{group}:{neighbour}", message_id=816)  # a text to a picture: in place
    assert methods(h) == ["editMessageMedia"]


def test_a_card_from_a_muscles_list_walks_that_list(h: Harness) -> None:
    _, p = world(h)
    chest = rh.group_lists(C)["chest"]
    assert chest[0] == "bench-press"
    press(h, ANN, f"hw:c:chest:{chest[8]}", message_id=817)  # the first of page 2
    (card,) = did(h)
    assert card.method == "editMessageMedia"
    rows = markup(card.body)
    assert f"Chest · 9 of {len(chest)}" in words(card)
    assert rows[-2] == [("◀ Prev", f"hw:c:chest:{chest[7]}"), ("Next ▶", f"hw:c:chest:{chest[9]}")]
    assert rows[-1] == [("← Back", "hw:m:chest:1")]  # the page it is on
    # [Swap] only for an exercise that is in her program
    in_program = slots_of(p["days"][0])[0]
    assert in_program[1] == "bench-press"
    h.tg.clear()
    press(h, ANN, "hw:c:chest:bench-press", message_id=817)
    press(h, ANN, "hw:c:chest:dumbbell-floor-fly", message_id=817)
    hers, not_hers = did(h)
    assert ("Swap", f"sw:{in_program[0]}") in [b for row in markup(hers.body) for b in row]
    assert not [d for d in data(not_hers.body) if d.startswith("sw:")]


def test_the_video_button_goes_when_the_link_is_dead(h: Harness) -> None:
    from homehub_fitness.services import media_status
    from homehub_fitness.services.media_status import Verdict

    _, p = world(h)
    slot, exercise_id = next(
        (s, x) for s, x in slots_of(p["days"][0]) if C.media.items[x].video is not None
    )
    video = C.media.items[exercise_id].video
    assert video is not None
    press(h, ANN, f"hw:x:{slot}")
    assert video.url in data(did(h)[0].body)
    with h.factory() as db:
        media_status.apply(db, [Verdict(exercise_id, video.id, 404)] * 2, h.clock.now())
        db.commit()
    h.tg.clear()
    press(h, ANN, f"hw:x:{slot}")
    assert not [d for d in data(did(h)[0].body) if d.startswith("http")]


# --- 4. typed words ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "exercise_id"),
    [
        ("/how sqaut", "back-squat"),
        ("/how bench", "bench-press"),
        ("how squat", "back-squat"),  # no slash
        ("How to do squats?", "back-squat"),
        ("how pritūpimai", "back-squat"),  # Lithuanian
        ("how pritupimai", "back-squat"),  # without its accents
        ("how pullups", "pull-up"),  # a plural, no hyphen
        ("HOW PULL-UP", "pull-up"),
        ("how lat puldown", "lat-pulldown"),
        ("how-to deadlfit", "deadlift"),
    ],
)
def test_typed_words_open_the_card(h: Harness, typed: str, exercise_id: str) -> None:
    _, p = world(h)
    say(h, ANN, typed)
    (card,) = did(h)
    assert card.method == "sendPhoto"
    assert words(card).startswith(f"<b>{C.exercises[exercise_id].name_en}</b>")
    rows = markup(card.body)
    assert rows[-1] == [("All exercises", "hw:r")]  # no list to walk: the way to the picker
    assert not [d for row in rows for _, d in row if d.startswith(("hw:o:", "hw:c:"))]
    mine = {xid: s for d in p["days"] for s, xid in slots_of(d)}
    swap = [d for row in rows for _, d in row if d.startswith("sw:")]
    assert swap == ([f"sw:{mine[exercise_id]}"] if exercise_id in mine else [])
    assert h.count(BotAction) == 0 and h.count(Workout) == 0  # a question is never a log


def test_near_misses_are_offered_and_a_tap_puts_the_card_in_their_place(h: Harness) -> None:
    world(h)
    say(h, ANN, "/how crul")
    (ask,) = did(h)
    assert ask.method == "sendMessage" and words(ask) == texts.HOW_DID_YOU_MEAN
    options = data(ask.body)
    assert options == [
        "how:barbell-curl", "how:dumbbell-curl", "how:cable-curl", "how:hammer-curl", "hw:r",
    ]  # fmt: skip
    assert len(options) - 1 <= 4
    h.tg.clear()
    press(h, ANN, "how:hammer-curl", message_id=820)
    assert methods(h) == ["editMessageMedia"]  # the question becomes the card
    assert words(did(h)[0]).startswith("<b>Hammer curl</b>")
    assert int(did(h)[0].body["message_id"]) == 820


def test_a_word_of_several_asks_which_one(h: Harness) -> None:
    world(h)
    say(h, ANN, "how press")
    (ask,) = did(h)
    assert words(ask) == texts.HOW_WHICH
    assert data(ask.body) == ["how:bench-press", "how:overhead-press", "how:leg-press", "hw:r"]


def test_nothing_near_opens_the_picker_and_says_so(h: Harness) -> None:
    _, p = world(h)
    say(h, ANN, "/how zumba")
    (picker,) = did(h)
    lines = words(picker).split("\n")
    assert lines[:2] == [texts.HOW_TITLE, texts.HOW_UNKNOWN]
    assert [r[0] for r in markup(picker.body)[1:-1]] == numbered(p["days"][0], "o")
    assert "zumba" not in words(picker)  # what was typed is not said back


def test_a_muscles_word_opens_its_list(h: Harness) -> None:
    world(h)
    for typed, name in (("how chest", "Chest"), ("how back", "Back"), ("how abs", "Abs & core")):
        h.tg.clear()
        say(h, ANN, typed)
        (page,) = did(h)
        assert words(page).startswith(f"<b>{texts.esc(name)}</b> · ")


def test_how_alone_and_the_search_words_open_the_picker(h: Harness) -> None:
    world(h)
    for typed in ("how", "How", "how?", "/how", "how-to"):
        h.tg.clear()
        say(h, ANN, typed)
        (picker,) = did(h)
        assert words(picker).startswith(texts.HOW_TITLE), typed


def test_text_that_is_not_a_how_question_is_left_alone(h: Harness) -> None:
    world(h)
    say(h, ANN, "bench 100x5")  # a log, as before
    assert h.count(BotAction) == 1
    assert "Logged" in words(did(h)[0])
    h.tg.clear()
    say(h, ANN, "however you like")  # "how" must be its own word
    assert [words(c) for c in did(h)] == [texts.HINT_MEMBER]


# --- 5. the group stays quiet -----------------------------------------------------------------


def test_in_the_group_how_is_one_line_with_a_link(h: Harness) -> None:
    world(h)
    say(h, ANN, "/how squat", GROUP)
    (line,) = did(h)
    assert line.method == "sendMessage" and int(line.body["chat_id"]) == GROUP_ID
    assert words(line) == texts.HOW_IN_GROUP
    assert markup(line.body) == [
        [("Open in private chat", f"https://t.me/{BOT_NAME}?start=how_back-squat")]
    ]
    for typed, payload in (
        ("/how", "how"),  # the picker
        (f"/how@{BOT_NAME} sqaut", "how_back-squat"),  # a near miss that is one exercise
        ("/how curl", "how"),  # several: chosen in private
        (f"@{BOT_NAME} how plank", "how_plank"),  # the mention form
    ):
        h.tg.clear()
        h.clock.advance(howto.GROUP_EVERY)
        say(h, ANN, typed, GROUP)
        (line,) = did(h)
        assert data(line.body) == [f"https://t.me/{BOT_NAME}?start={payload}"], typed
    assert h.tg.sent("sendPhoto") == [] and h.tg.sent(chat_id=ANN_TG) == []  # no card anywhere


def test_in_the_group_plain_words_and_repeats_get_nothing(h: Harness) -> None:
    world(h)
    say(h, ANN, "how squat", GROUP)  # people talk: "how low do you squat?"
    say(h, ANN, "How-to", GROUP)  # a key's word means nothing in a group
    assert did(h) == []
    say(h, ANN, "/how squat", GROUP)
    say(h, ANN, "/how bench", GROUP)  # within the minute: the group is not filled
    assert len(did(h)) == 1


def test_the_groups_link_opens_the_card_or_the_picker_in_private(h: Harness) -> None:
    world(h)
    say(h, ANN, "/start how_back-squat")
    (card,) = did(h)
    assert card.method == "sendPhoto" and words(card).startswith("<b>Barbell back squat</b>")
    for payload in ("how", "how_no-such-move", "how_"):
        h.tg.clear()
        say(h, ANN, f"/start {payload}")
        (picker,) = did(h)
        assert picker.method == "sendMessage" and words(picker).startswith(texts.HOW_TITLE)


def test_a_how_button_on_a_group_message_does_nothing(h: Harness) -> None:
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    for what in (f"hw:x:{slot}", f"hw:o:{slot}", "hw:r", "hw:m:chest:0", "how:back-squat"):
        press(h, ANN, what, chat=GROUP)
    assert did(h) == [] and set(h.tg.answers()) == {texts.EXPIRED_BUTTON}
    assert BUTTONS["hw"].where == "private" and BUTTONS["how"].where == "private"
    assert COMMANDS["how"].where == "any"  # the command answers there, with the link only


# --- 6. whose button it is, and old buttons ---------------------------------------------------


def test_another_members_slot_or_day_does_nothing(h: Harness) -> None:
    _, p = world(h)
    member(h, BEN_TG, "Ben", on=False)
    h.tg.clear()
    day = p["days"][0]
    slot = slots_of(day)[0][0]
    for what in (f"hw:x:{slot}", f"hw:o:{slot}", f"hw:d:{day['id']}"):
        press(h, BEN, what, message_id=830)
    assert h.tg.answers() == [texts.NOT_YOURS] * 3
    assert did(h) == []


def test_buttons_of_an_earlier_program_say_it_changed(h: Harness) -> None:
    ann, old = world(h)
    say(h, ANN, "/program new")
    new = program(h, ann)
    day, slot = old["days"][0], slots_of(old["days"][0])[0][0]
    assert new["days"][0]["id"] != day["id"]
    h.tg.clear()
    press(h, ANN, f"hw:x:{slot}", message_id=831)
    press(h, ANN, f"hw:o:{slot}", message_id=831)
    assert h.tg.answers() == [texts.PROGRAM_GONE] * 2 and did(h) == []
    h.tg.clear()
    press(h, ANN, f"hw:d:{day['id']}", message_id=831)  # the picker shows itself as it is now
    assert h.tg.answers() == [texts.PROGRAM_GONE] and methods(h) == ["editMessageText"]
    assert f"hw:o:{slots_of(new['days'][0])[0][0]}" in data(did(h)[0].body) or (
        "hw:t" in data(did(h)[0].body)
    )


@pytest.mark.parametrize(
    "what",
    [
        "hw:", "hw:zz", "hw:x:", "hw:x:abc", "hw:x:-1", "hw:o:99999999999999999999", "hw:o:0",
        "hw:d:", "hw:d:x", "hw:c:", "hw:c:chest", "hw:c:chest:no-such-move",
        "hw:c:nowhere:bench-press", "hw:c:calves:bench-press", "hw:m:nowhere:0", "hw:m:chest:x",
        "hw:m:chest:-1", "hw:x:1:2", "how:", "how:no-such-move", "hw:c:chest:" + "a" * 40,
    ],
)  # fmt: skip
def test_data_that_makes_no_sense_reads_as_an_old_button(h: Harness, what: str) -> None:
    world(h)
    press(h, ANN, what, message_id=832)
    assert h.tg.answers() in ([texts.EXPIRED_BUTTON], [texts.PROGRAM_GONE]), what
    assert did(h) == []  # nothing sent, nothing edited, and never "That did not work"


def test_buttons_live_72_hours_and_then_expire(h: Harness) -> None:
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    h.clock.advance(72 * 3600)
    press(h, ANN, f"hw:x:{slot}", message_id=833, ago=71 * 3600)  # the plan of 3 days ago
    assert methods(h) == ["sendPhoto"]
    h.tg.clear()
    press(h, ANN, f"hw:x:{slot}", message_id=833, ago=73 * 3600)
    press(h, ANN, "hw:r", message_id=833, ago=73 * 3600)
    assert did(h) == [] and h.tg.answers() == [texts.EXPIRED_BUTTON] * 2
    press(h, ANN, "how:back-squat", message_id=834, ago=25 * 3600)  # a question: 24 hours
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON and did(h) == []


def test_buttons_work_after_a_restart(h: Harness, factory: sessionmaker[Session]) -> None:
    """Nothing is kept in memory: a new bot process answers the buttons the old one sent."""
    world(h)
    say(h, ANN, "/how")
    sent = data(did(h)[0].body)
    h.runner.release()
    again = make_harness(factory, h.clock)
    again.tg.next_update = h.tg.next_update
    again.refresh()
    for what in (sent[2], "hw:w", "hw:m:back:0"):  # an exercise, a tab, a list
        again.clock.advance(11)
        again.tg.press(ANN, what, message_id=835)
        again.step()
    done = [c.method for c in again.tg.calls if c.method not in QUIET]
    assert done == ["editMessageMedia", "editMessageText", "editMessageText"]
    assert set(again.tg.answers()) == {None}


def test_a_message_telegram_no_longer_shows_is_an_old_button(h: Harness) -> None:
    world(h)
    update = h.tg.press(ANN, "hw:r")
    update["callback_query"].pop("message")  # too old for Telegram to send along
    h.step()
    assert did(h) == [] and h.tg.answers() == [None]


def test_someone_waiting_or_gone_gets_no_card(h: Harness) -> None:
    world(h)
    add_member(h, BEN_TG, "Ben", status="pending")
    h.tg.clear()
    press(h, BEN, "hw:r")
    press(h, BEN, "how:back-squat")
    say(h, BEN, "/how squat")
    say(h, BEN, "how squat")
    assert h.tg.answers() == [texts.WAITING] * 2
    assert [words(c) for c in did(h)] == [texts.WAITING] * 2  # the command, then the hint


# --- 7. limits --------------------------------------------------------------------------------


def test_cards_as_new_messages_are_six_a_minute(h: Harness) -> None:
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    for _ in range(9):
        h.tg.press(ANN, f"hw:x:{slot}", message_id=840)
    h.step()
    assert methods(h) == ["sendPhoto"] * limits.CARDS_PER_MINUTE == ["sendPhoto"] * 6
    assert h.tg.answers().count(texts.HOW_SLOW) == 3
    h.tg.clear()
    for _ in range(3):  # typed: told once, then quiet
        h.tg.text(ANN, "/how squat")
    h.step()
    assert [words(c) for c in did(h)] == [texts.HOW_SLOW_TEXT]
    h.clock.advance(61)
    h.tg.clear()
    h.tg.press(ANN, f"hw:x:{slot}", message_id=840)
    h.step()
    assert methods(h) == ["sendPhoto"]


def test_changes_in_place_are_twenty_a_minute(h: Harness) -> None:
    world(h)
    for n in range(25):
        h.tg.press(ANN, f"hw:m:glutes:{n % 5}", message_id=841)
    h.step()
    assert methods(h) == ["editMessageText"] * limits.NAV_PER_MINUTE == ["editMessageText"] * 20
    assert h.tg.answers().count(texts.HOW_SLOW) == 5
    h.clock.advance(61)
    h.tg.clear()
    h.tg.press(ANN, "hw:m:glutes:0", message_id=841)
    h.step()
    assert methods(h) == ["editMessageText"]


def test_how_to_do_them_keeps_its_own_five_minutes(h: Harness) -> None:
    """One card at a time does not use up [How to do them], and the other way round."""
    _, p = world(h)
    day = p["days"][0]
    slot = slots_of(day)[0][0]
    h.tg.press(ANN, f"hw:x:{slot}")
    h.tg.press(ANN, f"phow:{day['id']}")
    h.tg.press(ANN, f"phow:{day['id']}")
    h.tg.press(ANN, f"hw:x:{slot}")
    h.step()
    assert len([m for m in methods(h) if m in ("sendPhoto", "sendMessage")]) == 1 + 6 + 1
    assert h.tg.answers().count(texts.SENT_A_MOMENT_AGO) == 1
    assert preview_handler.HOW_EVERY == 300.0


# --- 8. Telegram's limits ---------------------------------------------------------------------


def _every_view() -> list[rh.View]:
    lists = rh.group_lists(C)
    day = rh.Day(10**17, "Upper A", 1, tuple((10**17 + n, x) for n, x in enumerate(lists["back"])))
    views = [
        rh.day_view(C, [day] * 7, day, tab="w", heading="x"),
        rh.day_view(C, [day], day, tab="t", heading="x"),
        rh.muscles_view(has_program=True),
        rh.muscles_view(has_program=False, note="x"),
        rh.search_view(),
        rh.options_view(C, lists["glutes"][:4], exact=False),
    ]
    for key, ids in lists.items():
        views += [rh.group_view(C, key, page) for page in range(rh.pages(len(ids)))]
        for n, xid in enumerate(ids):
            views.append(
                rh.card_view(
                    C, xid, swap_slot=10**17, where=texts.how_position(rh.GROUP_LABELS[key], n, 99),
                    prev=f"hw:c:{key}:{ids[n - 1]}", nxt=f"hw:c:{key}:{ids[(n + 1) % len(ids)]}",
                    back=(texts.HOW_BACK, f"hw:m:{key}:{rh.page_of(n)}"),
                )
            )  # fmt: skip
    return views


def test_every_button_fits_telegrams_limits() -> None:
    """Callback data at most 64 bytes, at most 100 buttons and 8 a row, a caption at most
    1,024 characters and a text at most 4,096: for every list, page and card there is."""
    views = _every_view()
    assert len(views) > 250
    longest = 0
    for view in views:
        rows = (view.buttons or {}).get("inline_keyboard", [])
        assert sum(len(row) for row in rows) <= 100 and all(1 <= len(row) <= 8 for row in rows)
        for b in (b for row in rows for b in row):
            assert ("callback_data" in b) != ("url" in b) and 1 <= len(b["text"]) <= 64
            longest = max(longest, len(b.get("callback_data", "").encode()))
        limit = render_media.CAPTION_MAX if view.picture is not None else 4096
        assert 0 < len(view.text) <= limit
    assert 40 <= longest <= 64  # hw:c:hamstrings:<exercise id>
    assert rh.MAX_ID == 48 and max(len(x.id.encode()) for x in C.exercises.values()) <= rh.MAX_ID
    assert len(f"hw:c:hamstrings:{'x' * rh.MAX_ID}".encode()) == 64  # the longest there can be
    with pytest.raises(ValueError, match="64 bytes"):
        texts.keyboard([("x", "hw:c:hamstrings:" + "é" * 30)])


def test_a_day_with_more_exercises_than_fit_is_cut_not_refused() -> None:
    slots = [(n, "plank") for n in range(1, 200)]
    rows = rh.plan_rows(C, slots)
    assert len(rows) == rh.MAX_ROWS == 40 and rows[-1][0][1] == "hw:x:40"
    long = rh.label("9 · " + "x" * 200)
    assert len(long) == rh.LABEL_MAX and long.endswith("…")


# --- 9. the lists themselves ------------------------------------------------------------------


def test_every_exercise_is_in_a_muscles_list() -> None:
    lists = rh.group_lists(C)
    live = {x.id for x in C.exercises.values() if not x.retired}
    assert len(live) == 172 and set().union(*map(set, lists.values())) == live
    assert set(lists) == {key for key, _ in rh.GROUPS} and all(lists.values())
    for key, ids in lists.items():
        assert len(set(ids)) == len(ids)
        ranks = [C.exercises[i].rank for i in ids]
        assert ranks == sorted(ranks), key  # the most common first
    for x in C.exercises.values():
        for key in rh.groups_of(x):
            assert x.id in lists[key]
    # the three lists that are not a tracked muscle group hold what their name says
    assert {C.exercises[i].pattern for i in lists["cardio"]} == {"cardio"}
    assert {C.exercises[i].pattern for i in lists["mobility"]} == {"mobility"}
    grip = {m for i in lists["grip"] for m in C.exercises[i].primary_muscles}
    assert grip <= {"forearms", "traps"}, grip
    assert rh.group_lists(C) is lists  # built once


def test_a_muscles_word_never_hides_an_exercise_name() -> None:
    """ "how back" opens the list only because no exercise is called "back"."""
    from homehub_fitness.bot import search
    from homehub_fitness.bot.aliases import default_aliases

    index = search.index_for(C, default_aliases())
    for word, key in rh.GROUP_WORDS.items():
        assert key in rh.GROUP_LABELS
        found = search.search(index, word)
        assert not (found.exact and found.ids), (word, found)


# --- 10. nothing typed reaches a log ----------------------------------------------------------


def test_what_is_typed_and_tapped_is_never_logged(
    h: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    caplog.set_level(logging.DEBUG)
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    say(h, ANN, "how Zebulonia sqaut 82.4")
    say(h, ANN, "/how hammer curl")
    press(h, ANN, f"hw:x:{slot}")
    h.tg.fail("editMessageText", 400, description="Bad Request: message is not modified")
    press(h, ANN, "hw:m:chest:0", message_id=850)
    h.tg.fail("deleteMessage", 400, description="Bad Request: message can't be deleted")
    press(h, ANN, "hw:r", message_id=851, photo=True)  # Back from a card older than 48 hours
    for needle in ("Zebulonia", "82.4", "sqaut", "hammer", "Barbell", "bench", "Ann"):
        assert needle not in caplog.text, needle
    assert "telegram editMessageText: 400" in caplog.text  # the method and the code only
    assert "telegram deleteMessage: 400" in caplog.text
