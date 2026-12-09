"""Tomorrow's workout in Telegram.

Synthetic people only; Telegram is the fake one and the socket guard stays on. The clock starts
on Monday 30 Nov 2026, 07:30 UTC (09:30 in Vilnius). Ann, Ben and the others have the example
profile: Upper A on Monday, Lower A on Wednesday, then Friday and Saturday. So Monday evening
is before a rest day and Tuesday evening before a training day.
"""

import json
import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot import render_preview as rpv
from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import BUTTONS, preview
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.demo import seed_demo
from homehub_fitness.models import (
    Audit,
    BotAction,
    Member,
    Notify,
    PreviewRow,
    Program,
    Workout,
)
from homehub_fitness.schemas import NotifyIn, ProfileIn
from homehub_fitness.services import group, notify, profile, workouts
from homehub_fitness.services import preview as svc
from homehub_fitness.services.common import FitnessError, require_profile
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    EVE_TG,
    GROUP,
    GROUP_ID,
    FakeClock,
    Harness,
    add_member,
    make_harness,
    setup_owner,
    user,
)
from tests.bot.test_review import _db_path, _write_lock_free
from tests.conftest import EXAMPLE

ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
EVE = user(EVE_TG, "Eve")
HOUR = 3600.0
MON_18 = datetime(2026, 11, 30, 16, 0)  # 18:00 in Vilnius, before a rest day
TUE_18 = datetime(2026, 12, 1, 16, 0)  # 18:00 in Vilnius, before Lower A
WED = date(2026, 12, 2)


# --- helpers ----------------------------------------------------------------------------------


def at(h: Harness, when: datetime) -> None:
    """Move the clock to ``when`` (naive UTC); never back."""
    seconds = (when - h.clock.now()).total_seconds()
    assert seconds >= 0, "the clock only moves forward"
    h.clock.advance(seconds)


def opt(h: Harness, member_id: int, **fields: Any) -> None:
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        notify.put(ctx, NotifyIn(**fields))


def member(
    h: Harness, tg: int, name: str, *, on: bool = True, status: str = "active", **fields: Any
) -> int:
    """A member with the example profile; ``on``: the preview switched on (18:00, Vilnius)."""
    member_id = add_member(h, tg, name, status)
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        profile.setup(ctx, ProfileIn(**EXAMPLE))
    if on:
        opt(h, member_id, preview="telegram", **fields)
    return member_id


def demo_member(h: Harness, tg: int, name: str, monkeypatch: pytest.MonkeyPatch) -> int:
    """A member with four weeks of finished sessions (the demo seed), the preview on."""
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "30")
    member_id = add_member(h, tg, name, "active")
    with h.factory() as db:
        seed_demo(db, member_id, default_catalog(), h.runner.bot.today(), log=lambda _l: None)
    opt(h, member_id, preview="telegram")
    return member_id


def rows(h: Harness, member_id: int) -> list[PreviewRow]:
    with h.factory() as db:
        found = db.scalars(
            select(PreviewRow).where(PreviewRow.user_id == member_id).order_by(PreviewRow.id)
        ).all()
        return list(found)


def summaries(h: Harness, chat_id: int) -> list[dict[str, Any]]:
    """The preview summaries sent to that chat (their bodies)."""
    return [b for b in h.tg.sent("sendMessage", chat_id) if " · " in b["text"].split("\n")[0]]


def cards(h: Harness, chat_id: int) -> list[dict[str, Any]]:
    return h.tg.sent("sendPhoto", chat_id)


def markup(body: dict[str, Any]) -> list[str]:
    found = body.get("reply_markup") or {"inline_keyboard": []}
    if isinstance(found, str):
        found = json.loads(found)
    return [b.get("callback_data") or b.get("url") for row in found["inline_keyboard"] for b in row]


def own(body: dict[str, Any]) -> list[str]:
    """The four buttons of a summary itself; above them come the session's exercises, one
    button each (``tests/bot/test_howto.py``)."""
    found = markup(body)
    assert all(b.startswith("hw:x:") for b in found[:-4]) and len(found) > 4
    return found[-4:]


def press(h: Harness, who: dict[str, Any], data: str, **kw: Any) -> None:
    h.clock.advance(4)
    h.tg.press(who, data, **kw)
    h.step()


def say(h: Harness, who: dict[str, Any], text: str, chat: dict[str, Any] | None = None) -> None:
    h.clock.advance(4)
    h.tg.text(who, text, chat)
    h.step()


def plan_of(h: Harness, member_id: int, day: date) -> dict[str, Any]:
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        out: dict[str, Any] = workouts.plan_for_date(ctx, require_profile(ctx), day)
        return out


def sent_preview(h: Harness, member_id: int, chat_id: int) -> tuple[PreviewRow, int]:
    """Tuesday 18:00: the preview goes out. Its row and the summary's message id."""
    at(h, TUE_18)
    h.step()
    (row,) = [r for r in rows(h, member_id) if r.for_date == WED]
    assert row.state == "sent", row.reason
    assert len(summaries(h, chat_id)) == 1
    return row, int((row.message_ids or {})["summary"])


# --- at the member's own time, only before a training day -------------------------------


