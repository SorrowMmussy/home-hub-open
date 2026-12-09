"""Insights in Telegram.

Synthetic people only; Telegram is the fake one and the socket guard stays on. The clock starts
on Monday 30 Nov 2026, 07:30 UTC: 09:30 in Vilnius, 07:30 in London. Ann has the demo seed
(four weeks of finished sessions and 35 days of weigh-ins before that Monday); Ben has only the
example profile, in London.
"""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from homehub_fitness.bot import render_insights as rin
from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import BUTTONS, COMMANDS
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.demo import seed_demo
from homehub_fitness.models import Notify, PreviewRow, Suggestion, Workout
from homehub_fitness.schemas import NotifyIn, ProfileIn
from homehub_fitness.services import insights, notify, profile
from homehub_fitness.services.common import FitnessError, require_profile
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    EVE_TG,
    GROUP,
    GROUP_ID,
    Harness,
    add_member,
    user,
)
from tests.conftest import EXAMPLE

ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
EVE = user(EVE_TG, "Eve")
LAST_MONDAY = date(2026, 11, 23)


def at(h: Harness, when: datetime) -> None:
    seconds = (when - h.clock.now()).total_seconds()
    assert seconds >= 0, "the clock only moves forward"
    h.clock.advance(seconds)


def opt(h: Harness, member_id: int, **fields: Any) -> None:
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        notify.put(ctx, NotifyIn(**fields))


def demo(h: Harness, tg: int, name: str, monkeypatch: pytest.MonkeyPatch, **fields: Any) -> int:
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "30")
    member_id = add_member(h, tg, name, "active")
    with h.factory() as db:
        seed_demo(db, member_id, default_catalog(), h.runner.bot.today(), log=lambda _l: None)
    if fields:
        opt(h, member_id, **fields)
    return member_id


def plain(h: Harness, tg: int, name: str, **fields: Any) -> int:
    member_id = add_member(h, tg, name, "active")
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        profile.setup(ctx, ProfileIn(**EXAMPLE))
    if fields:
        opt(h, member_id, **fields)
    return member_id


def rows(h: Harness, member_id: int, channel: str) -> list[PreviewRow]:
    with h.factory() as db:
        return list(
            db.scalars(
                select(PreviewRow)
                .where(PreviewRow.user_id == member_id, PreviewRow.channel == channel)
                .order_by(PreviewRow.id)
            ).all()
        )


def recaps(h: Harness, chat_id: int) -> list[dict[str, Any]]:
    return [b for b in h.tg.sent("sendMessage", chat_id) if "<b>Last week</b>" in b["text"]]


def markup(body: dict[str, Any]) -> list[str]:
    found = body.get("reply_markup") or {"inline_keyboard": []}
    if isinstance(found, str):
        found = json.loads(found)
    return [b.get("callback_data") or b.get("url") for row in found["inline_keyboard"] for b in row]


def press(h: Harness, who: dict[str, Any], data: str, **kw: Any) -> None:
    h.clock.advance(4)
    h.tg.press(who, data, **kw)
    h.step()


def say(h: Harness, who: dict[str, Any], text: str, chat: dict[str, Any] | None = None) -> None:
    h.clock.advance(4)
    h.tg.text(who, text, chat)
    h.step()


def ann_insights(h: Harness, member_id: int, weeks: int = 8) -> dict[str, Any]:
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        return insights.insights(ctx, require_profile(ctx), weeks)


# --- the commands are registered as the plan says ------------------------------------------------


def test_commands_and_buttons_are_private() -> None:
    assert COMMANDS["progress"].where == COMMANDS["recap"].where == "private"
    assert BUTTONS["ins"].where == BUTTONS["eff"].where == "private"
    assert ("progress", "Your strength, sets and effort") in texts.COMMANDS
    assert any(name == "recap" for name, _ in texts.COMMANDS)


# --- /progress shows the API's numbers ----------------------------------------------------


