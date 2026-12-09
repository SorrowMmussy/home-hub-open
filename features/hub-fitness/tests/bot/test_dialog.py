"""Setup in private, programs and meal plans on demand.

Synthetic people and numbers only; Telegram is the fake one, the socket guard stays on. The
clock moves a few seconds between answers, as a person's would (the flood guard counts presses).
"""

from collections.abc import Callable, Sequence
from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from homehub_fitness.bot import dialogs, texts
from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot.runner import Runner
from homehub_fitness.bot.telegram import parse_update
from homehub_fitness.models import (
    BotAction,
    BotDialog,
    MealPlan,
    Member,
    Profile,
    Program,
    ProgramDay,
    Target,
)
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import profile
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    BOT_NAME,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    Harness,
    add_member,
    make_runtime,
    setup_owner,
    user,
)
from tests.conftest import EXAMPLE, TODAY, WEEK

ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
OWNER = user(OWNER_TG, "Alice", "alice")
EXAMPLE_ANSWERS = [
    "su:goal:lose", "su:pace:steady", "su:sex:m", "1990", "182", "86", "su:act:moderate",
    "su:days:4", "su:wd:2", "su:wd:4", "su:wd:3", "su:wd:6", "su:wd:ok", "su:exp:some",
    "su:equip:gym", "su:equip:ok", "su:diet:omnivore", "su:excl:ok", "su:meals:4",
    "su:budget:55", "su:shops:lidl", "su:shops:maxima", "su:shops:rimi", "su:shops:ok",
]  # fmt: skip


def answer(h: Harness, who: dict[str, Any], steps: Sequence[str], gap: float = 4) -> None:
    """Each answer in its own cycle, a few seconds apart: a button press or a typed text."""
    for step in steps:
        h.clock.advance(gap)
        if step.startswith(("su:", "pday:", "rcp:", "pundo:")):
            h.tg.press(who, step)
        else:
            h.tg.text(who, step)
        h.step()


def dialog(h: Harness, member_id: int) -> BotDialog | None:
    with h.factory() as db:
        return db.get(BotDialog, member_id)


def profile_of(h: Harness, member_id: int) -> Profile | None:
    with h.factory() as db:
        return db.scalar(select(Profile).where(Profile.user_id == member_id))


def setup_service(h: Harness, member_id: int, **overrides: Any) -> None:
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)
        profile.setup(ctx, ProfileIn(**(EXAMPLE | overrides)))


def private_texts(h: Harness, tg: int) -> list[str]:
    return h.tg.texts(tg)


def plan_versions(h: Harness, member_id: int) -> tuple[int, int]:
    """(the highest version, the current version) of this week's plan."""
    with h.factory() as db:
        top = db.scalar(
            select(func.max(MealPlan.version)).where(
                MealPlan.user_id == member_id, MealPlan.week == WEEK
            )
        )
        cur = db.scalar(
            select(MealPlan.version).where(
                MealPlan.user_id == member_id, MealPlan.week == WEEK, MealPlan.is_current
            )
        )
    return int(top or 0), int(cur or 0)


def last_buttons(h: Harness, chat: int) -> list[str]:
    return [b for b in h.tg.buttons(chat) if b]


def buttons_of(body: dict[str, Any]) -> list[str]:
    markup = body.get("reply_markup") or {"inline_keyboard": []}
    return [
        b.get("callback_data") or b.get("url") for row in markup["inline_keyboard"] for b in row
    ]


# --- the dialog builds targets, a program and a week of meals -------------------------------


