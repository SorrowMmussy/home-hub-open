"""People stay apart in the bot: every command and button, sent by another Hub person.

Two Hub people, Ann and Ben, each seeded through the Hub API and linked to a Telegram id with a
link code made in the Hub; Zoe is the fitness owner with the group; Eve is a stranger. Ann first
uses the bot so that her messages carry buttons with her ids (an Undo, a swap, a preview, a
watch file, the owner's email approval). Then Ben sends every command and presses every button
the router knows (a recorder fails the test for one that never ran), his own and Ann's button
data in his chat and in the group. Ann's data must not move, nothing Ben is sent holds Ann's
tag, the group sees no data of anyone, and Eve's updates write nothing at all.

Telegram is the fake one, the mail goes to a recording fake mailer, the socket guard stays on.
"""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from homehub.testing import add_user, client_for
from sqlalchemy import select

from homehub_fitness.bot import limits, router, texts
from homehub_fitness.bot.handlers import BUTTONS, COMMANDS
from homehub_fitness.models import (
    Base,
    BotAction,
    DeviceActivity,
    PreviewRow,
    Program,
    ProgramDay,
    ProgramSlot,
    Workout,
)
from homehub_fitness.services import emails, members
from tests import fit_builder as fb
from tests.api.test_family_isolation import API, family_app, seed
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    BOT_NAME,
    EVE_TG,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    Harness,
    add_member,
    setup_owner,
    user,
)
from tests.bot.test_email import FakeMailer, mail_harness
from tests.family import core_user_id, member_id_of, member_snapshot

ANN, BEN, EVE, ZOE = user(ANN_TG, "Ann"), user(BEN_TG, "Ben"), user(EVE_TG, "Eve"), user(OWNER_TG)
ANN_TAG, BEN_TAG = "ANN-91c4", "BOB-7f3a"
TUE_16 = datetime(2026, 12, 1, 16, 0)  # 18:00 in Vilnius, the evening before Lower A
JPEG = b"\xff\xd8\xff\xe0" + b"synthetic-photo" * 40
EXERCISE = "bench-press"

# Arguments for the commands that take one (``{a}``: Ann's member id).
ARGS = {
    "link": "ABC-DEF-GHJ",
    "approve": "{a}",
    "decline": "{a}",
    "remove": "{a}",
    "how": EXERCISE,
    "export": "",
    "email": "",
    "journal": "",
}