def test_bot_progress_equals_the_api(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch)
    say(h, ANN, "/progress")
    (text,) = h.tg.texts(ANN_TG)[-1:]
    out = ann_insights(h, ann)  # what GET /progress/insights answers for her
    assert out["strength"]
    for row in out["strength"]:
        assert rin.strength_line(row) in text
        if row["unit"] == "kg":
            assert f"{rin.whole(row['now'])} kg est. 1RM" in text
    planned = out["as_planned"]
    assert f"{planned['as_planned']} of the last {planned['weeks']}" in text
    for g in rin.below(out["volume"]["groups"]):
        assert f"{g['id']} {rin.sets_text(g['avg'])}" in text
    assert "missed" not in text and "streak" not in text
    say(h, ANN, "/progress 12")
    assert "last 12 weeks" in h.tg.texts(ANN_TG)[-1]
    say(h, ANN, "/progress", GROUP)  # a group gets a pointer to the private chat, no numbers
    assert not any("est. 1RM" in t for t in h.tg.texts(GROUP_ID))


def test_progress_needs_setup(h: Harness) -> None:
    add_member(h, EVE_TG, "Eve", "active")
    say(h, EVE, "/progress")
    assert h.tg.texts(EVE_TG)[-1] == texts.NEED_SETUP


# --- the Monday recap ---------------------------------------------------------------------


def test_recap_once_per_week_at_the_members_time(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch, recap=True)
    ben = demo(h, BEN_TG, "Ben", monkeypatch, recap=True, tz="Europe/London")
    h.step()  # 09:30 in Vilnius: Ann's is due; 07:30 in London: Ben's is not yet
    (sent,) = recaps(h, ANN_TG)
    assert recaps(h, BEN_TG) == []
    assert sent["text"].startswith("<b>Last week</b> (23–29 Nov): 4 of 4 sessions")
    assert len(sent["text"].split("\n")) <= rin.MAX_LINES
    (row,) = rows(h, ann, insights.RECAP)
    assert (row.for_date, row.state) == (LAST_MONDAY, "sent")
    at(h, datetime(2026, 11, 30, 8, 0))  # 08:00 in London
    h.step()
    assert len(recaps(h, BEN_TG)) == 1
    for _ in range(3):  # later scans that Monday send nothing more
        h.clock.advance(3600)
        h.step()
    assert len(recaps(h, ANN_TG)) == len(recaps(h, BEN_TG)) == 1
    at(h, datetime(2026, 12, 2, 8, 0))  # Wednesday: no recap day
    h.step()
    assert len(recaps(h, ANN_TG)) == 1
    # the next Monday: that week had no session and no weigh-in, so it is silent (decided once)
    at(h, datetime(2026, 12, 7, 7, 0))  # 09:00 in Vilnius
    h.step()
    assert len(recaps(h, ANN_TG)) == 1
    states = [(r.for_date, r.state, r.reason) for r in rows(h, ann, insights.RECAP)]
    assert states == [(LAST_MONDAY, "sent", None), (date(2026, 11, 30), "skipped", "empty")]
    assert len(rows(h, ben, insights.RECAP)) == 1  # 07:00 in London: not yet
    at(h, datetime(2026, 12, 7, 8, 0))
    h.step()
    assert [r.state for r in rows(h, ben, insights.RECAP)] == ["sent", "skipped"]


def test_recap_is_silent_after_an_empty_week(h: Harness) -> None:
    eve = plain(h, EVE_TG, "Eve", recap=True)
    h.step()
    assert recaps(h, EVE_TG) == []
    assert not h.tg.sent("sendMessage", EVE_TG)
    (row,) = rows(h, eve, insights.RECAP)
    assert (row.state, row.reason) == ("skipped", "empty")
    say(h, EVE, "/recap now")
    assert h.tg.texts(EVE_TG)[-1] == rin.NOTHING


def test_recap_is_off_until_asked_and_stops_with_the_preview_switch(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch)
    h.step()
    assert recaps(h, ANN_TG) == [] and rows(h, ann, insights.RECAP) == []
    runtime = h.runner.bot.runtime
    h.runner.bot.runtime = replace(runtime, config=replace(runtime.config, preview="off"))
    opt(h, ann, recap=True)
    h.clock.advance(120)
    h.step()
    assert recaps(h, ANN_TG) == [] and rows(h, ann, insights.RECAP) == []
    h.runner.bot.runtime = runtime
    h.clock.advance(120)
    h.step()
    assert len(recaps(h, ANN_TG)) == 1