def test_setup_dialog_builds_the_example_profile(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    first = h.tg.sent("sendMessage", ANN_TG)[-1]
    assert "Your goal?" in first["text"] and dialogs.INTRO.strip()[:20] in first["text"]
    answer(h, ANN, EXAMPLE_ANSWERS)
    row = dialog(h, ann)
    assert row is not None and row.step == "sum"
    summary = h.tg.texts(ANN_TG)[-1]
    assert "<b>2,350 kcal · 170 g protein</b> a day" in summary
    assert "70 g fat · 260 g carbs" in summary
    assert "Why these numbers" in summary and "not medical advice" in summary
    assert "su:sum:go" in last_buttons(h, ANN_TG)
    h.tg.clear()
    answer(h, ANN, ["su:sum:go"])
    assert dialog(h, ann) is None  # the answers are health data: gone on finish
    p = profile_of(h, ann)
    assert p is not None
    want = ProfileIn(**EXAMPLE).model_dump()
    got = {name: getattr(p, name) for name in want}
    got["height_cm"], got["weight_kg"] = float(got["height_cm"]), float(got["weight_kg"])
    got["weekly_budget_eur"] = float(got["weekly_budget_eur"])
    assert got == want
    with h.factory() as db:
        target = db.scalar(select(Target).where(Target.user_id == ann))
        program = db.scalar(select(Program).where(Program.user_id == ann, Program.is_active))
        weeks = db.scalars(select(MealPlan.week).where(MealPlan.user_id == ann)).all()
    assert target is not None and (target.kcal, target.protein_g) == (2350, 170)
    assert program is not None and program.template == "upper_lower"
    assert list(weeks) == [WEEK]
    sent = h.tg.texts(ANN_TG)
    assert sent[0] == texts.WORKING  # the summary became "Working on it…" before the work
    assert sent[1].startswith(texts.SETUP_READY)
    assert any(t.startswith("<b>Mon · Upper A</b> · about") for t in sent)
    assert any(t.startswith("<b>Meals · week 49</b>") for t in sent)
    assert sent[-2] == texts.SETUP_NEXT
    assert sent[-1] == texts.TOMORROW_ASK  # the last question, asked once


def test_only_the_open_step_takes_a_press_and_cancel_keeps_nothing(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, ["su:goal:lose"])
    h.tg.clear()
    answer(h, ANN, ["su:goal:gain"])  # an old message's button
    assert h.tg.answers() == [texts.EXPIRED_BUTTON]
    row = dialog(h, ann)
    assert row is not None and row.step == "pace" and row.data["goal"] == "lose"
    answer(h, ANN, ["su:pace:faster", "su:x:-"])
    assert dialog(h, ann) is None
    assert h.tg.texts(ANN_TG)[-1] == dialogs.CANCELLED
    assert profile_of(h, ann) is None
    answer(h, ANN, ["su:sex:m"])  # after Cancel every setup button is dead
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON


def test_setup_carries_on_where_it_stopped(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, ["su:goal:gain", "su:pace:slow", "su:sex:f", "1993"])
    h.tg.clear()
    answer(h, ANN, ["/setup"])
    again = h.tg.texts(ANN_TG)[-1]
    assert dialogs.RESUMED in again and "Your height in cm?" in again
    row = dialog(h, ann)
    assert row is not None and row.step == "height" and row.data["birth_year"] == 1993
    answer(h, ANN, ["su:x:-", "/setup"])  # Cancel, then a fresh start
    assert "Your goal?" in h.tg.texts(ANN_TG)[-1]
    row = dialog(h, ann)
    assert row is not None and "birth_year" not in row.data


def test_bad_typed_values_are_asked_again(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, ["su:goal:maintain", "su:sex:f", "nineteen ninety"])
    row = dialog(h, ann)
    assert row is not None and row.step == "birth"
    assert "Send a year from 1930 to 2008" in h.tg.texts(ANN_TG)[-1]
    answer(h, ANN, ["1899", "1992", "999"])
    row = dialog(h, ann)
    assert row is not None and row.step == "height"
    assert "Send a height from 120 to 230 cm" in h.tg.texts(ANN_TG)[-1]
    answer(h, ANN, ["1,68 m", "heavy", "61,5 kg"])
    row = dialog(h, ann)
    assert row is not None and row.step == "act"
    assert (row.data["birth_year"], row.data["height_cm"], row.data["weight_kg"]) == (
        1992, 168.0, 61.5,
    )  # fmt: skip
    answer(h, ANN, ["su:act:light", "su:days:3", "su:wd:7", "su:wd:ok"])
    row = dialog(h, ann)
    assert row is not None and row.step == "wd"  # four days ticked for three: asked again
    assert h.tg.answers()[-1] == "Pick 3 days."
    texts_seen = " ".join(h.tg.texts())
    assert "Traceback" not in texts_seen and "validation" not in texts_seen.lower()


def test_typed_budget_and_toggles(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, [
        "su:goal:gain", "su:pace:slow", "su:sex:f", "1995", "170", "60", "su:act:very",
        "su:days:3", "su:wd:ok", "su:exp:new", "su:equip:ok",  # none ticked: refused
    ])  # fmt: skip
    assert h.tg.answers()[-1] == "Pick at least one."
    answer(h, ANN, [
        "su:equip:dumbbells", "su:equip:bench", "su:equip:ok", "su:diet:vegetarian",
        "su:excl:nuts", "su:excl:soy", "su:excl:nuts", "su:excl:ok", "su:meals:3",
        "su:budget:other", "€62,50", "su:shops:rimi", "su:shops:lidl", "su:shops:ok",
    ])  # fmt: skip
    row = dialog(h, ann)
    assert row is not None and row.step == "sum"
    d = row.data
    assert d["training_weekdays"] == [1, 3, 5]  # the default for three days
    assert d["equipment"] == ["dumbbells", "bench"]
    assert d["exclude_groups"] == ["soy"]
    assert d["weekly_budget_eur"] == 62.5
    assert d["shops"] == ["rimi", "lidl"]  # the order tapped: the first wins ties
    assert "€62.50 a week at Rimi, Lidl" in h.tg.texts(ANN_TG)[-1]


# --- adults only, no weight loss when underweight, the engine's floors ----------------------


def test_minor_is_declined(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, ["su:goal:lose", "su:pace:slow", "su:sex:f", str(TODAY.year - 17)])
    assert h.tg.texts(ANN_TG)[-1] == dialogs.MINOR
    assert dialog(h, ann) is None  # nothing kept
    assert profile_of(h, ann) is None
    with h.factory() as db:
        assert db.scalar(select(func.count()).select_from(Target)) == 0


def test_underweight_is_not_offered_lose(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, ["su:goal:lose", "su:pace:faster", "su:sex:f", "1994", "172", "52"])
    row = dialog(h, ann)
    assert row is not None and row.step == "goal"  # BMI 17.6: the goal again
    ask = h.tg.texts(ANN_TG)[-1]
    assert dialogs.THIN in ask
    assert last_buttons(h, ANN_TG) == ["su:goal:maintain", "su:goal:gain", "su:x:-"]
    answer(h, ANN, ["su:goal:lose"])  # a forged press is refused too
    assert h.tg.answers()[-1] == dialogs.TAP_BUTTONS
    answer(h, ANN, ["su:goal:maintain"])
    row = dialog(h, ann)
    assert row is not None and row.step == "act"  # the other answers are kept
    assert row.data["pace"] == "steady"


def test_the_engines_kcal_floor_is_shown(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, [
        "su:goal:lose", "su:pace:faster", "su:sex:f", "1990", "150", "45", "su:act:sedentary",
        "su:days:2", "su:wd:ok", "su:exp:new", "su:equip:bodyweight", "su:equip:ok",
        "su:diet:omnivore", "su:excl:ok", "su:meals:3", "su:budget:40", "su:shops:iki",
        "su:shops:ok",
    ])  # fmt: skip
    summary = h.tg.texts(ANN_TG)[-1]
    assert "<b>1,200 kcal" in summary  # raised to the floor, as the Hub does
    assert "the safe minimum without a doctor" in summary


# --- the dialog lives in the database (restart) and dies after a day ------------------------


def test_dialog_survives_a_restart_and_expires_after_a_day(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    ben = add_member(h, BEN_TG, "Ben")
    h.tg.text(ANN, "/setup")
    h.tg.text(BEN, "/setup")
    h.step()
    answer(h, ANN, EXAMPLE_ANSWERS[:6])
    answer(h, BEN, ["su:goal:maintain"])
    h.runner.release()  # a restart: a new process with the same database
    runner = Runner(make_runtime(h.factory), h.tg.client, h.clock, poll_timeout=0)
    assert runner.start(tries=1)
    h.runner = runner
    answer(h, ANN, [*EXAMPLE_ANSWERS[6:], "su:sum:go"])
    assert dialog(h, ann) is None
    assert profile_of(h, ann) is not None
    h.clock.advance(timedelta(hours=25).total_seconds())
    h.tg.clear()
    answer(h, BEN, ["su:sex:m"])
    assert h.tg.answers() == [texts.EXPIRED_BUTTON]
    assert dialog(h, ben) is None  # read after 24 h: deleted
    answer(h, BEN, ["1990"])  # no longer an answer to anything
    assert h.tg.texts(BEN_TG) == [texts.HINT_MEMBER]
    assert profile_of(h, ben) is None


def test_the_daily_job_deletes_forgotten_dialogs(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, ["su:goal:lose", "su:pace:slow", "su:sex:m", "1990"])
    assert dialog(h, ann) is not None
    h.clock.advance(timedelta(hours=25).total_seconds())
    h.step()  # the next day's job
    assert dialog(h, ann) is None


def test_text_at_a_button_step_still_logs(h: Harness) -> None:
    """An open setup does not swallow other messages: a journal note is still a note."""
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, ["journal: synthetic note for the test"])
    assert h.tg.texts(ANN_TG)[-1].startswith(texts.JOURNAL_SAVED)
    row = dialog(h, ann)
    assert row is not None and row.step == "goal"


# --- /setup again: an edit through profile.update -------------------------------------------


def test_setup_again_edits_and_offers_a_new_program(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    h.tg.text(ANN, "/setup")
    h.step()
    first = h.tg.texts(ANN_TG)[-1]
    assert dialogs.INTRO_EDIT.strip()[:20] in first
    assert "su:goal:lose" in last_buttons(h, ANN_TG)
    markup = h.tg.sent("sendMessage", ANN_TG)[-1]["reply_markup"]
    labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
    assert "✓ Lose weight" in labels  # the current answer is marked
    answer(h, ANN, [
        "su:goal:lose", "su:pace:steady", "su:sex:m", "su:birth:keep", "su:height:keep",
        "su:weight:keep", "su:act:moderate", "su:days:3", "su:wd:ok", "su:exp:some",
        "su:equip:ok", "su:diet:omnivore", "su:excl:ok", "su:meals:4", "su:budget:55",
        "su:shops:ok", "su:sum:go",
    ])  # fmt: skip
    done = h.tg.texts(ANN_TG)[-1]
    assert done.startswith(texts.SAVED)
    assert texts.TARGETS_SAME in done and texts.PROGRAM_OUTDATED in done
    p = profile_of(h, ann)
    assert p is not None and (p.training_days, p.training_weekdays, p.version) == (3, [1, 3, 5], 2)
    assert dialog(h, ann) is None
    with h.factory() as db:  # the program is the member's to renew: not replaced behind their back
        assert db.scalar(select(func.count()).where(Program.user_id == ann)) == 1


def test_setup_again_with_no_change_changes_nothing(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    h.tg.text(ANN, "/setup")
    h.step()
    answer(h, ANN, [
        "su:goal:lose", "su:pace:steady", "su:sex:m", "su:birth:keep", "su:height:keep",
        "su:weight:keep", "su:act:moderate", "su:days:4", "su:wd:ok", "su:exp:some",
        "su:equip:ok", "su:diet:omnivore", "su:excl:ok", "su:meals:4", "su:budget:55",
        "su:shops:ok", "su:sum:go",
    ])  # fmt: skip
    assert h.tg.texts(ANN_TG)[-1] == texts.SETUP_UNCHANGED
    p = profile_of(h, ann)
    assert p is not None and p.version == 1


# --- asked in the group, answered in private ------------------------------------------------


def test_group_request_is_answered_in_private(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    asks = ["/plan", f"@{BOT_NAME} program", f"@{BOT_NAME} meal plan", "/shop", "/today",
            "/targets", f"/program@{BOT_NAME}"]  # fmt: skip
    for text in asks:
        h.clock.advance(4)
        h.tg.clear()
        h.tg.text(ANN, text, GROUP)
        h.step()
        group = h.tg.texts(GROUP_ID)
        assert group == [texts.SENT_PRIVATE], text
        assert h.tg.texts(ANN_TG), text
        assert "kcal" not in " ".join(group)  # nothing of the member's shows in the group
    h.tg.clear()
    h.tg.text(ANN, f"@{BOT_NAME} what is the weather", GROUP)
    h.step()
    assert h.tg.texts(GROUP_ID) == [] and h.tg.texts(ANN_TG) == []
    h.tg.clear()
    h.tg.text(ANN, "/setup", GROUP)
    h.step()
    assert h.tg.texts(GROUP_ID) == [texts.SENT_PRIVATE]
    assert "Your goal?" in h.tg.texts(ANN_TG)[0]


def test_no_private_chat_yet_shows_the_start_button(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    with h.factory() as db:
        row = db.get(Member, ann)
        assert row is not None
        row.can_dm = False
        db.commit()
    h.tg.text(ANN, "/program", GROUP)
    h.step()
    assert h.tg.texts(GROUP_ID) == [texts.open_private_for("program")]
    assert h.tg.buttons(GROUP_ID) == [texts.start_url(BOT_NAME)]
    assert h.tg.texts(ANN_TG) == []


def test_needs_a_profile_first(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    for text in ("/plan", "/program", "/shop", "/today", "/targets", "/plan new"):
        h.clock.advance(4)
        h.tg.clear()
        h.tg.text(ANN, text)
        h.step()
        assert h.tg.texts(ANN_TG) == [texts.NEED_SETUP], text


# --- the same numbers as the Hub ------------------------------------------------------------


def test_plan_text_matches_the_api(
    h: Harness, client: TestClient, setup_user: Callable[..., dict[str, Any]]
) -> None:
    """The owner (Hub user 1, linked) set up in the Hub; the bot shows the Hub's numbers."""
    setup_owner(h)
    setup_user()
    plan = client.get(f"/api/fitness/plans/{WEEK}").json()
    shop = client.get(f"/api/fitness/shopping/{WEEK}").json()
    prog = client.get("/api/fitness/program").json()["program"]
    today = client.get("/api/fitness/today").json()
    sent: dict[str, str] = {}
    for command in ("/plan", "/shop", "/program", "/today"):
        h.clock.advance(4)
        h.tg.clear()
        h.tg.text(OWNER, command)
        h.step()
        sent[command] = "\n".join(h.tg.texts(OWNER_TG))
    days = [d for d in plan["days"] if d["entries"]]
    assert days
    for d in days:
        line = (
            f"<b>{rp.day_label(date.fromisoformat(d['date']))}</b> · {rp.kcal(d['kcal'])} · "
            f"{rp.grams(d['protein_g'])} protein"
        )
        assert line in sent["/plan"]
    s = plan["summary"]
    assert f"Week {rp.approx(s['cost_eur'], s['estimate'])}" in sent["/plan"]
    total = shop["totals"]["to_buy_eur"]
    assert f"(estimate): {rp.approx(total)}" in sent["/shop"]
    names = {x["shop_id"]: x["name"] for x in shop["shops"]}
    assert f"At {names[shop['shop_id']]} (estimate)" in sent["/shop"]
    for day in prog["days"]:
        head = f"<b>{rp.WEEKDAYS[day['weekday'] - 1]} · {day['name']}</b> · "
        assert head + rp.about_minutes(day["est_min"]) in sent["/program"]
        for n, slot in enumerate(day["slots"], 1):
            assert f"{n}. {slot['name_en']}: {slot['sets']} × " in sent["/program"]
    t = today["targets"]
    assert f"of {rp.kcal(t['kcal'])} · " in sent["/today"]
    for meal in today["meals"]:
        assert f"{rp.esc(meal['short_en'])} · {rp.kcal(meal['kcal'])} ·" in sent["/today"]


def test_day_and_recipe_buttons(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    h.tg.text(ANN, "/plan")
    h.step()
    buttons = last_buttons(h, ANN_TG)
    assert buttons[0] == f"pday:{TODAY.isoformat()}"
    assert not any(b.startswith("pundo:") for b in buttons)  # no Undo on a plain /plan
    h.tg.clear()
    answer(h, ANN, [buttons[0]])
    day = h.tg.texts(ANN_TG)[-1]
    assert day.startswith(f"<b>{rp.day_label(TODAY)}</b>")
    recipes = last_buttons(h, ANN_TG)
    assert recipes and all(b.startswith(f"rcp:{TODAY.isoformat()}:") for b in recipes)
    h.tg.clear()
    answer(h, ANN, [recipes[-1]])
    page = "\n".join(h.tg.texts(ANN_TG))
    assert "<b>Ingredients</b>" in page and "<b>Steps</b>" in page
    h.tg.clear()
    answer(h, ANN, [f"rcp:{TODAY.isoformat()}:nosuchslot", "pday:not-a-date",
                    "pday:1900-01-01", "rcp:9999-12-31:dinner"])  # fmt: skip
    assert h.tg.answers() == [
        texts.MEAL_GONE, texts.EXPIRED_BUTTON, texts.NO_MEALS_THAT_DAY, texts.MEAL_GONE,
    ]  # fmt: skip


# --- new plan and new program on demand, with Undo; 10 a day --------------------------------


def test_new_plan_and_undo(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    assert plan_versions(h, ann) == (1, 1)
    h.tg.clear()
    h.tg.text(ANN, "/plan new")
    h.step()
    assert plan_versions(h, ann) == (2, 2)
    first = next(c for c in h.tg.calls if c.method in ("sendMessage", "editMessageText"))
    assert (first.method, first.body["text"]) == ("sendMessage", texts.WORKING)
    assert h.tg.sent("editMessageText", ANN_TG)[-1]["message_id"] == h.tg.next_message
    edited = h.tg.sent("editMessageText", ANN_TG)[-1]
    assert edited["text"].startswith("<b>Meals · week 49</b>")
    undo = [b for b in last_buttons(h, ANN_TG) if b.startswith("pundo:")]
    assert len(undo) == 1
    h.tg.clear()
    answer(h, ANN, undo)
    assert plan_versions(h, ann) == (2, 1)
    assert h.tg.texts(ANN_TG)[-1].startswith(texts.PLAN_UNDONE)
    assert h.tg.answers()[-1] == texts.DONE
    answer(h, ANN, undo)  # pressed again: nothing more
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    assert plan_versions(h, ann) == (2, 1)


def test_undo_of_an_older_plan_is_refused(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    h.tg.text(ANN, "/plan new")
    h.step()
    undo = [b for b in last_buttons(h, ANN_TG) if b.startswith("pundo:")]
    answer(h, ANN, ["/plan new"])
    answer(h, ANN, undo)  # the first new plan's Undo, after a second new plan
    assert h.tg.answers()[-1] == texts.CHANGED_SINCE
    assert plan_versions(h, ann) == (3, 3)


def test_someone_elses_undo_is_refused(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    ben = add_member(h, BEN_TG, "Ben")
    setup_service(h, ann)
    setup_service(h, ben)
    h.tg.text(ANN, "/plan new")
    h.step()
    undo = [b for b in last_buttons(h, ANN_TG) if b.startswith("pundo:")]
    h.tg.clear()
    answer(h, BEN, undo)
    assert h.tg.answers() == [texts.NOT_YOURS]
    assert plan_versions(h, ann) == (2, 2)


def test_new_program_and_undo(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    setup_service_program_change = {"training_days": 3, "training_weekdays": [1, 3, 5]}
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, ann, today=h.runner.bot.today(), now=h.clock.now)
        profile.update(ctx, ProfileIn(**(EXAMPLE | setup_service_program_change)))
        first = db.scalar(select(Program.id).where(Program.user_id == ann, Program.is_active))
    h.tg.clear()
    h.tg.text(ANN, "/program new")
    h.step()
    with h.factory() as db:
        active = db.scalar(select(Program).where(Program.user_id == ann, Program.is_active))
        assert active is not None
        days = db.scalar(select(func.count()).where(ProgramDay.program_id == active.id))
    assert active.id != first and active.days_per_week == 3
    assert active.starts_on == TODAY + timedelta(days=7)  # next Monday, as the Hub
    sent = h.tg.texts(ANN_TG)
    assert sent[0].startswith("New program from Mon 7 Dec. Your history stays.")
    assert len(sent) == 1 + int(days or 0)  # the header and one message per training day
    undo = buttons_of(h.tg.sent("sendMessage", ANN_TG)[0])
    assert len(undo) == 1 and undo[0].startswith("pundo:")
    h.tg.clear()
    answer(h, ANN, undo)
    with h.factory() as db:
        back = db.scalar(select(Program).where(Program.user_id == ann, Program.is_active))
        count = db.scalar(select(func.count()).where(Program.user_id == ann))
    assert back is not None and back.id == first and back.ended_on is None
    assert count == 2  # nothing deleted
    assert h.tg.texts(ANN_TG)[-1] == texts.PROGRAM_UNDONE


def test_ten_generations_a_day(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    answer(h, ANN, ["/plan new"] * 8 + ["/program new"] * 2, gap=5)
    assert plan_versions(h, ann) == (9, 9)
    h.tg.clear()
    answer(h, ANN, ["/plan new", "/program new"], gap=5)
    assert h.tg.texts(ANN_TG) == [texts.GENERATE_LIMIT, texts.GENERATE_LIMIT]
    assert plan_versions(h, ann) == (9, 9)
    h.clock.advance(timedelta(days=1).total_seconds())
    answer(h, ANN, ["/plan new"])  # a day later: again
    assert plan_versions(h, ann)[0] == 10


def test_replayed_request_generates_once(h: Harness) -> None:
    """A crash between "handled" and "offset saved" replays the update: one plan, not two."""
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    raw = h.tg.text(ANN, "/plan new")
    h.step()
    update = parse_update(raw)
    assert update is not None
    h.runner.handle(update)
    assert plan_versions(h, ann) == (2, 2)
    with h.factory() as db:
        kinds = db.scalars(select(BotAction.kind).where(BotAction.user_id == ann)).all()
    assert list(kinds) == ["plan"]


def test_a_lost_working_message_does_not_stop_the_plan(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    setup_service(h, ann)
    h.tg.clear()
    h.tg.fail("sendMessage", 0)  # "Working on it…" meets a dropped connection
    h.tg.text(ANN, "/plan new")
    h.step()
    assert plan_versions(h, ann) == (2, 2)
    sent = h.tg.sent("sendMessage", ANN_TG)
    assert sent[0]["text"] == texts.WORKING  # tried, lost
    assert sent[-1]["text"].startswith("<b>Meals · week 49</b>")  # the plan came anyway
    assert any(b.startswith("pundo:") for b in buttons_of(sent[-1]))
