"""The ``/setup`` dialog: short questions in the private chat
that build a :class:`schemas.ProfileIn` for ``profile.setup`` (or ``profile.update``).

This module is the state machine only: the steps, what each answer does, the question and its
buttons, and the profile built from the answers. No database and no Telegram: the handler
(``bot/handlers/programs.py``) keeps the answers in the member's ``fitness_bot_dialogs`` row
(kind ``setup``), so a restart loses nothing, and deletes the row on finish, on cancel and after
24 h (the answers are health data).

Order: goal → pace → sex → birth year → height → weight → activity → training days → weekdays
→ experience → equipment → diet → foods to skip → meals a day → weekly budget → shops →
summary. Pace is asked for lose and gain only; "Other" budget asks for a typed amount. Not asked:
``session_min`` 60, ``max_cook_min`` 30, ``meal_prep`` (an edit keeps the profile's values).

The answers are a dict of ``ProfileIn`` fields plus ``_mode`` (``new`` or ``edit``), ``_seen``
(the steps answered in this run) and ``_other`` (a typed budget). The next step is the first
needed step not seen yet, so an edit walks every question with the current answer marked, and a
step can be asked again (the BMI guard) without losing the others.

After a first setup the handler asks one more question, outside the dialog row:
:func:`tomorrow_question`: two buttons, none chosen in advance; No writes
nothing and nothing asks again.

Guards for friends (the Hub is unchanged): under 18 the bot declines and keeps nothing; with a
BMI under 18.5 the goal "lose" is not offered (one plain sentence says why). The kcal floors and
the deficit cap stay the engine's; the summary shows them as the Hub does.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import ValidationError

from homehub_fitness.bot import texts
from homehub_fitness.bot.render_plans import esc, money, plural, targets_block
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.models import Profile
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services.common import LEVEL_HELP, LEVEL_WORDS, level_word

KIND = "setup"
VERB = "su"
ADULT = 18
MIN_YEAR = 1930
THIN_BMI = 18.5
DEFAULTS: dict[str, Any] = {"session_min": 60, "max_cook_min": 30, "meal_prep": True}
DEFAULT_WEEKDAYS = {
    2: [1, 4],
    3: [1, 3, 5],
    4: [1, 2, 4, 5],
    5: [1, 2, 3, 5, 6],
    6: [1, 2, 3, 4, 5, 6],
}
BUDGETS = (40, 55, 70, 90)
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

STEPS = (
    "goal", "pace", "sex", "birth", "height", "weight", "act", "days", "wd", "exp", "equip",
    "diet", "excl", "meals", "budget", "money", "shops", "sum",
)  # fmt: skip
TYPED = frozenset({"birth", "height", "weight", "money"})
TOGGLES = frozenset({"wd", "equip", "excl", "shops"})
FIELD_STEP = {
    "goal": "goal", "pace": "pace", "sex": "sex", "birth_year": "birth", "height_cm": "height",
    "weight_kg": "weight", "activity": "act", "training_days": "days",
    "training_weekdays": "wd", "experience": "exp", "equipment": "equip", "diet": "diet",
    "exclude_groups": "excl", "exclude_ingredients": "excl", "meals_per_day": "meals",
    "weekly_budget_eur": "budget", "shops": "shops",
}  # fmt: skip
STEP_FIELD = {
    "goal": "goal", "pace": "pace", "sex": "sex", "birth": "birth_year", "height": "height_cm",
    "weight": "weight_kg", "act": "activity", "days": "training_days",
    "wd": "training_weekdays", "exp": "experience", "equip": "equipment", "diet": "diet",
    "excl": "exclude_groups", "meals": "meals_per_day", "budget": "weekly_budget_eur",
    "money": "weekly_budget_eur", "shops": "shops",
}  # fmt: skip

GOALS = (("lose", "Lose weight"), ("maintain", "Stay the same"), ("gain", "Gain"))
PACES = {
    "lose": (("slow", "Slow"), ("steady", "Steady"), ("faster", "Faster")),
    "gain": (("slow", "Slow"), ("steady", "Steady")),
}
SEXES = (("m", "Male"), ("f", "Female"))
ACTIVITY = (
    ("sedentary", "Sedentary", "Sitting most of the day, no workouts"),
    ("light", "Lightly active", "Desk job and 1–2 workouts a week"),
    ("moderate", "Moderately active", "Desk job and 3–5 workouts a week"),
    ("very", "Very active", "On your feet all day, or 6 workouts a week"),
    ("extra", "Extra active", "Physical job and hard training"),
)
EXPERIENCE = tuple(LEVEL_WORDS.items())  # Beginner, Intermediate, Advanced: one word table
EQUIPMENT = (
    ("gym", "Gym"), ("dumbbells", "Dumbbells"), ("bench", "Bench"),
    ("pullup-bar", "Pull-up bar"), ("bands", "Bands"), ("bodyweight", "Bodyweight only"),
)  # fmt: skip
DIETS = (("omnivore", "Omnivore"), ("pescatarian", "Pescatarian"), ("vegetarian", "Vegetarian"))
MEALS = (2, 3, 4, 5)

CANCEL = "Cancel"
DONE = "Done"
KEEP = "Keep"
TAP_BUTTONS = "Tap one of the buttons."
THIN = (
    "Your weight is under a healthy BMI (18.5), so I do not make weight-loss plans. Choose to "
    "stay the same or to gain."
)
MINOR = "Sorry: I make plans for adults only (18 and over). Nothing was saved."
CANCELLED = "Setup stopped. Nothing was saved."
CANCELLED_EDIT = "Setup stopped. Nothing was changed."
ASK_AGAIN = "Please answer this one again."
RESUMED = "Carrying on where you stopped (Cancel starts over)."
INTRO = "Two minutes, short questions. Everything stays private.\n\n"
INTRO_EDIT = "Change your answers: the current one is marked ✓. Nothing changes until you save.\n\n"

Keyboard = dict[str, Any]


@dataclass(frozen=True)
class Outcome:
    """What one answer did: ``ok``, or ``again`` (``text`` says why, the step stays), or ``minor``
    (end the dialog, keep nothing)."""

    kind: str
    text: str = ""


OK = Outcome("ok")


# --- the answers --------------------------------------------------------------------------


def start(profile: Profile | None) -> dict[str, Any]:
    """Fresh answers, or the profile's current ones for an edit (``/setup`` again)."""
    if profile is None:
        return {"_mode": "new", "_seen": [], **DEFAULTS}
    data: dict[str, Any] = {"_mode": "edit", "_seen": []}
    for name in ProfileIn.model_fields:
        value = getattr(profile, name)
        if isinstance(value, list):
            value = list(value)
        elif name in ("height_cm", "weight_kg", "weekly_budget_eur", "protein_g_per_kg"):
            value = None if value is None else float(value)
        data[name] = value
    if data.get("weekly_budget_eur") not in BUDGETS:
        data["_other"] = True
    return data