def test_recap_never_names_another_member(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    demo(h, ANN_TG, "Ann", monkeypatch, recap=True)
    ben = plain(h, BEN_TG, "Ben", recap=True)
    with h.factory() as db:  # Ben weighed in last week: his recap is not empty
        ctx = h.runner.runtime.ctx_for(db, ben, today=h.runner.bot.today(), now=h.clock.now)
        from homehub_fitness.services.progress import put_weight

        put_weight(ctx, LAST_MONDAY + timedelta(days=2), 79.5)
    h.step()
    (a,) = recaps(h, ANN_TG)
    (b,) = recaps(h, BEN_TG)
    for text in (a["text"], b["text"]):
        assert "Ann" not in text and "Ben" not in text and "Alice" not in text
    assert b["text"].startswith("<b>Last week</b> (23–29 Nov): no session logged · weighed in")
    assert "Strength" not in b["text"]  # Ben's own: no lift of Ann's
    assert not h.tg.sent("sendMessage", GROUP_ID)  # never in the group
    assert all(int(c["chat_id"]) > 0 for c in h.tg.sent("sendMessage"))


def test_recap_command_and_buttons(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch)
    say(h, ANN, "/recap")
    view = h.tg.sent("sendMessage", ANN_TG)[-1]
    assert "<b>Weekly recap</b>: off" in view["text"]
    assert markup(view) == ["ins:recap:on", "ins:effort:on", "ins:now"]
    press(h, ANN, "ins:recap:on")
    press(h, ANN, "ins:effort:on")
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None and (n.recap, n.ask_effort, n.preview) == (True, True, "off")
    edited = h.tg.sent("editMessageText", ANN_TG)[-1]
    assert markup(edited) == ["ins:recap:off", "ins:effort:off", "ins:now"]
    press(h, ANN, "ins:now")
    assert len(recaps(h, ANN_TG)) == 1  # at once, with no row (the Monday one keeps its own)
    say(h, ANN, "/recap off")
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None and n.recap is False
    say(h, ANN, "/recap later")
    assert h.tg.texts(ANN_TG)[-1] == texts.RECAP_USAGE
    press(h, ANN, "ins:bogus:on")
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON


# --- the effort question ----------------------------------------------------------------


def test_effort_question_once_and_only_when_asked_for(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch, ask_effort=True)
    demo(h, BEN_TG, "Ben", monkeypatch)  # the question is off for Ben
    at(h, datetime(2026, 11, 30, 15, 0))  # 17:00 in Vilnius
    say(h, ANN, "bench 60x8")
    say(h, BEN, "bench 60x8")
    at(h, datetime(2026, 11, 30, 15, 44))
    h.step()
    assert not [t for t in h.tg.texts(ANN_TG) if t.startswith("How hard")]
    at(h, datetime(2026, 11, 30, 15, 46))  # 45 minutes after the last log
    h.step()
    asked = [b for b in h.tg.sent("sendMessage", ANN_TG) if b["text"].startswith("How hard")]
    assert len(asked) == 1
    with h.factory() as db:
        w = db.scalar(
            select(Workout).where(Workout.user_id == ann, Workout.date == date(2026, 11, 30))
        )
        assert w is not None and w.rpe is None
        wid = w.id
    assert markup(asked[0]) == [f"eff:{wid}:{n}" for n in range(1, 11)]
    assert not [t for t in h.tg.texts(BEN_TG) if t.startswith("How hard")]
    # Ben presses Ann's button (a crafted press): nothing is written
    press(h, BEN, f"eff:{wid}:3")
    assert h.tg.answers()[-1] == texts.NOT_YOURS
    press(h, ANN, f"eff:{wid}:7")
    assert h.tg.texts(ANN_TG)[-1] == rin.effort_saved(7, "Upper A")
    with h.factory() as db:
        w = db.get(Workout, wid)
        assert w is not None and w.rpe == 7
    # more lifts that day, more scans: the day is asked once
    say(h, ANN, "row 50x10")
    for _ in range(3):
        h.clock.advance(1800)
        h.step()
    assert len([t for t in h.tg.texts(ANN_TG) if t.startswith("How hard")]) == 1
    (row,) = rows(h, ann, insights.EFFORT)
    assert (row.for_date, row.state) == (date(2026, 11, 30), "sent")
    press(h, ANN, f"eff:{wid}:11")
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON


def test_effort_question_skips_an_answered_session(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch, ask_effort=True)
    at(h, datetime(2026, 11, 30, 15, 0))
    say(h, ANN, "bench 60x8")
    with h.factory() as db:  # answered in the Hub's finish dialog meanwhile
        w = db.scalar(
            select(Workout).where(Workout.user_id == ann, Workout.date == date(2026, 11, 30))
        )
        assert w is not None
        w.rpe = 6
        db.commit()
    at(h, datetime(2026, 11, 30, 16, 0))
    h.step()
    assert not [t for t in h.tg.texts(ANN_TG) if t.startswith("How hard")]
    assert rows(h, ann, insights.EFFORT) == []


def test_switching_on_needs_telegram(h: Harness) -> None:
    from homehub_fitness.services import members

    with h.factory() as db:
        hub = members.for_core_user(db, 2, h.clock.now())
        db.commit()
        ctx = h.runner.runtime.ctx_for(db, hub.id, today=h.runner.bot.today(), now=h.clock.now)
        for field in ("recap", "ask_effort"):
            with pytest.raises(FitnessError) as raised:
                notify.put(ctx, NotifyIn(**{field: True}))
            assert raised.value.code == "no_telegram"
        notify.put(ctx, NotifyIn(recap=False))  # off is always allowed


# --- the level question -----------------------------------------------------------------


def beginner(h: Harness, member_id: int) -> None:
    """The demo member as a Beginner with 12 training weeks of 2 finished sessions each, the
    last week (23 to 29 Nov) among them."""
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        require_profile(ctx).experience = "new"
        for k in range(1, 9):  # 8 more weeks before the demo's 4
            monday = LAST_MONDAY - timedelta(weeks=3 + k)
            for day in (monday, monday + timedelta(days=2)):
                moment = datetime(day.year, day.month, day.day, 17)
                db.add(
                    Workout(
                        user_id=member_id, date=day, kind="strength", name="Full body",
                        status="finished", is_deload=False, started_at=moment,
                        finished_at=moment + timedelta(hours=1), notes="",
                        client_id=f"b-{member_id}-{day}",
                    )
                )  # fmt: skip
        db.commit()


def level_rows(h: Harness, member_id: int) -> list[Suggestion]:
    with h.factory() as db:
        return list(
            db.scalars(
                select(Suggestion).where(
                    Suggestion.user_id == member_id, Suggestion.kind == "level"
                )
            ).all()
        )


def test_level_up_is_asked_once_in_the_recap(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch, recap=True)
    beginner(h, ann)
    h.step()
    (sent,) = recaps(h, ANN_TG)
    assert "Move to Intermediate?" in sent["text"]
    assert markup(sent) == ["lvl:yes", "lvl:later"]
    (row,) = level_rows(h, ann)
    assert row.status == "pending" and row.payload["asked_on"] == "2026-11-23"
    say(h, ANN, "/recap now")  # asked already: the next recap leaves it out
    again = recaps(h, ANN_TG)[-1]
    assert "Move to" not in again["text"] and markup(again) == []
    press(h, ANN, "lvl:yes")
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        assert require_profile(ctx).experience == "some"
    (row,) = level_rows(h, ann)
    assert row.status == "applied"
    assert "Intermediate" in h.tg.texts(ANN_TG)[-1]
    press(h, ANN, "lvl:yes")  # a second press: nothing waits any more
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON


def test_level_not_now_keeps_the_level(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    ann = demo(h, ANN_TG, "Ann", monkeypatch, recap=True)
    beginner(h, ann)
    h.step()
    press(h, ANN, "lvl:later")
    assert h.tg.texts(ANN_TG)[-1] == texts.LEVEL_LATER
    (row,) = level_rows(h, ann)
    assert row.status == "dismissed"
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        assert require_profile(ctx).experience == "new"
    # Eve presses lvl:yes with no question of her own: nothing happens to anyone
    add_member(h, EVE_TG, "Eve", "active")
    press(h, EVE, "lvl:yes")
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
