"""Finding the how-to without knowing a command.

The command menu: ``/how`` first in private chats, a short list in groups. The four keys at
the bottom of the private chat (a reply keyboard): they arrive once, each is its command, the
member can hide them, and a group never sees them.

Synthetic people; Telegram is the fake one.
"""

import json
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import COMMANDS, keys
from homehub_fitness.bot.runner import Runner
from homehub_fitness.models import Member
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    GROUP,
    GROUP_ID,
    Call,
    FakeClock,
    FakeTelegram,
    Harness,
    add_member,
    make_runtime,
    setup_owner,
)
from tests.bot.test_preview import member
from tests.bot.test_swaps import ANN, BEN

KEYBOARD = {
    "keyboard": [
        [{"text": "How-to"}, {"text": "Today"}],
        [{"text": "Program"}, {"text": "Progress"}],
    ],
    "resize_keyboard": True,
}
QUIET = ("getUpdates", "answerCallbackQuery")


def did(h: Harness) -> list[Call]:
    return [c for c in h.tg.calls if c.method not in QUIET]


def reply_markup(call: Call) -> dict[str, Any]:
    raw = call.body.get("reply_markup") or {}
    found: dict[str, Any] = json.loads(raw) if isinstance(raw, str) else raw
    return found


def say(h: Harness, who: dict[str, Any], text: str, chat: dict[str, Any] | None = None) -> None:
    h.clock.advance(11)
    h.tg.text(who, text, chat)
    h.step()


def press(h: Harness, who: dict[str, Any], what: str, **kw: Any) -> None:
    h.clock.advance(11)
    h.tg.press(who, what, **kw)
    h.step()


def state(h: Harness, tg: int) -> str | None:
    row = h.member(tg)
    assert row is not None
    return keys.state(row)


def not_offered(h: Harness, member_id: int) -> int:
    """Take the fixtures' mark away: this member has not been offered the keys yet."""
    with h.factory() as db:
        row = db.get(Member, member_id)
        assert row is not None
        row.settings = {k: v for k, v in row.settings.items() if k != keys.KEY}
        db.commit()
    h.refresh()
    h.tg.clear()
    return member_id


def new_member(h: Harness, tg: int, name: str, **kw: Any) -> int:
    """A member with the example profile who has not been offered the keys yet."""
    return not_offered(h, member(h, tg, name, on=False, **kw))


# --- the command menu -------------------------------------------------------------------------


def test_the_menu_has_how_first_in_private_and_a_short_list_in_groups(
    factory: sessionmaker[Session],
) -> None:
    clock = FakeClock()
    tg = FakeTelegram(clock)
    runner = Runner(make_runtime(factory), tg.client, clock, poll_timeout=0)
    assert runner.start(tries=1)
    menus = {
        json.dumps(body.get("scope"), sort_keys=True): [c["command"] for c in body["commands"]]
        for body in tg.sent("setMyCommands")
    }
    private = menus[json.dumps({"type": "all_private_chats"})]
    assert private[:6] == ["how", "program", "today", "tomorrow", "progress", "help"]
    group = menus[json.dumps({"type": "all_group_chats"})]
    assert group == ["help", "undo", "how", "start"] and menus["null"] == group  # anywhere else
    assert len(tg.sent("setMyCommands")) == 3
    described = dict(texts.PRIVATE_COMMANDS)
    assert described["how"] == "How to do an exercise"
    assert set(described) <= set(COMMANDS) and len(described) == len(texts.PRIVATE_COMMANDS)
    assert set(dict(texts.GROUP_COMMANDS)) <= set(COMMANDS)
    for name, text in (*texts.PRIVATE_COMMANDS, *texts.GROUP_COMMANDS):  # Telegram's own rules
        assert name == name.lower() and 1 <= len(name) <= 32 and 1 <= len(text) <= 256
    assert len(texts.PRIVATE_COMMANDS) <= 100


def test_a_menu_telegram_refuses_does_not_stop_the_start(
    factory: sessionmaker[Session],
) -> None:
    clock = FakeClock()
    tg = FakeTelegram(clock)
    tg.fail("setMyCommands", 400, description="Bad Request")
    tg.fail("setMyCommands", 0)
    runner = Runner(make_runtime(factory), tg.client, clock, poll_timeout=0)
    assert runner.start(tries=1)
    assert len(tg.sent("setMyCommands")) == 3  # each one tried