def editing(data: dict[str, Any]) -> bool:
    return data.get("_mode") == "edit"


def bmi(data: dict[str, Any]) -> float | None:
    cm, kg = data.get("height_cm"), data.get("weight_kg")
    if not cm or not kg:
        return None
    return float(kg) / (float(cm) / 100) ** 2


def too_thin(data: dict[str, Any]) -> bool:
    value = bmi(data)
    return value is not None and value < THIN_BMI


def age(data: dict[str, Any], today: date) -> int | None:
    year = data.get("birth_year")
    return None if year is None else today.year - int(year)  # the engine's age


def is_minor(data: dict[str, Any], today: date) -> bool:
    years = age(data, today)
    return years is not None and years < ADULT


def needed(step: str, data: dict[str, Any]) -> bool:
    if step == "pace":
        return data.get("goal") in PACES
    if step == "money":
        return bool(data.get("_other"))
    return True


def steps_of(data: dict[str, Any]) -> list[str]:
    return [s for s in STEPS if s != "sum" and needed(s, data)]


def next_step(data: dict[str, Any]) -> str:
    """The first needed step not answered in this run; ``sum`` when all are."""
    seen = set(data.get("_seen", ()))
    for step in STEPS:
        if step == "sum":
            break
        if needed(step, data) and (step not in seen or _missing(step, data)):
            return step
    return "sum"


def _missing(step: str, data: dict[str, Any]) -> bool:
    if step == "budget":  # "Other": the typed step answers it
        return not data.get("_other") and data.get("weekly_budget_eur") is None
    field = STEP_FIELD.get(step)
    return field is not None and data.get(field) is None


