"""[How to do them] under each ``/program`` day.

Each day
message carries ``phow:<day id>``, which sends that day's cards (the preview's renderer),
once in 5 minutes a member (shared with the preview's button), and only for the
member whose program it is. Above it, one button per exercise
(``tests/bot/test_howto.py``).

Synthetic people; Telegram is the fake one.
"""

import json
from typing import Any

from homehub_fitness.bot import render_preview as rpv
from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import preview as preview_handler
from tests.bot.fake import ANN_TG, BEN_TG, GROUP, Harness, setup_owner
from tests.bot.test_preview import member, sent_preview
from tests.bot.test_swaps import ANN, BEN, program, say

CARD_METHODS = ("sendPhoto", "sendMessage")


def _markup(body: dict[str, Any]) -> list[tuple[str, str]]:
    markup = body.get("reply_markup") or {"inline_keyboard": []}
    if isinstance(markup, str):
        markup = json.loads(markup)
    return [
        (b["text"], b.get("callback_data", "")) for row in markup["inline_keyboard"] for b in row
    ]


def _cards(h: Harness, chat_id: int) -> list[dict[str, Any]]:
    return [b for m in CARD_METHODS for b in h.tg.sent(m, chat_id)]


def _press(h: Harness, who: dict[str, Any], data: str, **kw: Any) -> None:
    h.clock.advance(4)
    h.tg.press(who, data, **kw)
    h.step()


def test_each_program_day_has_how_to_do_them_and_the_reply_ends_with_the_hint(
    h: Harness,
) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    p = program(h, ann)
    h.tg.clear()
    say(h, ANN, "/program")
    sent = h.tg.sent("sendMessage", ANN_TG)
    days = sent[1:]  # the header, then one message per day
    assert len(days) == len(p["days"])
    for body, day in zip(days, p["days"], strict=True):
        assert _markup(body)[-1] == (rpv.HOW, f"phow:{day['id']}")  # last, under the exercises
        assert len(_markup(body)) == len(day["slots"]) + 1
    assert days[-1]["text"].endswith(f"<i>{texts.PROGRAM_HOW_HINT}</i>")
    assert all(texts.PROGRAM_HOW_HINT not in b["text"] for b in days[:-1])
    assert texts.PROGRAM_HOW_HINT == "Tap an exercise to see how to do it."


def test_how_to_do_them_sends_that_days_cards(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    day = program(h, ann)["days"][0]
    h.tg.clear()
    _press(h, ANN, f"phow:{day['id']}")
    cards = _cards(h, ANN_TG)
    assert len(cards) == len(day["slots"])
    for card, slot in zip(cards, day["slots"], strict=True):
        text = str(card.get("caption") or card.get("text"))
        assert slot["name_en"] in text  # the card's own heading
        assert ("Swap", f"sw:{slot['id']}") in _markup(card)
    assert any("caption" in c for c in cards)  # pictures, not only words


def test_only_the_member_whose_program_it_is(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    member(h, BEN_TG, "Ben", on=False)
    day = program(h, ann)["days"][0]
    h.tg.clear()
    _press(h, BEN, f"phow:{day['id']}")
    assert h.tg.answers()[-1] == texts.NOT_YOURS
    _press(h, ANN, f"phow:{day['id']}", chat=GROUP)  # a group message: private only
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    _press(h, ANN, "phow:999999")
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    assert _cards(h, ANN_TG) == [] and _cards(h, BEN_TG) == []


def test_a_day_of_an_earlier_program_says_it_changed(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    old = program(h, ann)["days"][0]
    say(h, ANN, "/program new")
    assert program(h, ann)["days"][0]["id"] != old["id"]
    h.tg.clear()
    _press(h, ANN, f"phow:{old['id']}")
    assert h.tg.answers()[-1] == texts.PROGRAM_GONE
    assert _cards(h, ANN_TG) == []


def test_once_in_five_minutes_shared_with_the_preview(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    row, summary = sent_preview(h, ann, ANN_TG)
    day = program(h, ann)["days"][0]
    h.tg.clear()
    for _ in range(5):
        h.tg.press(ANN, f"phow:{day['id']}")
    h.step()
    first = len(_cards(h, ANN_TG))
    assert first == len(day["slots"])  # one day's cards, not five times over
    assert h.tg.answers().count(texts.SENT_A_MOMENT_AGO) == 4
    _press(h, ANN, f"pv:how:{row.id}", message_id=summary)  # the same limit
    assert h.tg.answers()[-1] == texts.SENT_A_MOMENT_AGO
    assert len(_cards(h, ANN_TG)) == first
    h.clock.advance(preview_handler.HOW_EVERY)
    _press(h, ANN, f"phow:{day['id']}")
    assert len(_cards(h, ANN_TG)) == 2 * first