def test_help_names_the_way_without_typing() -> None:
    text = texts.help_text("active", False)
    assert "/how: how to do an exercise" in text and "<code>how squat</code>" in text
    assert "/keys" in text and "/keys off hides them" in text


# --- the keys arrive once ---------------------------------------------------------------------


def test_the_keys_come_with_the_first_use_and_never_again(h: Harness) -> None:
    setup_owner(h)
    new_member(h, ANN_TG, "Ann")
    assert state(h, ANN_TG) is None
    say(h, ANN, "/today")
    today, intro = did(h)
    assert "Today · Mon 30 Nov" in today.body["text"]
    assert intro.method == "sendMessage" and intro.body["text"] == texts.KEYS_INTRO
    assert reply_markup(intro) == KEYBOARD and "is_persistent" not in reply_markup(intro)
    assert "one_time_keyboard" not in reply_markup(intro)  # it stays until removed
    assert "/keys off hides them" in texts.KEYS_INTRO
    assert state(h, ANN_TG) == "on"
    h.tg.clear()
    for text in ("/today", "/how", "/program", "/help", "/start"):
        say(h, ANN, text)
    assert texts.KEYS_INTRO not in [c.body.get("text") for c in did(h)]
    assert not [c for c in did(h) if "keyboard" in reply_markup(c)]


def test_a_tap_on_a_how_to_button_brings_them_too(h: Harness) -> None:
    """Someone who only ever taps (the exercise buttons under the evening's preview) must not
    have to type a command to get the keys."""
    setup_owner(h)
    new_member(h, ANN_TG, "Ann")
    press(h, ANN, "hw:x:1")
    card, intro = did(h)
    assert card.method == "sendPhoto" and intro.body["text"] == texts.KEYS_INTRO
    assert reply_markup(intro) == KEYBOARD and state(h, ANN_TG) == "on"


def test_typed_how_brings_them_and_a_log_or_a_setup_does_not(h: Harness) -> None:
    setup_owner(h)
    new_member(h, ANN_TG, "Ann")
    say(h, ANN, "bench 100x5")
    say(h, ANN, "/privacy")
    say(h, ANN, "/setup")  # a dialog is open now
    say(h, ANN, "/today")
    assert state(h, ANN_TG) is None  # not in the middle of a setup
    assert texts.KEYS_INTRO not in [c.body.get("text") for c in did(h)]
    press(h, ANN, "su:x:-")  # setup cancelled
    h.tg.clear()
    say(h, ANN, "how squat")
    assert [c.body.get("text") for c in did(h)][-1] == texts.KEYS_INTRO
    assert state(h, ANN_TG) == "on"


def test_someone_waiting_is_not_offered_them(h: Harness) -> None:
    setup_owner(h)
    not_offered(h, add_member(h, BEN_TG, "Ben", status="pending"))
    say(h, BEN, "/help")
    say(h, BEN, "/start")
    assert not [c for c in did(h) if reply_markup(c)]
    assert state(h, BEN_TG) is None