def _seen(data: dict[str, Any], step: str) -> None:
    seen = list(data.get("_seen", ()))
    if step not in seen:
        seen.append(step)
    data["_seen"] = seen


def _unsee(data: dict[str, Any], *steps: str) -> None:
    data["_seen"] = [s for s in data.get("_seen", ()) if s not in steps]


def restart(data: dict[str, Any]) -> None:
    """[Change] on the summary: walk every question again, the answers kept and marked."""
    data["_seen"] = []


def thin_guard(data: dict[str, Any]) -> bool:
    """BMI under 18.5 with the goal "lose": the goal is asked again (only stay or gain)."""
    if data.get("goal") == "lose" and too_thin(data):
        data.pop("goal", None)
        _unsee(data, "goal", "pace")
        return True
    return False


# --- answering ----------------------------------------------------------------------------


def _choices(step: str, data: dict[str, Any], catalog: Catalog) -> list[str]:
    if step == "goal":
        return [g for g, _ in GOALS if not (g == "lose" and too_thin(data))]
    if step == "pace":
        return [p for p, _ in PACES.get(str(data.get("goal")), ())]
    if step == "sex":
        return [s for s, _ in SEXES]
    if step == "act":
        return [a for a, _, _ in ACTIVITY]
    if step == "days":
        return [str(n) for n in DEFAULT_WEEKDAYS]
    if step == "wd":
        return [str(n) for n in range(1, 8)]
    if step == "exp":
        return [e for e, _ in EXPERIENCE]
    if step == "equip":
        return [e for e, _ in EQUIPMENT]
    if step == "diet":
        return [d for d, _ in DIETS]
    if step == "excl":
        return [g.id for g in catalog.meta.exclusion_groups]
    if step == "meals":
        return [str(n) for n in MEALS]
    if step == "budget":
        return [*(str(b) for b in BUDGETS), "other"]
    if step == "shops":
        return list(catalog.shops)
    return []


def _toggle(values: Sequence[Any], value: Any) -> list[Any]:
    out = list(values)
    if value in out:
        out.remove(value)
    else:
        out.append(value)
    return out


def press(step: str, value: str, data: dict[str, Any], catalog: Catalog, today: date) -> Outcome:
    """A button of ``step`` (already checked to be the open step). Toggles change the answer
    and stay on the step; ``ok`` (Done) and every pick move on."""
    if value == "keep" and step in TYPED and not _missing(step, data):
        if step == "birth" and is_minor(data, today):
            return Outcome("minor")
        if step == "weight" or step == "height":
            thin_guard(data)
        _seen(data, step)
        return OK
    if step in TOGGLES:
        return _press_toggle(step, value, data, catalog)
    if value not in _choices(step, data, catalog):
        return Outcome("again", TAP_BUTTONS)
    if step == "goal":
        if data.get("goal") != value:
            _unsee(data, "pace")
        data["goal"] = value
        if value == "maintain":
            data["pace"] = "steady"
        elif value == "gain" and data.get("pace") == "faster":
            data["pace"] = "steady"
            _unsee(data, "pace")
    elif step == "days":
        n = int(value)
        data["training_days"] = n
        if len(data.get("training_weekdays") or ()) != n:
            data["training_weekdays"] = list(DEFAULT_WEEKDAYS[n])
    elif step == "meals":
        data["meals_per_day"] = int(value)
    elif step == "budget":
        if value == "other":
            data["_other"] = True
            _unsee(data, "money")
        else:
            data["_other"] = False
            data["weekly_budget_eur"] = float(value)
    else:
        data[STEP_FIELD[step]] = value
    _seen(data, step)
    return OK


def _press_toggle(step: str, value: str, data: dict[str, Any], catalog: Catalog) -> Outcome:
    field = STEP_FIELD[step]
    current = list(data.get(field) or [])
    if value == "ok":
        if step == "wd" and len(current) != int(data.get("training_days") or 0):
            return Outcome("again", f"Pick {data.get('training_days')} days.")
        if step in ("equip", "shops") and not current:
            return Outcome("again", "Pick at least one.")
        data[field] = sorted(current) if step == "wd" else current  # none ticked is an answer
        _seen(data, step)
        return OK
    if value not in _choices(step, data, catalog):
        return Outcome("again", TAP_BUTTONS)
    item: Any = int(value) if step == "wd" else value
    data[field] = _toggle(current, item)
    return Outcome("stay")