def test_preview_is_sent_once_at_the_members_time(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    ben = member(h, BEN_TG, "Ben", tz="Europe/London")
    at(h, TUE_18 - timedelta(minutes=1))  # 17:59 in Vilnius
    h.step()
    assert h.tg.sent("sendMessage") == []
    at(h, TUE_18)  # 18:00 in Vilnius, 16:00 in London
    h.step()
    (first,) = summaries(h, ANN_TG)
    assert first["text"].startswith("<b>Tomorrow · Wed 2 Dec · Lower A</b>")
    assert "6 exercises · about 50 min · Intermediate" in first["text"]
    assert summaries(h, BEN_TG) == []
    for minutes in (2, 30, 119):  # later scans the same evening: never twice
        at(h, TUE_18 + timedelta(minutes=minutes))
        h.step()
    assert len(summaries(h, ANN_TG)) == 1 and summaries(h, BEN_TG) == []
    at(h, TUE_18 + timedelta(hours=2))  # 18:00 in London, 20:00 in Vilnius
    h.step()
    assert len(summaries(h, BEN_TG)) == 1 and len(summaries(h, ANN_TG)) == 1
    for who in (ann, ben):
        (row,) = rows(h, who)
        assert (row.for_date, row.channel, row.state, row.attempts) == (WED, "telegram", "sent", 1)
        assert isinstance((row.message_ids or {}).get("summary"), int)
        assert row.sent_at is not None


def test_a_far_zone_is_refused(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    say(h, ANN, "/tomorrow America/New_York")
    assert h.tg.texts(ANN_TG)[-1] == "Only zones near Vilnius for now."
    say(h, ANN, "/tomorrow Mars/Olympus")
    assert h.tg.texts(ANN_TG)[-1].startswith("Not a time zone name")
    with h.factory() as db:
        row = db.get(Notify, ann)
        assert row is not None and row.tz is None
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        with pytest.raises(FitnessError) as far:
            notify.put(ctx, NotifyIn(tz="Asia/Tokyo"))
        assert (far.value.status, far.value.code) == (422, "far_zone")
        with pytest.raises(FitnessError) as bad:
            notify.put(ctx, NotifyIn(tz="../etc/passwd"))
        assert (bad.value.status, bad.value.code) == (422, "bad_zone")
    say(h, ANN, "/tomorrow europe/london")  # near enough, typed in lower case
    assert "(Europe/London time)" in h.tg.texts(ANN_TG)[-1]
    with h.factory() as db:
        row = db.get(Notify, ann)
        assert row is not None and row.tz == "Europe/London"
        # A stored zone that is no longer near (or no longer a zone) reads as the module's.
        row.tz = "Asia/Tokyo"
        local = notify.local_now(row, TUE_18, "Europe/Vilnius")
        assert (local.hour, str(local.tzinfo)) == (18, "Europe/Vilnius")


def test_rest_day_sends_nothing_and_is_decided_once(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    at(h, MON_18)  # tomorrow, Tuesday, is a rest day
    h.step()
    assert h.tg.sent(chat_id=ANN_TG) == []
    (row,) = rows(h, ann)
    assert (row.for_date, row.state, row.reason) == (date(2026, 12, 1), "skipped", "rest")
    built: list[date] = []
    real = workouts.plan_for_date

    def counting(ctx: Any, prof: Any, d: date) -> dict[str, Any]:
        built.append(d)
        return real(ctx, prof, d)

    monkeypatch.setattr(workouts, "plan_for_date", counting)
    for minutes in (2, 5, 60, 200):  # every later scan: the day is decided, nothing is built
        at(h, MON_18 + timedelta(minutes=minutes))
        h.step()
    assert built == [] and h.tg.sent(chat_id=ANN_TG) == []
    assert len(rows(h, ann)) == 1


def test_nothing_after_2330_local(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    at(h, datetime(2026, 12, 1, 21, 35))  # 23:35 in Vilnius
    opt(h, ann, preview="telegram")
    for _ in range(3):
        h.clock.advance(120)
        h.step()
    assert h.tg.sent(chat_id=ANN_TG) == [] and rows(h, ann) == []
    with h.factory() as db:
        assert svc.due(db, datetime(2026, 12, 1, 21, 29), "Europe/Vilnius") != []  # 23:29: yes
        assert svc.due(db, datetime(2026, 12, 1, 21, 30), "Europe/Vilnius") == []  # 23:30: no


def test_a_late_opt_in_still_gets_tonights(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    at(h, datetime(2026, 12, 1, 19, 0))  # 21:00 in Vilnius, long after 18:00
    h.step()
    assert h.tg.sent(chat_id=ANN_TG) == []
    say(h, ANN, "/tomorrow on")
    assert h.tg.texts(ANN_TG)[-1].startswith("<b>Tomorrow's workout</b>\nOn: at 18:00")
    h.clock.advance(61)
    h.step()
    assert len(summaries(h, ANN_TG)) == 1
    assert [r.state for r in rows(h, ann)] == ["sent"]


@pytest.mark.parametrize("sunday", [date(2027, 3, 28), date(2027, 10, 31)])
def test_clock_change_days(factory: sessionmaker[Session], sunday: date) -> None:
    """The last Sunday of March (an hour missing) and of October (an hour twice): one preview,
    at 18:00 on the member's clock."""
    start = datetime(sunday.year, sunday.month, sunday.day, 0, 30) - timedelta(days=1)
    h = make_harness(factory, FakeClock(start))
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")  # Monday is a training day
    offset = 3 if sunday.month == 3 else 2  # Vilnius is UTC+3 from that March night on
    six = datetime(sunday.year, sunday.month, sunday.day, 18 - offset)
    at(h, six - timedelta(minutes=1))
    h.step()
    assert summaries(h, ANN_TG) == []
    for minutes in (0, 3, 59, 61, 125, 240):
        at(h, six + timedelta(minutes=minutes))
        h.step()
    (only,) = summaries(h, ANN_TG)
    monday = sunday + timedelta(days=1)
    assert only["text"].startswith(f"<b>Tomorrow · {rp.day_label(monday)} · Upper A</b>")
    assert [(r.for_date, r.state) for r in rows(h, ann) if r.for_date == monday] == [
        (monday, "sent")
    ]


def test_at_most_three_members_a_cycle(h: Harness) -> None:
    """The bot is one loop: three members' previews a cycle, the rest on the next ones."""
    setup_owner(h)
    tgs = [6001, 6002, 6003, 6004, 6005]
    for tg in tgs:
        member(h, tg, f"M{tg}", cards="none")
    at(h, TUE_18)
    h.step()
    assert sum(len(summaries(h, tg)) for tg in tgs) == 3
    h.step()  # the very next cycle, no minute in between
    assert [len(summaries(h, tg)) for tg in tgs] == [1, 1, 1, 1, 1]
    h.step()
    assert sum(len(summaries(h, tg)) for tg in tgs) == 5


# --- the Hub's numbers ------------------------------------------------------------------


def test_preview_numbers_match_the_hub_plan(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    setup_owner(h)
    ann = demo_member(h, ANN_TG, "Ann", monkeypatch)
    sent_preview(h, ann, ANN_TG)
    text = summaries(h, ANN_TG)[0]["text"]
    plan = plan_of(h, ann, WED)
    assert plan["state"] == "planned"
    day = plan["day"]
    head, _, body = text.partition("\n\n")
    assert head == (
        f"<b>Tomorrow · Wed 2 Dec · {day['name']}</b>\n"
        f"{len(day['exercises'])} exercises · about {day['est_min']} min · Intermediate"
    )
    lines = [ln for ln in body.split("\n") if ln[:1].isdigit()]
    assert len(lines) == len(day["exercises"])
    weights = 0
    for n, (ln, e) in enumerate(zip(lines, day["exercises"], strict=True), 1):
        sets = rp.reps_text(e["sets"], e["rep_lo"], e["rep_hi"], e["measure"])
        assert ln.startswith(f"{n}. {e['name_en']}: {sets} · "), ln
        assert ln.endswith(rp.rest_text(e["rest_s"])), ln
        if e["target_weight_kg"]:
            weights += 1
            assert f" · {rp.num(e['target_weight_kg'], 2)} kg" in ln, ln
        else:
            assert " kg" not in ln, ln
    assert weights >= 3  # the demo has trained these lifts: real targets, not "first time"
    # The same object the API serves: every number equal to the plan's.
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        built = svc.build(ctx, require_profile(ctx), WED)
    assert isinstance(built, svc.Preview)
    keys = ("slot_id", "exercise_id", "sets", "rep_lo", "rep_hi", "rest_s", "measure",
            "target_weight_kg", "delta_kg", "suggestion", "last")  # fmt: skip
    for got, want in zip(built.exercises, day["exercises"], strict=True):
        assert {k: getattr(got, k) for k in keys} == {k: want[k] for k in keys}
        assert list(got.target_reps) == want["target_reps"]
    assert (built.name, built.est_min, built.is_deload) == (day["name"], day["est_min"], False)


def test_lighter_week_and_weight_step_are_said(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    setup_owner(h)
    ann = demo_member(h, ANN_TG, "Ann", monkeypatch)
    plan = plan_of(h, ann, WED)
    stepped = [
        e for e in plan["day"]["exercises"]
        if e["suggestion"] and e["suggestion"]["kind"] == "increase" and e["delta_kg"]
    ]  # fmt: skip
    assert stepped, "the demo hits the top of the range, so some weight goes up"
    sent_preview(h, ann, ANN_TG)
    text = summaries(h, ANN_TG)[0]["text"]
    assert rpv.LIGHTER_WEEK not in text
    for e in stepped:
        want = f"{rp.num(e['target_weight_kg'], 2)} kg (+{rp.num(e['delta_kg'], 2)})"
        assert want in text, (want, text)
    # A lighter week from Friday on: the next preview says so and shows fewer sets.
    with h.factory() as db:
        program = db.scalar(select(Program).where(Program.user_id == ann, Program.is_active))
        assert program is not None
        program.last_deload_on = date(2026, 12, 4)
        db.commit()
    h.tg.clear()
    at(h, datetime(2026, 12, 3, 16, 0))  # Thursday 18:00, before Friday's session
    h.step()
    (lighter,) = summaries(h, ANN_TG)
    assert lighter["text"].split("\n")[2] == rpv.LIGHTER_WEEK
    friday = plan_of(h, ann, date(2026, 12, 4))
    assert friday["is_deload"] is True
    first = friday["day"]["exercises"][0]
    assert f"1. {first['name_en']}: {first['sets']} × " in lighter["text"]
    assert "(+" not in lighter["text"]  # nothing "went up" in a lighter week


def test_first_times_are_explained_once() -> None:
    """Pure: one new loaded lift says how to pick a weight on its line; several say "first
    time" and one line under the list explains it."""

    def ex(n: int, **kw: Any) -> svc.PreviewExercise:
        values: dict[str, Any] = {
            "slot_id": n, "exercise_id": f"x{n}", "name_en": f"Lift <{n}>", "name_lt": "",
            "sets": 3, "rep_lo": 8, "rep_hi": 12, "rest_s": 150, "measure": "reps",
            "load": "external", "target_weight_kg": None, "target_reps": (8, 8, 8),
            "delta_kg": None, "suggestion": None, "last": None, "known": False, "media": None,
        }  # fmt: skip
        return svc.PreviewExercise(**(values | kw))

    known = ex(
        1, target_weight_kg=62.5, delta_kg=2.5, known=True, last={"date": "x", "sets": "60 × 8"},
        suggestion={"kind": "increase", "text": "…"},
    )  # fmt: skip
    reset = ex(4, target_weight_kg=54.0, delta_kg=-6.0, known=True, last={"date": "x", "sets": ""},
               suggestion={"kind": "reset", "text": "…"})  # fmt: skip
    plank = ex(5, measure="seconds", load="bodyweight", rep_lo=30, rep_hi=60, rest_s=60)
    one = svc.Preview(WED, "Upper <A>", 55, "some", False, (known, ex(2), reset, plank))
    text = rpv.summary(one, WED - timedelta(days=1))
    assert text.split("\n")[:2] == [
        "<b>Tomorrow · Wed 2 Dec · Upper &lt;A&gt;</b>",
        "4 exercises · about 55 min · Intermediate",
    ]
    assert "1. Lift &lt;1&gt;: 3 × 8–12 · 62.5 kg (+2.5) · rest 2:30" in text
    assert (
        "2. Lift &lt;2&gt;: 3 × 8–12 · first time: a weight you can lift 12 times with 2 to "
        "spare · rest 2:30" in text
    )
    assert (
        f"3. Lift &lt;4&gt;: 3 × 8–12 · 54 kg · rest 2:30\n    <i>{rpv.NOTES['reset']}</i>" in text
    )
    assert "4. Lift &lt;5&gt;: 3 × 30–60 s · rest 1 min" in text
    assert rpv.FIRST_TIME_HOW not in text
    several = replace(one, exercises=(known, ex(2), ex(3)))
    text = rpv.summary(several, WED)
    assert text.startswith("<b>Today · Wed 2 Dec")
    assert "2. Lift &lt;2&gt;: 3 × 8–12 · first time · rest 2:30" in text
    assert text.endswith(f"<i>{rpv.FIRST_TIME_HOW}</i>")
    assert len(text) < 4096


# --- cards for what is new --------------------------------------------------------------


def test_new_exercises_get_cards_known_ones_a_line(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_owner(h)
    ann = demo_member(h, ANN_TG, "Ann", monkeypatch)  # has done every exercise of Lower A
    ben = member(h, BEN_TG, "Ben")  # has done none
    plan = plan_of(h, ann, WED)
    old = plan["day"]["exercises"][2]
    with h.factory() as db:  # Ann swaps one exercise for one she has never done
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        option = workouts.slot_alternatives(ctx, old["slot_id"])["items"][0]
        assert svc.known_ids(ctx, [option["exercise_id"]]) == set()
        workouts.swap_slot(ctx, require_profile(ctx), old["slot_id"], option["exercise_id"])
    at(h, TUE_18)
    h.step()
    (summary,) = summaries(h, ANN_TG)
    assert len(summary["text"].split("\n\n")[1].split("\n")) == 6  # one line each, all six
    (card,) = cards(h, ANN_TG)  # and one card: the new one
    assert card["caption"].startswith(f"<b>{option['name_en']}</b>")
    assert "Picture: CC BY-SA 4.0 · /credits" in card["caption"]
    assert card["disable_notification"] == "true" and "protect_content" not in card
    buttons = markup(card)
    assert buttons[-1] == f"sw:{old['slot_id']}"
    assert all(b.startswith(("https://www.youtube.com/watch?v=", "sw:")) for b in buttons)
    # Ben is new to all six: four cards, the rest behind [How to do them].
    assert len(summaries(h, BEN_TG)) == 1
    assert (
        len(cards(h, BEN_TG))
        + len([b for b in h.tg.sent("sendMessage", BEN_TG) if b["text"].startswith("<b>")][1:])
        == rpv.MAX_NEW_CARDS
    )
    (row,) = rows(h, ben)
    assert len((row.message_ids or {})["cards"]) == rpv.MAX_NEW_CARDS
    # [How to do them], the next evening at the gym: every card of the session.
    h.tg.clear()
    press(h, BEN, f"pv:how:{row.id}", message_id=row.message_ids["summary"], ago=25 * HOUR)  # type: ignore[index]
    sent = cards(h, BEN_TG) + h.tg.sent("sendMessage", BEN_TG)
    assert len(sent) == 6
    ben_plan = plan_of(h, ben, WED)
    assert [markup(c)[-1] for c in sent if markup(c)] != []
    slot_ids = {f"sw:{e['slot_id']}" for e in ben_plan["day"]["exercises"]}
    assert {markup(c)[-1] for c in sent} == slot_ids


def test_cards_all_and_none(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    setup_owner(h)
    ann = demo_member(h, ANN_TG, "Ann", monkeypatch)
    ben = member(h, BEN_TG, "Ben", cards="none")
    opt(h, ann, cards="all")
    at(h, TUE_18)
    h.step()
    assert len(summaries(h, ANN_TG)) == 1 and len(summaries(h, BEN_TG)) == 1
    ann_cards = cards(h, ANN_TG) + [
        b for b in h.tg.sent("sendMessage", ANN_TG) if b not in summaries(h, ANN_TG)
    ]
    assert len(ann_cards) == 6  # she knows them all, and asked for every card
    assert cards(h, BEN_TG) == [] and len(h.tg.sent("sendMessage", BEN_TG)) == 1
    assert (rows(h, ben)[0].message_ids or {})["cards"] == []
    # The pictures were uploaded once; a second member's cards go by Telegram's file id.
    uploads = h.tg.uploads
    opt(h, ben, cards="all")
    h.tg.clear()
    press(h, BEN, f"pv:how:{rows(h, ben)[0].id}", message_id=2000)
    assert len(cards(h, BEN_TG)) >= 4 and h.tg.uploads == uploads


# --- retries -----------------------------------------------------------------------------------


def test_crash_between_claim_and_send_is_retried(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    real = h.runner.send

    def crash(out: Any) -> int | None:
        raise RuntimeError("the process dies here")

    monkeypatch.setattr(h.runner, "send", crash)
    at(h, TUE_18)
    h.step()  # the row was claimed and committed before the send that never happened
    (row,) = rows(h, ann)
    assert (row.state, row.attempts, row.sent_at) == ("claimed", 1, None)
    monkeypatch.setattr(h.runner, "send", real)
    at(h, TUE_18 + timedelta(minutes=9))
    h.step()
    assert summaries(h, ANN_TG) == []  # not yet: it may still be on its way
    at(h, TUE_18 + timedelta(minutes=10, seconds=5))
    h.step()
    assert len(summaries(h, ANN_TG)) == 1
    (row,) = rows(h, ann)
    assert (row.state, row.attempts) == ("sent", 2)


def test_a_broken_card_never_sends_the_summary_twice(
    h: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")  # new to all six: four cards would follow
    real = h.runner.send
    calls = 0

    def one_bad_card(out: Any) -> int | None:
        nonlocal calls
        calls += 1
        if calls == 2:  # the first card: not Telegram's answer, a bug of ours
            raise LookupError("Ann's goblet squat picture")
        return real(out)

    monkeypatch.setattr(h.runner, "send", one_bad_card)
    with caplog.at_level(logging.INFO, logger="homehub_fitness.bot"):
        at(h, TUE_18)
        h.step()
        at(h, TUE_18 + timedelta(minutes=11))
        h.step()
    assert len(summaries(h, ANN_TG)) == 1  # marked sent all the same: never a second summary
    (row,) = rows(h, ann)
    assert (row.state, row.attempts) == ("sent", 1)
    assert len((row.message_ids or {})["cards"]) == rpv.MAX_NEW_CARDS - 1  # the others went out
    assert "a card failed: LookupError" in caplog.text and "goblet" not in caplog.text


def test_three_failures_then_it_stops(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    tries = 0
    for n in range(5):
        h.tg.fail("sendMessage", 0)  # the connection drops
        at(h, TUE_18 + timedelta(minutes=10 * n, seconds=5 * n))
        h.step()
        tries = len(h.tg.sent("sendMessage", ANN_TG))
        assert tries == min(n + 1, 3)
        h.tg.errors.clear()
    (row,) = rows(h, ann)
    assert (row.state, row.reason, row.attempts) == ("failed", "error:network", 3)
    assert h.count(PreviewRow) == 1
    with h.factory() as db:  # a preview never waits in the outbox: it would arrive stale
        assert group.outbox_waiting(db) == 0
    # A Telegram error that is not "blocked" counts the same way.
    ben = member(h, BEN_TG, "Ben")
    h.tg.fail("sendMessage", 400, description="Bad Request: can't parse entities")
    h.clock.advance(61)
    h.step()
    (row,) = rows(h, ben)
    assert (row.state, row.reason, row.attempts) == ("failed", "error:telegram400", 1)


def test_a_bug_in_the_build_is_counted_not_looped(
    h: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")

    def broken(ctx: Any, prof: Any, d: date) -> Any:
        raise KeyError("Ann's bench press 62.5 kg")

    monkeypatch.setattr(svc, "build", broken)
    with caplog.at_level(logging.INFO, logger="homehub_fitness.bot"):
        for n in range(5):
            at(h, TUE_18 + timedelta(minutes=11 * n))
            h.step()
    (row,) = rows(h, ann)
    assert (row.state, row.reason, row.attempts) == ("failed", "error:KeyError", 3)
    assert h.tg.sent(chat_id=ANN_TG) == []
    assert "build failed: KeyError at test_preview.py" in caplog.text
    assert "bench" not in caplog.text and "62.5" not in caplog.text


# --- off until switched on, one tap stops it --------------------------------------------


def test_off_by_default(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    for when in (TUE_18, TUE_18 + timedelta(hours=3), datetime(2026, 12, 3, 16, 5)):
        at(h, when)
        h.step()
    assert h.tg.sent(chat_id=ANN_TG) == [] and rows(h, ann) == []
    assert h.count(Notify) == 0  # no row until the member chooses
    say(h, ANN, "/tomorrow")
    body = h.tg.sent("sendMessage", ANN_TG)[-1]
    assert body["text"].startswith("<b>Tomorrow's workout</b>\nOff. Switched on, I send you")
    assert rpv.LOCK_SCREEN in body["text"]
    assert markup(body) == ["pv:s:on", "pv:s:now"]
    assert h.count(Notify) == 0  # looking is not choosing


def test_one_tap_stops_it(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    row, summary_id = sent_preview(h, ann, ANN_TG)
    assert own(summaries(h, ANN_TG)[0]) == [
        f"pv:how:{row.id}", f"pv:swap:{row.id}", "pv:time", "pv:off",
    ]  # fmt: skip
    h.tg.clear()
    press(h, ANN, "pv:off", message_id=summary_id, ago=50 * HOUR)  # two days later still works
    assert h.tg.texts(ANN_TG) == [texts.TOMORROW_STOPPED]
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None and n.preview == "off" and n.preview_time == "18:00"
        codes = db.scalars(select(Audit.action).where(Audit.subject_id == ann)).all()
        assert [c for c in codes if c.startswith("preview")] == ["preview_on", "preview_off"]
    h.tg.clear()
    for day in (3, 4, 5):  # Thursday evening is before Friday's session: nothing any more
        at(h, datetime(2026, 12, day, 16, 1))
        h.step()
    assert h.tg.sent(chat_id=ANN_TG) == []
    assert [r.for_date for r in rows(h, ann)] == [WED]


def test_switch_off_stops_every_send(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    runtime = h.runner.runtime
    h.runner.bot.runtime = replace(runtime, config=replace(runtime.config, preview="off"))
    at(h, TUE_18)
    h.step()
    assert h.tg.sent(chat_id=ANN_TG) == [] and rows(h, ann) == []
    with h.factory() as db:  # the member's choice stays
        n = db.get(Notify, ann)
        assert n is not None and n.preview == "telegram"
    say(h, ANN, "/tomorrow")
    assert "Paused for everyone on this bot right now" in h.tg.texts(ANN_TG)[-1]
    h.runner.bot.runtime = runtime  # switched on again the same evening: tonight's still goes
    h.clock.advance(61)
    h.step()
    assert len(summaries(h, ANN_TG)) == 1


def test_member_who_blocked_the_bot_is_skipped_and_marked(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    ben = member(h, BEN_TG, "Ben")
    with h.factory() as db:  # Ben never opened the private chat
        row = db.get(Member, ben)
        assert row is not None
        row.can_dm = False
        db.commit()
    h.tg.fail("sendMessage", 403, description="Forbidden: bot was blocked by the user")
    at(h, TUE_18)
    h.step()
    assert len(h.tg.sent("sendMessage", ANN_TG)) == 1  # tried once, refused
    assert h.tg.sent(chat_id=BEN_TG) == []  # not even tried
    for who in (ann, ben):
        (r,) = rows(h, who)
        assert (r.state, r.reason, r.attempts) == ("skipped", "no_dm", 1)
    assert (h.member(ANN_TG) or Member()).can_dm is False  # marked
    h.tg.clear()
    for minutes in (11, 22, 33):  # decided for that day: no retry
        at(h, TUE_18 + timedelta(minutes=minutes))
        h.step()
    assert h.tg.sent(chat_id=ANN_TG) == [] and h.tg.sent(chat_id=BEN_TG) == []
    say(h, ANN, "/tomorrow")  # she writes to the bot again: the chat is open again
    assert (h.member(ANN_TG) or Member()).can_dm is True


# --- never in the group, never to someone who left --------------------------------------


def test_preview_never_goes_to_a_group(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    row, summary_id = sent_preview(h, ann, ANN_TG)
    chats = {int(c.body["chat_id"]) for c in h.tg.calls if "chat_id" in c.body}
    assert chats == {ANN_TG}
    assert "protect_content" not in summaries(h, ANN_TG)[0]
    h.tg.clear()
    say(h, ANN, "/tomorrow", GROUP)  # asked in the group: the answer is private
    assert h.tg.texts(GROUP_ID) == [texts.SENT_PRIVATE]
    assert h.tg.texts(ANN_TG)[-1].startswith("<b>Tomorrow's workout</b>")
    h.tg.clear()
    say(h, ANN, "/tomorrow now", GROUP)
    assert h.tg.texts(GROUP_ID) == [texts.SENT_PRIVATE]
    assert len(summaries(h, ANN_TG)) == 1 and h.tg.sent("sendPhoto", GROUP_ID) == []
    h.tg.clear()
    for data in (f"pv:how:{row.id}", f"pv:swap:{row.id}", "pv:off", "pv:s:now", "pv:time"):
        press(h, ANN, data, chat=GROUP, message_id=summary_id)
    assert [c.method for c in h.tg.calls if c.method != "getUpdates"] == ["answerCallbackQuery"] * 5
    assert set(h.tg.answers()) == {texts.EXPIRED_BUTTON}
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None and n.preview == "telegram"


def test_left_removed_and_pending_members_get_nothing(h: Harness) -> None:
    setup_owner(h)
    tgs = {"left": 6101, "removed": 6102, "pending": 6103, "active": 6104}
    ids = {status: member(h, tg, status.title()) for status, tg in tgs.items()}
    with h.factory() as db:
        for status, member_id in ids.items():
            row = db.get(Member, member_id)
            assert row is not None
            row.status = status
        db.commit()
    h.refresh()
    at(h, TUE_18)
    h.step()
    for status, tg in tgs.items():
        assert len(h.tg.sent(chat_id=tg)) == (0 if status != "active" else 5), status
        assert len(rows(h, ids[status])) == (0 if status != "active" else 1)
    # Someone who leaves between the scan and the send gets nothing either.
    with h.factory() as db:
        found = svc.due(db, datetime(2026, 12, 3, 16, 0), "Europe/Vilnius")
        assert [d.member_id for d in found] == [ids["active"]]
        row = db.get(Member, ids["active"])
        assert row is not None
        row.status = "left"
        db.commit()
    h.tg.clear()
    preview.send_one(h.runner, found[0], datetime(2026, 12, 3, 16, 0))
    assert [c.method for c in h.tg.calls] == [] and len(rows(h, ids["active"])) == 1


def test_someone_elses_preview_does_nothing_for_you(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    ben = member(h, BEN_TG, "Ben", on=False)
    row, summary_id = sent_preview(h, ann, ANN_TG)
    h.tg.clear()
    for data in (f"pv:how:{row.id}", f"pv:swap:{row.id}", f"pv:back:{row.id}"):
        press(h, BEN, data, message_id=summary_id)  # a forwarded button, or forged data
    assert h.tg.answers() == [texts.NOT_YOURS] * 3
    assert h.tg.sent(chat_id=BEN_TG) == [] and h.tg.sent("editMessageReplyMarkup") == []
    for data in ("pv:how:999999", "pv:how:x", "pv:t:9999", "pv:z:77", "pv:c:loud", "pv:nope"):
        press(h, BEN, data, message_id=summary_id)
    assert set(h.tg.answers()[3:]) <= {
        texts.EXPIRED_BUTTON, "A time from 06:00 to 22:00, in 15-minute steps.",
    }  # fmt: skip
    assert rows(h, ben) == [] and h.count(Notify) == 1


# --- the buttons outlive the night -------------------------------------------------------------


def test_preview_buttons_work_the_next_evening(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    row, summary_id = sent_preview(h, ann, ANN_TG)
    at(h, TUE_18 + timedelta(hours=25))  # Wednesday evening, at the gym
    with h.factory() as db:  # the session has been started in the Hub meanwhile
        ctx = h.runner.runtime.ctx_for(db, ann, today=WED, now=h.clock.now)
        from homehub_fitness.schemas import WorkoutIn

        workouts.create_workout(ctx, require_profile(ctx), WorkoutIn(date=WED, client_id="w1"))
    h.tg.clear()
    press(h, ANN, f"pv:how:{row.id}", message_id=summary_id, ago=25 * HOUR)
    assert h.tg.answers() == [None]
    assert len(cards(h, ANN_TG)) + len(h.tg.sent("sendMessage", ANN_TG)) == 6
    h.tg.clear()
    press(h, ANN, f"pv:swap:{row.id}", message_id=summary_id, ago=25 * HOUR)
    (edit,) = h.tg.sent("editMessageReplyMarkup", ANN_TG)
    assert edit["message_id"] == summary_id
    assert len(markup(edit)) == 7 and markup(edit)[-1] == f"pv:back:{row.id}"
    slot = markup(edit)[0]
    press(h, ANN, slot, message_id=summary_id, ago=25 * HOUR)  # the options, as /swap sends them
    assert h.tg.texts(ANN_TG)[-1].startswith("<b>Swap barbell back squat</b> (Lower A) for:")
    press(h, ANN, f"pv:back:{row.id}", message_id=summary_id, ago=25 * HOUR)
    assert own(h.tg.sent("editMessageReplyMarkup", ANN_TG)[-1])[0] == f"pv:how:{row.id}"
    assert BUTTONS["pv"].max_age == timedelta(hours=72)


def test_they_expire_after_72_hours(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    row, summary_id = sent_preview(h, ann, ANN_TG)
    h.tg.clear()
    for data in (f"pv:how:{row.id}", f"pv:swap:{row.id}", "pv:off", "pv:time"):
        press(h, ANN, data, message_id=summary_id, ago=72 * HOUR + 60)
    assert h.tg.answers() == [texts.EXPIRED_BUTTON] * 4
    assert h.tg.sent(chat_id=ANN_TG) == []
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None and n.preview == "telegram"
    press(h, ANN, f"pv:how:{row.id}", message_id=summary_id, ago=71 * HOUR)
    assert h.tg.answers()[-1] is None and len(h.tg.sent(chat_id=ANN_TG)) == 6


# --- the swap ---------------------------------------------------------------------------


def test_swap_from_the_preview_edits_the_message(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    row, summary_id = sent_preview(h, ann, ANN_TG)
    before = summaries(h, ANN_TG)[0]["text"]
    assert "1. Barbell back squat: 3 × 6–8" in before
    squat = plan_of(h, ann, WED)["day"]["exercises"][0]
    h.tg.clear()
    press(h, ANN, f"pv:swap:{row.id}", message_id=summary_id)
    assert markup(h.tg.sent("editMessageReplyMarkup", ANN_TG)[0])[0] == f"sw:{squat['slot_id']}"
    press(h, ANN, f"sw:{squat['slot_id']}", message_id=summary_id)  # tap 1: the options
    with h.factory() as db:
        action = db.scalar(select(BotAction).where(BotAction.user_id == ann))
        assert action is not None and action.kind == "swap_ask"
        options, options_id = list(action.payload["options"]), action.message_id
    h.tg.clear()
    press(h, ANN, f"swp:{action.id}:0", message_id=options_id)  # tap 2: swapped, from now on
    new = default_catalog().exercises[options[0]].name_en
    edits = {e["message_id"]: e for e in h.tg.sent("editMessageText", ANN_TG)}
    assert set(edits) == {options_id, summary_id}
    assert edits[options_id]["text"].startswith(
        f"Swapped barbell back squat → {new.lower()}, from now on."
    )
    assert markup(edits[options_id]) == [f"swu:{action.id}"]
    summary = edits[summary_id]["text"]
    assert summary.startswith("<b>Tomorrow · Wed 2 Dec · Lower A</b>")
    assert f"1. {new}: " in summary and "Barbell back squat" not in summary
    assert summary.endswith(f"<i>Swapped barbell back squat → {new.lower()}, from now on.</i>")
    assert own(edits[summary_id]) == [
        f"pv:how:{row.id}", f"pv:swap:{row.id}", "pv:time", "pv:off",
    ]  # fmt: skip
    assert plan_of(h, ann, WED)["day"]["exercises"][0]["exercise_id"] == options[0]
    # Undo: the summary shows the squat again.
    h.tg.clear()
    press(h, ANN, f"swu:{action.id}", message_id=options_id)
    edits = {e["message_id"]: e for e in h.tg.sent("editMessageText", ANN_TG)}
    assert "1. Barbell back squat: 3 × 6–8" in edits[summary_id]["text"]
    assert edits[summary_id]["text"].endswith("<i>Undone: barbell back squat is back.</i>")
    # A swap of another day's exercise leaves a preview of a started session alone.
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, ann, today=WED, now=h.clock.now)
        from homehub_fitness.schemas import WorkoutIn

        workouts.create_workout(ctx, require_profile(ctx), WorkoutIn(date=WED, client_id="w2"))
    h.tg.clear()
    press(h, ANN, f"sw:{squat['slot_id']}", message_id=summary_id)
    with h.factory() as db:
        again = db.scalars(
            select(BotAction).where(BotAction.user_id == ann).order_by(BotAction.id)
        ).all()[-1]
    press(h, ANN, f"swp:{again.id}:0", message_id=again.message_id)
    assert [e["message_id"] for e in h.tg.sent("editMessageText", ANN_TG)] == [again.message_id]


# --- /tomorrow, show it now, the setup's question ----------------------------------------------


def test_tomorrow_command_and_settings(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    say(h, ANN, "/tomorrow")
    settings_id = 5000
    press(h, ANN, "pv:s:on", message_id=settings_id)
    edit = h.tg.sent("editMessageText", ANN_TG)[-1]
    assert edit["message_id"] == settings_id
    assert edit["text"].split("\n")[1] == (
        "On: at 18:00 (Europe/Vilnius time), the evening before a training day. "
        "Nothing on rest days."
    )
    assert markup(edit) == ["pv:s:time", "pv:s:tz", "pv:s:cards", "pv:s:now", "pv:s:off"]
    assert h.tg.answers()[-1] == texts.SAVED
    press(h, ANN, "pv:s:time", message_id=settings_id)
    picker = h.tg.sent("editMessageText", ANN_TG)[-1]
    assert "pv:t:1800" in markup(picker) and markup(picker)[-1] == "pv:s:back"
    press(h, ANN, "pv:t:2000", message_id=settings_id)
    assert "On: at 20:00 (Europe/Vilnius time)" in h.tg.texts(ANN_TG)[-1]
    press(h, ANN, "pv:s:tz", message_id=settings_id)
    zones = h.tg.sent("editMessageText", ANN_TG)[-1]
    assert markup(zones) == [f"pv:z:{i}" for i in range(6)] + ["pv:s:back"]
    press(h, ANN, "pv:z:4", message_id=settings_id)  # London
    assert "On: at 20:00 (Europe/London time)" in h.tg.texts(ANN_TG)[-1]
    press(h, ANN, "pv:s:cards", message_id=settings_id)
    press(h, ANN, "pv:c:none", message_id=settings_id)
    assert "Picture cards: none." in h.tg.texts(ANN_TG)[-1]
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None
        assert (n.preview, n.preview_time, n.tz, n.cards) == (
            "telegram", "20:00", "Europe/London", "none",
        )  # fmt: skip
    say(h, ANN, "/tomorrow 19.30")
    assert "On: at 19:30" in h.tg.texts(ANN_TG)[-1]
    for bad in ("/tomorrow 19:40", "/tomorrow 05:45", "/tomorrow 22:15", "/tomorrow soon"):
        say(h, ANN, bad)
        assert h.tg.texts(ANN_TG)[-1] == texts.TOMORROW_USAGE
    say(h, ANN, "/tomorrow Europe/Vilnius")  # the module's own zone is stored as "the default"
    say(h, ANN, "/tomorrow off")
    assert h.tg.texts(ANN_TG)[-1].startswith("<b>Tomorrow's workout</b>\nOff.")
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None and (n.preview, n.preview_time, n.tz) == ("off", "19:30", None)
    # Under a preview, [Change the time] opens the picker as a new message.
    h.tg.clear()
    press(h, ANN, "pv:time", message_id=4000)
    (sent,) = h.tg.sent("sendMessage", ANN_TG)
    assert sent["text"].startswith("<b>When?</b>") and "pv:t:0700" in markup(sent)
    say(h, ANN, "/start tomorrow")  # a link to the settings
    assert h.tg.texts(ANN_TG)[-1].startswith("<b>Tomorrow's workout</b>")


def test_show_it_now_has_its_own_row(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    say(h, ANN, "/tomorrow now")  # Monday: tomorrow is a rest day
    assert h.tg.texts(ANN_TG)[-1] == (
        "Tomorrow · Tue 1 Dec is a rest day. Next session: Wed 2 Dec · Lower A."
    )
    assert rows(h, ann) == []
    opt(h, ann, preview="telegram")
    at(h, datetime(2026, 12, 1, 13, 0))  # Tuesday 15:00: she asks before the evening
    h.tg.clear()
    press(h, ANN, "pv:s:now", message_id=3000)
    (first,) = summaries(h, ANN_TG)
    (shown,) = rows(h, ann)
    assert (shown.channel, shown.state, shown.for_date) == ("now", "sent", WED)
    assert own(first)[0] == f"pv:how:{shown.id}"
    assert len(cards(h, ANN_TG)) + len(h.tg.sent("sendMessage", ANN_TG)) - 1 == rpv.MAX_NEW_CARDS
    h.clock.advance(preview.NOW_EVERY)  # not within 30 s
    say(h, ANN, "/tomorrow now")  # again: the same row, the newest message
    (shown,) = rows(h, ann)
    assert shown.attempts == 2
    assert (shown.message_ids or {})["summary"] != first.get("message_id")
    # It never stands in the evening's way: tonight's preview still comes, once.
    h.tg.clear()
    at(h, TUE_18)
    h.step()
    assert len(summaries(h, ANN_TG)) == 1
    assert sorted((r.channel, r.state) for r in rows(h, ann)) == [
        ("now", "sent"), ("telegram", "sent"),
    ]  # fmt: skip
    # No profile yet: setup first.
    add_member(h, EVE_TG, "Eve")
    say(h, EVE, "/tomorrow now")
    assert h.tg.texts(EVE_TG)[-1] == texts.NEED_SETUP


def test_setup_ends_with_the_question(h: Harness) -> None:
    from tests.bot.test_dialog import EXAMPLE_ANSWERS, answer

    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, [*EXAMPLE_ANSWERS, "su:sum:go"])
    last = h.tg.sent("sendMessage", ANN_TG)[-1]
    assert last["text"] == texts.TOMORROW_ASK
    assert markup(last) == ["pv:s:on", "pv:s:no"]
    labels = [b["text"] for row in last["reply_markup"]["inline_keyboard"] for b in row]
    assert labels == ["Yes, at 18:00", "No"]  # two answers, none marked
    assert h.count(Notify) == 0
    press(h, ANN, "pv:s:no", message_id=7000)
    assert h.tg.texts(ANN_TG)[-1] == texts.TOMORROW_LATER and h.count(Notify) == 0
    press(h, ANN, "pv:s:on", message_id=7000)  # changed her mind on the same message
    assert "On: at 18:00" in h.tg.texts(ANN_TG)[-1]
    with h.factory() as db:
        n = db.get(Notify, ann)
        assert n is not None and n.preview == "telegram"
    # /setup again (an edit) does not ask again.
    h.tg.clear()
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, [*EXAMPLE_ANSWERS, "su:sum:go"])
    assert texts.TOMORROW_ASK not in h.tg.texts(ANN_TG)


# --- nothing open, nothing personal in the logs, the purge, the state row ----------------------


def test_no_write_is_open_while_telegram_answers(h: Harness) -> None:
    """The job, "show it now", every card and a swap from the preview: whenever the bot waits
    for Telegram, the Hub could write at once."""
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    path = _db_path(h)
    held: list[str] = []
    probed: list[str] = []

    def probe(method: str) -> None:
        probed.append(method)
        if not _write_lock_free(path):
            held.append(method)

    h.tg.probe = probe
    row, summary_id = sent_preview(h, ann, ANN_TG)
    assert probed.count("sendPhoto") >= 3  # uploads, each followed by its own short write
    say(h, ANN, "/tomorrow now")
    press(h, ANN, f"pv:how:{row.id}", message_id=summary_id)
    press(h, ANN, f"pv:swap:{row.id}", message_id=summary_id)
    slot = plan_of(h, ann, WED)["day"]["exercises"][0]["slot_id"]
    press(h, ANN, f"sw:{slot}", message_id=summary_id)
    with h.factory() as db:
        action = db.scalar(select(BotAction).where(BotAction.user_id == ann))
        assert action is not None
    press(h, ANN, f"swp:{action.id}:0", message_id=action.message_id)
    press(h, ANN, "pv:off", message_id=summary_id)
    assert held == []
    assert {"sendMessage", "sendPhoto", "editMessageReplyMarkup", "editMessageText"} <= set(probed)


def test_preview_logs_hold_ids_only(
    h: Harness, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_owner(h)
    ann = demo_member(h, ANN_TG, "Ann", monkeypatch)
    ben = member(h, BEN_TG, "Ben")
    h.tg.fail("sendMessage", 0)  # Ann's summary is lost to the network
    with caplog.at_level(logging.DEBUG):
        at(h, MON_18)
        h.step()  # a rest day: skipped
        at(h, TUE_18)
        h.step()  # Ann fails, Ben is sent
        say(h, ANN, "/tomorrow now")
    lines = [r.getMessage() for r in caplog.records if r.name.startswith("homehub_fitness")]
    mine = [ln for ln in lines if ln.startswith("preview")]
    assert f"preview: member {ann}, 2026-12-01: rest" in mine
    assert f"preview: member {ann}, 2026-12-02: error:network" in mine
    assert f"preview: member {ben}, 2026-12-02: sent with 4 cards" in mine
    text = "\n".join(lines).lower()
    plan = plan_of(h, ann, WED)
    for e in plan["day"]["exercises"]:
        assert e["name_en"].lower() not in text and e["exercise_id"] not in text
    for secret in ("ann", "ben", "lower a", " kg", "squat", "first time"):
        assert secret not in text, secret


def test_previews_are_purged_after_60_days(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    now = h.clock.now()
    with h.factory() as db:
        for days, state in ((61.0, "sent"), (58.5, "skipped")):
            at_ = now - timedelta(days=days)
            db.add(
                PreviewRow(
                    user_id=ann, for_date=at_.date(), channel="telegram", state=state,
                    attempts=1, claimed_at=at_,
                )
            )  # fmt: skip
        db.commit()
    h.clock.advance(24 * HOUR)  # the next day's clean-up: 62 and 59.5 days old now
    h.step()
    assert [r.state for r in rows(h, ann)] == ["skipped"]  # under 60 days: kept
    h.clock.advance(24 * HOUR)  # 60.5 days
    h.step()
    assert rows(h, ann) == []
    assert h.count(Notify) == 1  # the member's choice is data: never purged


def test_outbound_state_is_written_for_the_web(h: Harness, factory: sessionmaker[Session]) -> None:
    with h.factory() as db:
        row = group.get_state(db, "outbound")
        assert row is not None
        assert row.value == {
            "preview": {"mode": "on"},
            "linkcheck": {"mode": "off"},
            "mail": {"mode": "off", "provider": "Google (Gmail)"},
            "garmin": {"mode": "off"},
            "prices": {"mode": "off"},
        }
        stamp = row.updated_at
    h.clock.advance(500)
    h.runner.publish_outbound()  # nothing changed: nothing is written
    with h.factory() as db:
        assert (group.get_state(db, "outbound") or row).updated_at == stamp
    h.runner.publish_outbound(mail={"mode": "smtp", "state": "ok"})
    with h.factory() as db:
        value = (group.get_state(db, "outbound") or row).value
    assert value["mail"] == {"mode": "smtp", "state": "ok", "provider": "Google (Gmail)"}
    assert value["preview"] == {"mode": "on"}


def test_a_session_already_started_is_not_previewed(h: Harness) -> None:
    setup_owner(h)
    ann = member(h, ANN_TG, "Ann")
    with h.factory() as db:  # Wednesday's session logged ahead (a date typed in the Hub)
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        from homehub_fitness.schemas import WorkoutIn

        workouts.create_workout(ctx, require_profile(ctx), WorkoutIn(date=WED, client_id="w3"))
        assert db.scalar(select(Workout.id).where(Workout.user_id == ann)) is not None
    at(h, TUE_18)
    h.step()
    assert h.tg.sent(chat_id=ANN_TG) == []
    assert [(r.state, r.reason) for r in rows(h, ann)] == [("skipped", "started")]
    say(h, ANN, "/tomorrow now")
    assert h.tg.texts(ANN_TG)[-1] == (
        "Tomorrow · Wed 2 Dec: that session is already started or done."
    )