@dataclass
class Recorder:
    """Which command, button, text, dialog and edit handlers ran (by their table's name)."""

    ran: set[str] = field(default_factory=set)

    def wrap(self, name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        def run(*args: Any, **kwargs: Any) -> Any:
            self.ran.add(name)
            return fn(*args, **kwargs)

        return run


def _record(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    rec = Recorder()
    for name, spec in list(COMMANDS.items()):
        monkeypatch.setitem(COMMANDS, name, replace(spec, run=rec.wrap(f"/{name}", spec.run)))
    for name, bspec in list(BUTTONS.items()):
        monkeypatch.setitem(BUTTONS, name, replace(bspec, run=rec.wrap(f"{name}:", bspec.run)))
    texts = [rec.wrap(f"text {fn.__module__}.{fn.__name__}", fn) for fn in router.TEXT_HANDLERS]
    monkeypatch.setattr(router, "TEXT_HANDLERS", texts)
    edits = [rec.wrap(f"edit {fn.__module__}.{fn.__name__}", fn) for fn in router.EDIT_HANDLERS]
    monkeypatch.setattr(router, "EDIT_HANDLERS", edits)
    dialogs = {k: rec.wrap(f"dialog {k}", fn) for k, fn in router.DIALOGS.items()}
    monkeypatch.setattr(router, "DIALOGS", dialogs)
    return rec


def _expected() -> set[str]:
    return (
        {f"/{n}" for n in COMMANDS}
        | {f"{n}:" for n in BUTTONS}
        | {f"text {fn.__module__}.{fn.__name__}" for fn in router.TEXT_HANDLERS}
        | {f"edit {fn.__module__}.{fn.__name__}" for fn in router.EDIT_HANDLERS}
        | {f"dialog {k}" for k in router.DIALOGS}
    )


# ---------------------------------------------------------------------------------------------
# The world


@dataclass
class World:
    app: FastAPI
    h: Harness
    mailer: FakeMailer
    ann: int  # member ids
    ben: int


def say(
    h: Harness, who: dict[str, Any], text: str, chat: dict[str, Any] | None = None, gap: float = 4
) -> Any:
    h.clock.advance(gap)
    update = h.tg.text(who, text, chat)
    h.step()
    return update


def press(
    h: Harness, who: dict[str, Any], data: str, chat: dict[str, Any] | None = None, gap: float = 4
) -> None:
    h.clock.advance(gap)
    h.tg.press(who, data, chat)
    h.step()


def buttons_in(h: Harness, chat_id: int, since: int = 0) -> list[str]:
    """Every button's callback data the bot sent or edited into that chat, in order."""
    out: list[str] = []
    for c in h.tg.calls[since:]:
        if int(c.body.get("chat_id", 0) or 0) != chat_id:
            continue
        markup = c.body.get("reply_markup")
        if isinstance(markup, str):
            markup = json.loads(markup)
        for row in (markup or {}).get("inline_keyboard", []):
            out += [b["callback_data"] for b in row if b.get("callback_data")]
    return out


def sent_to(h: Harness, chat_id: int, since: int = 0) -> Iterator[bytes]:
    """Everything that went to a chat: bodies (text, captions, buttons) and file bytes."""
    for c in h.tg.calls[since:]:
        if int(c.body.get("chat_id", 0) or 0) == chat_id:
            yield json.dumps(c.body, ensure_ascii=False).encode()
            yield from c.files.values()


def _link(app: FastAPI, h: Harness, username: str, who: dict[str, Any]) -> None:
    h.clock.advance(4)
    app.state.family_clock.now = h.clock.now()  # the Hub's clock and the bot's agree
    with client_for(app, username) as c:
        r = c.post(f"{API}/group/link-code")
        assert r.status_code == 201, r.text
        code = r.json()["code"]
    say(h, who, f"/link {code}")
    h.tg.in_chat[(GROUP_ID, who["id"])] = "member"
    h.refresh()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    # The walk sends more than a day's flood allowance (300 updates; its own tests cover it).
    monkeypatch.setattr(limits, "MEMBER_PER_DAY", 100_000)
    app = family_app(tmp_path)
    add_user(app, "zoe", role="owner")
    for name, tag in (("ann", ANN_TAG), ("ben", BEN_TAG)):
        add_user(app, name)
        with client_for(app, name) as c:
            seed(c, tag)
    h, mailer = mail_harness(app.state.session_factory)
    setup_owner(h, core_user_id=core_user_id(app, "zoe"))
    _link(app, h, "ann", ANN)
    _link(app, h, "ben", BEN)
    ann, ben = member_id_of(app, "ann"), member_id_of(app, "ben")
    assert ann is not None and ben is not None
    for who in (ANN, BEN):  # the sharing questions after /link
        for data in [b for b in buttons_in(h, who["id"]) if b.startswith("share:")][:1]:
            press(h, who, data)
            press(h, who, "share:r1w0")
    with h.factory() as db:
        for m in (ann, ben):
            row = members.get(db, m)
            assert row is not None and row.status == "active" and row.tg_user_id is not None
    return World(app, h, mailer, ann, ben)


# ---------------------------------------------------------------------------------------------
# Ann leaves buttons with her ids


def _ann_uses_the_bot(w: World) -> list[str]:
    h = w.h
    start = len(h.tg.calls)
    say(h, ANN, f"journal: {ANN_TAG} slept well")
    say(h, ANN, "bench 60x8")
    say(h, ANN, "81.2 kg", GROUP)
    h.clock.advance(4)
    h.tg.photo(ANN, JPEG, caption=f"progress {ANN_TAG}", unique="ann-photo")
    h.step()
    for data in [b for b in buttons_in(h, ANN_TG, start) if b.startswith("psave:")]:
        press(h, ANN, data)
    fit = fb.strength(datetime(2026, 11, 30, 6, 2))
    h.clock.advance(4)
    h.tg.document(ANN, fit)
    h.step()
    say(h, ANN, "/swap")
    for verb in ("swd:", "sw:", "swp:"):
        found = [b for b in buttons_in(h, ANN_TG, start) if b.startswith(verb)]
        if found:
            press(h, ANN, found[0])
    h.clock.advance((TUE_16 - h.clock.now()).total_seconds())  # tomorrow is Lower A
    say(h, ANN, "/tomorrow")
    press(h, ANN, "pv:s:on")
    press(h, ANN, "pv:s:now")  # the session now: a preview row with its own buttons
    for text in ("/plan", "/privacy", "/level", "/swaps", "/photos", "/credits"):
        say(h, ANN, text)
    say(h, ANN, f"/how {EXERCISE}")
    say(h, ANN, "/email")
    press(h, ANN, f"em:a:{emails.EMAIL_CONSENT_VERSION}")
    say(h, ANN, f"x.{ANN_TAG}@example.org")
    say(h, ANN, "/setup")  # left open: her dialog row stays
    return buttons_in(h, ANN_TG, start) + buttons_in(h, OWNER_TG, start)


def _ann_ids(w: World) -> list[str]:
    """Button data crafted with every id of Ann's the buttons carry."""
    with w.h.factory() as db:
        actions = list(db.scalars(select(BotAction.id).where(BotAction.user_id == w.ann)))
        previews = list(db.scalars(select(PreviewRow.id).where(PreviewRow.user_id == w.ann)))
        activities = list(
            db.scalars(select(DeviceActivity.id).where(DeviceActivity.user_id == w.ann))
        )
        workouts = list(db.scalars(select(Workout.id).where(Workout.user_id == w.ann)))
        programs = select(Program.id).where(Program.user_id == w.ann)
        days = list(db.scalars(select(ProgramDay.id).where(ProgramDay.program_id.in_(programs))))
        slots = list(db.scalars(select(ProgramSlot.id).where(ProgramSlot.program_day_id.in_(days))))
    assert actions and previews and activities and workouts and days and slots
    a = w.ann
    out = [f"approve:{a}", f"decline:{a}", f"em:ok:{a}:", f"em:no:{a}:", "forget:1", "join:ok"]
    for x in actions:
        out += [f"undo:{x}", f"pick:{x}:0", f"psave:{x}", f"pskip:{x}", f"pundo:{x}"]
        out += [f"swp:{x}:0", f"swu:{x}", f"wt:n:{x}", f"wt:y:{x}"]
    for x in previews:
        out += [f"pv:how:{x}", f"pv:swap:{x}", f"pv:back:{x}"]
    for x in activities:
        out += [f"wt:d:{x}", f"wt:x:{x}"] + [f"wt:m:{x}:{wid}" for wid in workouts]
    out += [f"eff:{wid}:5" for wid in workouts]  # how hard Ann's session was
    out += [f"swd:{x}" for x in days] + [f"sw:{x}" for x in slots] + [f"phow:{x}" for x in days]
    # Ann's exercise buttons, her cards' way on, her days in the picker
    out += [f"hw:x:{x}" for x in slots] + [f"hw:o:{x}" for x in slots] + [f"hw:d:{x}" for x in days]
    out += ["hw:r", "hw:w", "hw:m", "hw:m:chest:0", f"hw:c:chest:{EXERCISE}", "hw:s", "hw:n"]
    out += [f"how:{EXERCISE}", f"cred:{EXERCISE}", "rcp:2026-12-01:lunch", "pday:2026-12-01"]
    return out


# ---------------------------------------------------------------------------------------------
# Ben walks everything


def _ben_walks(w: World, ann_data: list[str]) -> None:
    h, a = w.h, w.ann
    logged = say(h, BEN, "bench 70x5")
    h.clock.advance(4)
    h.tg.edit(logged, "bench 72.5x5")
    h.step()
    say(h, BEN, f"journal: {BEN_TAG} fine")
    say(h, BEN, "bench 80x5", GROUP)
    say(h, BEN, "80.1 kg", GROUP)
    say(h, BEN, f"@{BOT_NAME} what is today", GROUP)
    h.clock.advance(4)
    h.tg.photo(BEN, JPEG, caption=f"progress {BEN_TAG}", unique="ben-photo")
    h.step()
    h.clock.advance(4)
    h.tg.document(BEN, fb.strength(datetime(2026, 11, 30, 6, 2)))
    h.step()
    # The setup dialog takes a typed answer; the email dialog takes the address, then the code.
    say(h, BEN, "/setup")
    say(h, BEN, "hello")
    say(h, BEN, "/email")
    press(h, BEN, f"em:a:{emails.EMAIL_CONSENT_VERSION}")
    say(h, BEN, f"y.{BEN_TAG}@example.net")
    owner_ok = [b for b in buttons_in(h, OWNER_TG) if b.startswith(f"em:ok:{w.ben}:")]
    assert owner_ok
    press(h, ZOE, owner_ok[-1])
    codes = [i for i in w.mailer.sent if i.to == f"y.{BEN_TAG}@example.net"]
    say(h, BEN, "123 456")  # a wrong code still reaches the code handler
    _ = codes
    # Every command, in private and in the group.
    for name in COMMANDS:
        if name == "forget":
            continue
        args = ARGS.get(name, "").format(a=a)
        say(h, BEN, f"/{name} {args}".strip())
        say(h, BEN, f"/{name}@{BOT_NAME} {args}".strip(), GROUP)
    # His own buttons (Forget last), then Ann's data, in his chat and in the group.
    own = [b for b in dict.fromkeys(buttons_in(h, BEN_TG)) if not b.startswith("forget:")]
    for data in own:
        press(h, BEN, data)
    for data in dict.fromkeys(ann_data):
        if data.startswith("forget:"):
            continue
        press(h, BEN, data)
        press(h, BEN, data, GROUP)
    say(h, BEN, "/forget")
    for data in [b for b in buttons_in(h, BEN_TG) if b.startswith("forget:")]:
        press(h, BEN, data)


def _dump(w: World) -> dict[str, list[tuple[Any, ...]]]:
    """Every fitness table, whole (the bot's start-up and offset row aside)."""
    out: dict[str, list[tuple[Any, ...]]] = {}
    with w.h.factory() as db:
        for t in Base.metadata.sorted_tables:
            if t.name == "fitness_bot_state":
                continue
            rows = db.execute(select(t).order_by(*t.primary_key.columns)).all()
            out[t.name] = [tuple(r) for r in rows]
    return out


def test_every_handler_as_another_person_leaves_ann_alone(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, h = world, world.h
    ann_data = _ann_uses_the_bot(w) + _ann_ids(w)
    before = member_snapshot(w.app, w.ann)
    assert before["fitness_journal"] and before["fitness_photos"] and before["photo files"]
    expected = _expected()
    rec = _record(monkeypatch)
    mark = len(h.tg.calls)

    _ben_walks(w, ann_data)

    missing = sorted(expected - rec.ran)
    assert not missing, f"handlers never exercised: {missing}"
    assert member_snapshot(w.app, w.ann) == before
    for chunk in sent_to(h, BEN_TG, mark):
        assert ANN_TAG.encode() not in chunk
    assert not list(sent_to(h, ANN_TG, mark)), "Ben's updates reached Ann's chat"
    for item in w.mailer.sent:
        assert ANN_TAG not in item.message.as_string() or item.to.startswith("x.")
    # The group: pointers to the private chat, the help, the reply to Ben's own lift posted
    # there (with its record, if any), his own Undo; no edits, no one's settings or numbers.
    group = [c for c in h.tg.calls[mark:] if int(c.body.get("chat_id", 0) or 0) == GROUP_ID]
    assert {c.method for c in group} <= {"sendMessage", "setMessageReaction"}
    fixed = {texts.PRIVATE_ONLY, texts.SENT_PRIVATE, texts.OPEN_PRIVATE, texts.UNDONE}
    fixed.add(texts.HOW_IN_GROUP)  # /how there: one line and the link to the private chat
    for c in group:
        text = str(c.body.get("text", ""))
        if c.method == "sendMessage":
            assert (
                text in fixed
                or text == texts.help_text("active", False)
                or (text.startswith("Logged: Barbell bench press 80 kg × 5"))
            ), text[:40]
    for chunk in sent_to(h, GROUP_ID, mark):
        assert ANN_TAG.encode() not in chunk and BEN_TAG.encode() not in chunk


def test_a_stranger_writes_nothing(world: World) -> None:
    w, h = world, world.h
    ann_data = _ann_uses_the_bot(w) + _ann_ids(w)
    before = _dump(w)
    mark = len(h.tg.calls)
    gap = 7  # a stranger gets 10 updates a minute; slower, so every one is read
    for name in COMMANDS:
        say(h, EVE, f"/{name} {ARGS.get(name, '').format(a=w.ann)}".strip(), gap=gap)
        say(h, EVE, f"/{name}@{BOT_NAME}", GROUP, gap=gap)
    say(h, EVE, "bench 100x5", gap=gap)
    say(h, EVE, "80 kg", GROUP, gap=gap)
    for data in dict.fromkeys(ann_data):
        if data.startswith("join:"):  # joining is the one write a stranger may start
            continue
        press(h, EVE, data, gap=gap)
        press(h, EVE, data, GROUP, gap=gap)
    assert _dump(w) == before
    for chunk in sent_to(h, EVE_TG, mark):
        assert ANN_TAG.encode() not in chunk
    # In the group a stranger gets the one greeting with the private-chat button, nothing else.
    group = [c for c in h.tg.calls[mark:] if c.method == "sendMessage"]
    group = [c for c in group if int(c.body["chat_id"]) == GROUP_ID]
    assert [c.body["text"] for c in group] == [texts.greet("Eve")]


def test_a_private_button_on_a_group_message_does_nothing(h: Harness) -> None:
    """Only Undo, the "which did you mean" choice and the owner's Approve and Decline live on
    group messages. A crafted press of any other verb there is "expired": before, ``priv:``
    edited the group message into the presser's own sharing settings."""
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    with h.factory() as db:
        row = members.get(db, ann)
        assert row is not None
        settings = dict(row.settings)
    h.tg.clear()
    group_ok = {n for n, b in BUTTONS.items() if b.where == "any"}
    assert group_ok == {"join", "undo", "pick", "approve", "decline"}
    for verb in sorted(set(BUTTONS) - group_ok):
        press(h, ANN, f"{verb}:announce_prs", GROUP)
    assert [c.method for c in h.tg.calls if c.method != "getUpdates"] == ["answerCallbackQuery"] * (
        len(BUTTONS) - len(group_ok)
    )
    assert set(h.tg.answers()) == {texts.EXPIRED_BUTTON}
    with h.factory() as db:
        row = members.get(db, ann)
        assert row is not None and row.settings == settings