NUMBER = re.compile(r"^\s*(?:€\s*)?(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:kg|cm|m|eur|euro|€)?\s*\.?\s*$",
                    re.IGNORECASE)  # fmt: skip


def number(text: str) -> float | None:
    """ "82,5", "82.5 kg", "182cm", "€60": the number; None for anything else."""
    m = NUMBER.match(text or "")
    return float(m.group(1).replace(",", ".")) if m else None


def typed(step: str, text: str, data: dict[str, Any], today: date) -> Outcome:
    """A typed answer to ``birth``, ``height``, ``weight`` or ``money``; a bad value is asked
    again with the range (never a stack trace)."""
    value = number(text)
    if step == "birth":
        last = today.year - ADULT
        if value is None or value != int(value) or not 1900 <= value <= today.year:
            return Outcome("again", f"Send a year from {MIN_YEAR} to {last}, for example 1990.")
        if today.year - int(value) < ADULT:
            return Outcome("minor")
        if value < MIN_YEAR:
            return Outcome("again", f"Send a year from {MIN_YEAR} to {last}.")
        data["birth_year"] = int(value)
    elif step == "height":
        if value is not None and 1.2 <= value <= 2.3:  # "1.82" m
            value *= 100
        if value is None or not 120 <= value <= 230:
            return Outcome("again", "Send a height from 120 to 230 cm, for example 178.")
        data["height_cm"] = round(value, 1)
    elif step == "weight":
        if value is None or not 35 <= value <= 300:
            return Outcome("again", "Send a weight from 35 to 300 kg, for example 82.5.")
        data["weight_kg"] = round(value, 1)
    elif step == "money":
        if value is None or not 10 <= value <= 300:
            return Outcome("again", "Send an amount from €10 to €300, for example 60.")
        data["weekly_budget_eur"] = round(value, 2)
    else:
        return Outcome("again", TAP_BUTTONS)
    _seen(data, step)
    if step in ("height", "weight"):
        thin_guard(data)
    return OK


# --- the profile --------------------------------------------------------------------------


def build(data: dict[str, Any]) -> ProfileIn | str:
    """The answers as a validated ``ProfileIn``, or the step to ask again (pydantic's errors
    become a question, never a stack trace)."""
    fields = {
        k: v for k, v in data.items() if not k.startswith("_") and k in ProfileIn.model_fields
    }
    try:
        return ProfileIn(**fields)
    except ValidationError as exc:
        for err in exc.errors():
            loc = err.get("loc") or ()
            if loc and str(loc[0]) in FIELD_STEP:
                return FIELD_STEP[str(loc[0])]
            msg = str(err.get("msg", ""))
            for name, step in FIELD_STEP.items():
                if name in msg:
                    return step
            if "pace" in msg:
                return "pace"
        return "goal"


def ask_again(data: dict[str, Any], step: str) -> None:
    """Send the dialog back to ``step`` (a value the profile rules refused)."""
    _unsee(data, step)
    if step == "money":
        _unsee(data, "budget")


# --- questions ----------------------------------------------------------------------------


def _mark(on: bool) -> str:
    return "✓ " if on else ""


def _button(step: str, value: str) -> str:
    return f"{VERB}:{step}:{value}"


def _rows(
    step: str, options: Sequence[tuple[str, str]], current: Any, per_row: int = 3
) -> list[list[texts.Button]]:
    rows: list[list[texts.Button]] = []
    for n in range(0, len(options), per_row):
        rows.append(
            [(f"{_mark(str(current) == v)}{label}", _button(step, v))
             for v, label in options[n : n + per_row]]
        )  # fmt: skip
    return rows


def _toggle_rows(
    step: str, options: Sequence[tuple[str, str]], chosen: Sequence[Any], per_row: int = 3
) -> list[list[texts.Button]]:
    picked = {str(c) for c in chosen}
    rows: list[list[texts.Button]] = []
    for n in range(0, len(options), per_row):
        rows.append(
            [(f"{_mark(v in picked)}{label}", _button(step, v))
             for v, label in options[n : n + per_row]]
        )  # fmt: skip
    rows.append([(DONE, _button(step, "ok"))])
    return rows