def test_a_turn_that_fails_offers_nothing_and_remembers_nothing(
    h: Harness, monkeypatch: Any
) -> None:
    from homehub_fitness.bot.handlers import howto

    setup_owner(h)
    new_member(h, ANN_TG, "Ann")

    def broken(*a: Any, **kw: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(howto, "root", broken)
    say(h, ANN, "/how")
    assert [c.body.get("text") for c in did(h)] == [texts.FAILED]
    assert state(h, ANN_TG) is None  # rolled back with the turn: offered next time


# --- each key is its command ------------------------------------------------------------------


def test_each_key_does_what_its_command_does(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann", on=False)
    for label, command in texts.KEYS:
        h.tg.clear()
        say(h, ANN, f"/{command}")
        typed = [(c.method, c.body.get("text"), reply_markup(c)) for c in did(h)]
        assert typed, command
        for key in (label, label.lower(), f"  {label.upper()} "):
            h.tg.clear()
            say(h, ANN, key)
            assert [(c.method, c.body.get("text"), reply_markup(c)) for c in did(h)] == typed, key
    assert [label for label, _ in texts.KEYS] == ["How-to", "Today", "Program", "Progress"]
    assert {command for _, command in texts.KEYS} <= set(COMMANDS)
    assert keys.command_for("How-to") == ("how", "") and keys.command_for("how to") is None
    assert keys.command_for(None) is None and keys.command_for("") is None


def test_a_keys_word_in_the_group_is_just_a_word(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann", on=False)
    h.tg.clear()
    for label, _ in texts.KEYS:
        say(h, ANN, label, GROUP)
    assert did(h) == []


# --- hiding them ------------------------------------------------------------------------------


def test_keys_off_hides_them_and_keys_brings_them_back(h: Harness) -> None:
    setup_owner(h)
    new_member(h, ANN_TG, "Ann")
    say(h, ANN, "/keys off")
    (off,) = did(h)
    assert off.body["text"] == texts.KEYS_OFF and reply_markup(off) == {"remove_keyboard": True}
    assert state(h, ANN_TG) == "off"
    h.tg.clear()
    for text in ("/today", "/how", "how squat", "/help"):
        say(h, ANN, text)
    press(h, ANN, "hw:r")
    assert not [c for c in did(h) if "keyboard" in reply_markup(c)]  # hidden stays hidden
    assert texts.KEYS_INTRO not in [c.body.get("text") for c in did(h)]
    h.tg.clear()
    say(h, ANN, "/keys")
    (on,) = did(h)
    assert on.body["text"] == texts.KEYS_ON and reply_markup(on) == KEYBOARD
    assert state(h, ANN_TG) == "on"
    h.tg.clear()
    say(h, ANN, "/keys sideways")
    assert [c.body["text"] for c in did(h)] == [texts.KEYS_USAGE] and state(h, ANN_TG) == "on"


def test_a_typed_key_still_works_when_they_are_hidden(h: Harness) -> None:
    setup_owner(h)
    member(h, ANN_TG, "Ann", on=False)
    say(h, ANN, "/keys off")
    h.tg.clear()
    say(h, ANN, "Today")
    assert "Today · Mon 30 Nov" in did(h)[0].body["text"]


# --- never in the group -----------------------------------------------------------------------


def test_the_group_never_gets_a_keyboard(h: Harness) -> None:
    setup_owner(h)
    new_member(h, ANN_TG, "Ann")
    for text in ("/keys", "/keys off", "/how", "/how squat", "/today", "/program", "/help",
                 "/start", "How-to", "bench 100x5"):  # fmt: skip
        say(h, ANN, text, GROUP)
    in_group = [c for c in did(h) if int(c.body.get("chat_id", 0) or 0) == GROUP_ID]
    assert in_group
    for call in in_group:
        assert "keyboard" not in reply_markup(call) and "remove_keyboard" not in reply_markup(call)
        assert call.body.get("text") != texts.KEYS_INTRO
    assert texts.PRIVATE_ONLY in [c.body.get("text") for c in in_group]  # /keys there
    assert COMMANDS["keys"].where == "private"
    # /today and /program asked in the group are answered in private: the keys come there
    private = [c for c in did(h) if int(c.body.get("chat_id", 0) or 0) == ANN_TG]
    assert [c for c in private if reply_markup(c) == KEYBOARD] == []  # not from a group turn


# --- when someone leaves ----------------------------------------------------------------------


def test_the_keys_of_a_member_who_left_go_with_the_first_answer(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    assert state(h, ANN_TG) == "on"
    with h.factory() as db:
        row = db.get(Member, ann)
        assert row is not None
        row.status = "left"
        db.commit()
    h.refresh()
    h.tg.clear()
    say(h, ANN, "Today")
    (gone,) = did(h)
    assert gone.body["text"] == texts.LIMITED and reply_markup(gone) == {"remove_keyboard": True}
    assert state(h, ANN_TG) is None  # back in the group later: offered again
    h.tg.clear()
    say(h, ANN, "Program")
    assert [reply_markup(c) for c in did(h)] == [{}]  # taken away once


def test_a_strangers_stale_key_is_taken_away(h: Harness) -> None:
    """After /forget the member row is gone but the keyboard is still in their chat."""
    setup_owner(h)
    h.tg.clear()
    say(h, BEN, "Today")
    (hint,) = did(h)
    assert hint.body["text"] == texts.HINT_STRANGER
    assert reply_markup(hint) == {"remove_keyboard": True}
    h.clock.advance(700)
    h.tg.clear()
    say(h, BEN, "hello")
    assert [reply_markup(c) for c in did(h)] == [{}]  # only for a key's word