def _count(data: dict[str, Any], step: str) -> str:
    order = steps_of(data)
    if step not in order:
        return ""
    return f"<i>Setup {order.index(step) + 1}/{len(order)}</i>\n"


def budget_text(value: Any) -> str:
    """ "€55", or "€57.50" for a typed amount with cents."""
    v = float(value or 0)
    return money(v, cents=v != int(v))


def _shown(step: str, data: dict[str, Any]) -> str:
    """The current typed answer, for the Keep button."""
    value = data.get(STEP_FIELD[step])
    if step == "birth":
        return str(value)
    if step == "height":
        return f"{float(value or 0):g} cm"
    if step == "weight":
        return f"{float(value or 0):g} kg"
    return budget_text(value)


def question(
    step: str, data: dict[str, Any], catalog: Catalog, today: date, note: str = ""
) -> tuple[str, Keyboard]:
    """The message for ``step``: the question and its buttons (always with Cancel)."""
    head = ""
    if step == "goal" and not data.get("_seen"):
        head = INTRO_EDIT if editing(data) else INTRO
    head += _count(data, step)
    if note:
        head += f"{esc(note)}\n"
    rows: list[list[texts.Button]]
    if step == "goal":
        options = [(g, label) for g, label in GOALS if g in _choices("goal", data, catalog)]
        body = "<b>Your goal?</b>"
        if too_thin(data):
            body += f"\n{THIN}"
        rows = _rows(step, options, data.get("goal"))
    elif step == "pace":
        goal = str(data.get("goal"))
        body = "<b>How fast?</b>\n" + (
            "Slow ≈ 0.25 %, steady ≈ 0.5 %, faster ≈ 0.75 % of your weight a week."
            if goal == "lose"
            else "Slow ≈ 0.6 %, steady ≈ 1 % of your weight a month."
        )
        rows = _rows(step, PACES.get(goal, ()), data.get("pace"))
    elif step == "sex":
        body = "<b>Sex?</b> <i>For the calorie formula.</i>"
        rows = _rows(step, SEXES, data.get("sex"))
    elif step == "birth":
        body = (
            f"<b>Your birth year?</b> Send it as a number, for example 1990. "
            f"Adults only ({ADULT}+)."
        )
        rows = []
    elif step == "height":
        body = "<b>Your height in cm?</b> For example 178."
        rows = []
    elif step == "weight":
        body = "<b>Your weight in kg?</b> For example 82.5."
        rows = []
    elif step == "act":
        lines = [f"• <b>{label}</b>: {example}" for _, label, example in ACTIVITY]
        body = "<b>Daily activity?</b>\n" + "\n".join(lines)
        rows = _rows(step, [(a, label) for a, label, _ in ACTIVITY], data.get("activity"), 1)
    elif step == "days":
        body = "<b>How many days a week do you want to train?</b>"
        rows = _rows(
            step, [(str(n), str(n)) for n in DEFAULT_WEEKDAYS], data.get("training_days"), 5
        )
    elif step == "wd":
        n = int(data.get("training_days") or 0)
        body = f"<b>Which days?</b> Pick {n}, then Done."
        days = [(str(i), WEEKDAY_NAMES[i - 1]) for i in range(1, 8)]
        rows = _toggle_rows(step, days, data.get("training_weekdays") or [], 4)
    elif step == "exp":
        lines = [f"• <b>{label}</b>: {LEVEL_HELP[level]}" for level, label in EXPERIENCE]
        body = "<b>Your training level?</b>\n" + "\n".join(lines)
        rows = _rows(step, EXPERIENCE, data.get("experience"))
    elif step == "equip":
        body = (
            "<b>What can you train with?</b> Tap all that apply, then Done. "
            "Gym includes everything."
        )
        rows = _toggle_rows(step, EQUIPMENT, data.get("equipment") or [], 2)
    elif step == "diet":
        body = "<b>Diet?</b>"
        rows = _rows(step, DIETS, data.get("diet"))
    elif step == "excl":
        body = "<b>Foods to skip?</b> Tap any, then Done."
        groups = [(g.id, g.name) for g in catalog.meta.exclusion_groups]
        rows = _toggle_rows(step, groups, data.get("exclude_groups") or [], 3)
    elif step == "meals":
        body = "<b>Meals a day?</b>"
        rows = _rows(step, [(str(n), str(n)) for n in MEALS], data.get("meals_per_day"), 4)
    elif step == "budget":
        body = "<b>Weekly food budget?</b>"
        current = data.get("weekly_budget_eur")
        chosen = (
            "other"
            if data.get("_other")
            else (
                str(int(current)) if current is not None and float(current) == int(current) else ""
            )
        )
        options = [(str(b), money(b, cents=False)) for b in BUDGETS] + [("other", "Other")]
        rows = _rows(step, options, chosen, 5)
    elif step == "money":
        body = "<b>Your weekly food budget in euro?</b> From 10 to 300, for example 60."
        rows = []
    elif step == "shops":
        body = (
            "<b>Where do you shop?</b> Tap one or more, then Done. "
            "The first one is used when shops tie."
        )
        shops = [(s.id, s.name) for s in catalog.shops.values()]
        rows = _toggle_rows(step, shops, data.get("shops") or [], 3)
    else:
        raise ValueError(f"no question for step {step}")
    if step in TYPED and not _missing(step, data):
        rows.append([(f"{KEEP} {_shown(step, data)}", _button(step, "keep"))])
    rows.append([(CANCEL, _button("x", "-"))])
    return head + body, texts.keyboard(*rows)


def _names(options: Sequence[tuple[str, str]], values: Sequence[Any]) -> str:
    labels = dict(options)
    return ", ".join(labels.get(str(v), str(v)) for v in values)


def recap(data: dict[str, Any], catalog: Catalog) -> str:
    """The answers in one short block (escaped)."""
    goal = dict(GOALS).get(str(data.get("goal")), "")
    if data.get("goal") in PACES:
        goal += f", {data.get('pace')!s}"
    days = [WEEKDAY_NAMES[d - 1] for d in sorted(data.get("training_weekdays") or [])]
    skip = _names([(g.id, g.name) for g in catalog.meta.exclusion_groups],
                  data.get("exclude_groups") or [])  # fmt: skip
    shops = _names([(s.id, s.name) for s in catalog.shops.values()], data.get("shops") or [])
    activity = {a: label for a, label, _ in ACTIVITY}.get(str(data.get("activity")), "")
    lines = [
        f"Goal: {goal}",
        f"Training: {plural(len(days), 'day')} ({', '.join(days)}), "
        f"{_names(EQUIPMENT, data.get('equipment') or [])}, "
        f"{level_word(data.get('experience')).lower()}",
        f"Activity: {activity}",
        f"Food: {dict(DIETS).get(str(data.get('diet')), '')}, "
        f"{data.get('meals_per_day')} meals a day" + (f", no {skip.lower()}" if skip else ""),
        f"Budget: {budget_text(data.get('weekly_budget_eur'))} a week at {shops}",
    ]
    return "\n".join(esc(line) for line in lines)


def summary(
    preview: dict[str, Any], data: dict[str, Any], catalog: Catalog
) -> tuple[str, Keyboard]:
    """The last step: the targets from ``profile.preview`` with the "why" lines, the answers,
    and [Create my plan] (an edit: [Save changes]) [Change] [Cancel]."""
    text = "\n".join(
        [
            "<b>Your daily targets</b>",
            targets_block(preview["targets"], preview.get("explanation", ()),
                          preview.get("rails", ())),
            "",
            recap(data, catalog),
        ]
    )  # fmt: skip
    go = "Save changes" if editing(data) else "Create my plan"
    keyboard = texts.keyboard(
        [(go, _button("sum", "go")), ("Change", _button("sum", "chg"))],
        [(CANCEL, _button("x", "-"))],
    )
    return text, keyboard


def tomorrow_question() -> tuple[str, Keyboard]:
    """The setup's last question: tomorrow's workout each evening? [Yes, at 18:00] [No]. The
    answers are the preview's own buttons (``pv:s:on``, ``pv:s:no``), so one tap settles it."""
    row = [(texts.TOMORROW_YES, "pv:s:on"), (texts.TOMORROW_NO, "pv:s:no")]
    return texts.TOMORROW_ASK, texts.keyboard(row)
