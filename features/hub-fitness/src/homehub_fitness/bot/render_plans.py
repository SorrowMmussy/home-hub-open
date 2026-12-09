"""Programs, meal plans, shopping lists, today and targets as bot text.

Pure: every function takes what a service returns (``program_out``, ``plan_out``,
``shopping_out``, ``recipe_page``, ``today``, ``targets``, ``preview``) and gives HTML text with
every dynamic piece escaped. Numbers are written as the Hub writes them (``ui/units.ts``):
kcal rounded to 10, whole grams, "≈ €47.80" for an estimate, "about 55 min", the real signs ×,
– and −. Telegram takes 4,096 characters a message; :func:`split` cuts at 4,000 on line breaks.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from html import escape
from types import MappingProxyType
from typing import Any

from homehub_fitness.engine.units import display_amount, format_amount, lt_key, round_to

MINUS = "−"
LIMIT = 4000
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
TO_TASTE = frozenset({"salt", "black-pepper"})
STATUS_MARK = {"eaten": "✓ ", "skipped": "✗ ", "other": "✓ "}
NONE: Mapping[str, str] = MappingProxyType({})


def esc(text: Any) -> str:
    return escape(str(text or ""), quote=False)


# --- numbers, as ui/units.ts writes them ---------------------------------------------------


def int_text(n: float) -> str:
    """ "1,234" or "−1,234"."""
    r = int(round_to(abs(n), 1))
    return f"{MINUS}{r:,}" if n < 0 and r != 0 else f"{r:,}"


def num(n: float, digits: int = 1) -> str:
    """Up to ``digits`` decimals, no trailing zeros: "82.5", "80", "−0.4" (half up)."""
    scale = 10**digits
    r = round_to(abs(n) * scale, 1) / scale
    text = f"{r:,.{digits}f}".rstrip("0").rstrip(".") if digits else f"{r:,.0f}"
    return f"{MINUS}{text}" if n < 0 and r != 0 else text


def kcal_num(n: float) -> str:
    """kcal rounded to 10: "2,350"."""
    return int_text(round_to(n, 10))


def kcal(n: float) -> str:
    return f"{kcal_num(n)} kcal"


def grams(n: float) -> str:
    return f"{int_text(n)} g"


def money(n: float, cents: bool = True) -> str:
    """ "€47.80", or "€52" in whole euros."""
    v = n if cents else round_to(n, 1)
    text = f"{abs(v):,.2f}" if cents else f"{abs(v):,.0f}"
    return f"{MINUS if v < 0 else ''}€{text}"


def approx(n: float, estimate: bool = True, cents: bool = True) -> str:
    """An estimate gets "≈ "; an owner's price does not."""
    return f"≈ {money(n, cents)}" if estimate else money(n, cents)


def minutes(n: float) -> str:
    """ "25 min", "1 h 10 min", "2 h"."""
    m = max(0, int(round_to(n, 1)))
    if m < 60:
        return f"{m} min"
    h, r = divmod(m, 60)
    return f"{h} h {r} min" if r else f"{h} h"


def about_minutes(n: float) -> str:
    return f"about {minutes(round_to(n, 5))}"


def rest_text(seconds: int) -> str:
    """ "rest 3 min", "rest 90 s", "rest 2:30"."""
    if seconds <= 0:
        return "no rest"
    if seconds % 60 == 0:
        return f"rest {seconds // 60} min"
    if seconds < 120:
        return f"rest {seconds} s"
    return f"rest {seconds // 60}:{seconds % 60:02d}"


def reps_text(sets: int, lo: int, hi: int, measure: str | None = None) -> str:
    """ "3 × 5–8", "3 × 10", "3 × 30–45 s" (as the Hub's workout lines)."""
    unit = " s" if measure == "seconds" else ""
    span = str(lo) if lo == hi else f"{lo}–{hi}"
    return f"{sets} × {span}{unit}"


def amount_text(amount: float, unit: str, ingredient_id: str = "") -> str:
    """A display amount from an unrounded one."""
    if ingredient_id in TO_TASTE and amount <= 3:
        return "to taste"
    return format_amount(display_amount(amount, unit), unit, ingredient_id)


def pack_line(packs: Sequence[Mapping[str, Any]], unit: str) -> str:
    """ "1 × 1 kg", "2 × 400 g + 1 × 200 g"."""
    return " + ".join(
        f"{p['count']} × {p.get('label') or format_amount(float(p['amount']), unit)}" for p in packs
    )


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{int_text(n)} {one if n == 1 else (many or one + 's')}"


# --- dates ----------------------------------------------------------------------------------


def day_month(d: date) -> str:
    """ "30 Nov"."""
    return f"{d.day} {MONTHS[d.month - 1]}"


def day_label(d: date) -> str:
    """ "Mon 30 Nov"."""
    return f"{WEEKDAYS[d.weekday()]} {day_month(d)}"


def _date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


# --- splitting ------------------------------------------------------------------------------


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Cut a long text into messages of at most ``limit`` characters, at line breaks (a blank
    line first, then any line); a single longer line is cut hard. Tags stay within a line."""
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n\n", 0, limit + 1)
        if cut <= 0:
            cut = rest.rfind("\n", 0, limit + 1)
        if cut <= 0:
            out.append(rest[:limit])
            rest = rest[limit:]
            continue
        out.append(rest[:cut].rstrip("\n"))
        rest = rest[cut:].lstrip("\n")
    if rest:
        out.append(rest)
    return out


def join_chunks(parts: Iterable[str], limit: int = LIMIT) -> list[str]:
    """Blocks (days, sections) packed into as few messages as fit."""
    out: list[str] = []
    cur = ""
    for part in parts:
        for piece in split(part, limit):
            if cur and len(cur) + 2 + len(piece) > limit:
                out.append(cur)
                cur = ""
            cur = f"{cur}\n\n{piece}" if cur else piece
    if cur:
        out.append(cur)
    return out


# --- targets --------------------------------------------------------------------------------


def _line_value(value: float, unit: str) -> str:
    if unit == "kcal":  # whole kcal in the maths, so the lines add up (as the Hub)
        return f"{int_text(value)} kcal"
    if unit == "g":
        return f"{int_text(value)} g"
    return f"{num(value, 2)} {esc(unit)}"


def rail_text(t: Mapping[str, Any], rails: Sequence[str]) -> str | None:
    """The engine's safety rails in the Hub's words: the kcal floor, the deficit cap."""
    if "floor" in rails:
        return f"Your target is held at {kcal(t['kcal'])}, the safe minimum without a doctor."
    if "cap" in rails or "deficit_cap" in rails:
        return "We capped the deficit at 25 %."
    return None


def targets_block(
    t: Mapping[str, Any],
    explanation: Sequence[Mapping[str, Any]] = (),
    rails: Sequence[str] = (),
    *,
    why: bool = True,
) -> str:
    """ "2,350 kcal · 170 g protein a day", fat and carbs, the rail, the "why" lines."""
    lines = [
        f"<b>{kcal(t['kcal'])} · {grams(t['protein_g'])} protein</b> a day",
        f"{grams(t['fat_g'])} fat · {grams(t['carbs_g'])} carbs",
    ]
    rail = rail_text(t, rails)
    if rail:
        lines.append(f"⚠️ {rail}")
    if why and explanation:
        lines.append("")
        lines.append("<b>Why these numbers</b>")
        for line in explanation:
            value = _line_value(float(line.get("value", 0)), str(line.get("unit", "")))
            formula = f" · {esc(line['formula'])}" if line.get("formula") else ""
            lines.append(f"• {esc(line.get('label'))}: {value}{formula}")
        lines.append("<i>General guidance, not medical advice.</i>")
    return "\n".join(lines)


def targets(out: Mapping[str, Any]) -> str:
    """``/targets`` from ``profile.targets``."""
    return "<b>Your daily targets</b>\n" + targets_block(
        out["current"], out.get("explanation", ()), out.get("rails", ())
    )


# --- the program ----------------------------------------------------------------------------


def program_header(
    p: Mapping[str, Any], today: date, *, new: bool = False, equipment: Mapping[str, str] = NONE
) -> str:
    """The program's name, days, equipment, level and start; ``new``: as a freshly made one."""
    starts = _date(p["starts_on"])
    gear = ", ".join(esc(equipment.get(e, e)) for e in p.get("equipment", ()))
    lines = [f"<b>{esc(p['name'])}</b> · {plural(int(p['days_per_week']), 'day')} a week · {gear}"]
    if p.get("experience_label"):  # Beginner, Intermediate or Advanced (services.common)
        lines[0] += f" · {esc(p['experience_label'])}"
    if new:
        lines.insert(0, f"New program from {day_label(starts)}. Your history stays.")
    elif starts > today:
        lines.append(f"Starts {day_label(starts)}")
    else:
        lines.append(f"Week {max(1, (today - starts).days // 7 + 1)} · started {day_month(starts)}")
    cardio = [WEEKDAYS[d - 1] for d in p.get("optional_cardio_weekdays", ()) if 1 <= d <= 7]
    if cardio:
        lines.append(f"Optional cardio on {', '.join(cardio)}: walk or cycle 30–45 min.")
    return "\n".join(lines)


def program_day(day: Mapping[str, Any], measures: Mapping[str, str] = NONE) -> str:
    """ "Mon · Upper A · about 55 min" and numbered lines "1. Bench press: 3 × 5–8, rest 3 min"."""
    weekday = WEEKDAYS[int(day["weekday"]) - 1] if 1 <= int(day["weekday"]) <= 7 else "?"
    head = f"<b>{weekday} · {esc(day['name'])}</b>"
    if day.get("est_min"):
        head += f" · {about_minutes(float(day['est_min']))}"
    lines = [head]
    for n, s in enumerate(day.get("slots", ()), 1):
        sets = reps_text(int(s["sets"]), int(s["rep_lo"]), int(s["rep_hi"]),
                         measures.get(str(s["exercise_id"])))  # fmt: skip
        lines.append(f"{n}. {esc(s['name_en'])}: {sets}, {rest_text(int(s['rest_s']))}")
    return "\n".join(lines)


def program_days(p: Mapping[str, Any], measures: Mapping[str, str] = NONE) -> list[str]:
    """One message per training day."""
    return [program_day(d, measures) for d in p.get("days", ())]


# --- the meal plan --------------------------------------------------------------------------


def _meal_name(e: Mapping[str, Any]) -> str:
    name = esc(e.get("short_en") or e.get("recipe_id"))
    if e.get("kind") == "leftover":
        name += " (leftovers)"
    return name


def _mark(e: Mapping[str, Any]) -> str:
    log = e.get("log") or {}
    return STATUS_MARK.get(str(log.get("status") or e.get("status") or ""), "")


def plan_week(plan: Mapping[str, Any]) -> str:
    """One week message: per day the meals, kcal and protein; the target and the week's cost."""
    days = [d for d in plan.get("days", ()) if d.get("entries")]
    t = plan.get("targets") or {}
    week = str(plan.get("week", ""))
    first, last = (_date(days[0]["date"]), _date(days[-1]["date"])) if days else (None, None)
    head = f"<b>Meals · week {esc(week.rsplit('W', 1)[-1])}</b>"
    if first and last:
        head += f" · {day_month(first)} – {day_month(last)}"
    lines = [head]
    if t:
        lines.append(f"Target {kcal(t['kcal'])} · {grams(t['protein_g'])} protein a day")
    if plan.get("targets_changed_since"):
        lines.append("<i>Your targets changed since this plan: /plan new makes a fresh one.</i>")
    for d in days:
        lines.append("")
        lines.append(
            f"<b>{day_label(_date(d['date']))}</b> · {kcal(d['kcal'])} · "
            f"{grams(d['protein_g'])} protein"
        )
        for e in d["entries"]:
            lines.append(f"• {_mark(e)}{esc(e.get('slot_label'))}: {_meal_name(e)}")
    s = plan.get("summary") or {}
    if s:
        lines.append("")
        cost = approx(float(s.get("cost_eur", 0)), bool(s.get("estimate", True)))
        line = f"Week {cost} · budget {money(float(s.get('budget_eur', 0)), cents=False)}"
        if float(s.get("over_budget_eur", 0)) > 0:
            line += f" · over by {money(float(s['over_budget_eur']))}"
        lines.append(line)
    if not days:
        lines.append("No meals planned this week.")
    return "\n".join(lines)


def plan_day(day: Mapping[str, Any]) -> str:
    """One day in detail: each meal with its portion, kcal and protein."""
    lines = [
        f"<b>{day_label(_date(day['date']))}</b> · {kcal(day['kcal'])} · "
        f"{grams(day['protein_g'])} protein"
    ]
    for e in day.get("entries", ()):
        portion = float(e.get("portion") or 1)
        size = "" if portion == 1 else f" · {num(portion, 2)} portions"
        lines.append(
            f"• {_mark(e)}{esc(e.get('slot_label'))}: {_meal_name(e)}{size} · "
            f"{kcal(e['kcal'])} · {grams(e['protein_g'])} protein"
        )
    gap = day.get("gap") or {}
    if "under" in day.get("flags", ()):
        lines.append(f"<i>{kcal(-float(gap.get('kcal', 0)))} under your target.</i>")
    elif "over" in day.get("flags", ()):
        lines.append(f"<i>{kcal(float(gap.get('kcal', 0)))} over your target.</i>")
    if "protein_short" in day.get("flags", ()):
        lines.append(f"<i>{grams(-float(gap.get('protein_g', 0)))} protein short.</i>")
    lines.append("Tap a meal for its recipe.")
    return "\n".join(lines)


TAG_WORDS = {"lt-classic": "Lithuanian classic", "no-cook": "no cooking",
             "meal-prep": "good for meal prep"}  # fmt: skip


def recipe(page: Mapping[str, Any]) -> str:
    """A recipe with the amounts for the member's portion and the steps (``recipe_page``)."""
    r = page["recipe"]
    portions = float(page.get("portions") or 1)
    passive = int(r.get("total_min", 0)) - int(r.get("active_min", 0))
    meta = [f"{minutes(int(r.get('active_min', 0)))} active"]
    if passive > 0:
        meta.append(f"{minutes(passive)} more to cook")
    fridge = int(r.get("fridge_days", 0))
    meta.append(f"keeps {plural(fridge, 'day')}" if fridge > 0 else "eat fresh")
    meta += [TAG_WORDS[t] for t in r.get("tags", ()) if t in TAG_WORDS]
    lines = [f"<b>{esc(r['name_en'])}</b>", f"<i>{esc(r.get('name_lt'))}</i>", " · ".join(meta)]
    size = f"{num(portions, 2)} {'portion' if portions == 1 else 'portions'}"  # 0.25 steps
    cook = f"Cook {size}"
    if page.get("cook_note"):
        cook += f": {esc(page['cook_note'])}"
    lines.append(cook)
    p = page.get("per_portion") or {}
    if p:
        label = "Per your portion" if page.get("entry") else "Per portion"
        lines.append(
            f"{label}: {kcal(p['kcal'])} · {grams(p['protein_g'])} protein · "
            f"{grams(p['fat_g'])} fat · {grams(p['carbs_g'])} carbs"
        )
    if "cost_per_portion_eur" in page:
        est = bool(page.get("cost_is_estimate", True))
        lines.append(f"{approx(float(page['cost_per_portion_eur']), est)} a portion")
    if r.get("retired"):
        lines.append("<i>This recipe is no longer in the catalog.</i>")
    buy = [i for i in page.get("ingredients", ()) if not i.get("staple")]
    cupboard = [i for i in page.get("ingredients", ()) if i.get("staple")]

    def row(i: Mapping[str, Any]) -> str:
        return f"• {esc(i.get('name_lt'))} ({esc(i.get('name_en'))}): {esc(i.get('display'))}"

    if buy:
        lines += ["", "<b>Ingredients</b>", *(row(i) for i in buy)]
    if cupboard:
        lines += ["", "<b>From the cupboard</b>", *(row(i) for i in cupboard)]
    steps = list(r.get("steps", ()))
    if steps:
        lines += ["", "<b>Steps</b>", *(f"{n}. {esc(s)}" for n, s in enumerate(steps, 1))]
        servings = int(r.get("servings", 1))
        lines.append(
            f"<i>Amounts above are for {size}; amounts in the steps are for the "
            f"recipe as written ({plural(servings, 'portion')}).</i>"
        )
    return "\n".join(lines)


# --- shopping -------------------------------------------------------------------------------


def _item_line(i: Mapping[str, Any]) -> str:
    unit = str(i.get("unit", "g"))
    packs = i.get("packs") or []
    if packs:
        pack = pack_line(packs, unit)
    else:
        pack = amount_text(float(i.get("bought", 0)), unit, str(i.get("ingredient_id", "")))
        piece = i.get("piece_g")
        if piece:
            pieces = round(float(i.get("bought", 0)) / float(piece))
            if pieces:
                pack += f" (≈ {format_amount(pieces, 'pcs')})"
    own = i.get("price_source") == "owner"
    price = money(float(i.get("price_eur", 0))) if own else approx(float(i.get("price_eur", 0)))
    tick = "✓ " if i.get("checked") else ""
    return f"• {tick}{esc(i.get('name_lt'))} · {esc(i.get('name_en'))}: {pack}, {price}"


def shopping(out: Mapping[str, Any]) -> list[str]:
    """The list in shop order (sections as the Hub orders them, items in Lithuanian order),
    Lithuanian name first, packs, and the total as the Hub words it."""
    shop = next(
        (s["name"] for s in out.get("shops", ()) if s.get("shop_id") == out.get("shop_id")),
        str(out.get("shop_id", "")),
    )
    t = out.get("totals") or {}
    head = [
        f"<b>Shopping · week {esc(str(out.get('week', '')).rsplit('W', 1)[-1])}</b>",
        f"At {esc(shop)} (estimate): {approx(float(t.get('to_buy_eur', 0)))}",
        f"{plural(int(t.get('items', 0)), 'item')} to buy"
        + (f" · {int_text(int(t['checked']))} in the basket" if t.get("checked") else ""),
    ]
    blocks = ["\n".join(head)]
    for sec in out.get("sections", ()):
        items = [
            i
            for i in sec.get("items", ())
            if not i.get("no_longer_needed") and not i.get("at_home") and float(i["need"]) > 0
        ]
        if not items:
            continue
        items.sort(key=lambda i: lt_key(str(i.get("name_lt", ""))))
        blocks.append("\n".join([f"<b>{esc(sec['name'])}</b>", *(_item_line(i) for i in items)]))
    home = out.get("at_home") or []
    cupboard = [c for c in out.get("cupboard", ()) if not c.get("buy_staple")]
    tail = []
    if home:
        tail.append(f"At home already: {plural(len(home), 'item')}.")
    if cupboard:
        names = ", ".join(esc(c.get("name_en")) for c in cupboard[:8])
        more = f" and {len(cupboard) - 8} more" if len(cupboard) > 8 else ""
        tail.append(f"From the cupboard: {names}{more}.")
    tail.append("<i>Prices are estimates; shops may differ.</i>")
    blocks.append("\n".join(tail))
    return join_chunks(blocks)


# --- today ----------------------------------------------------------------------------------


def _workout_line(w: Mapping[str, Any]) -> str | None:
    state = w.get("state")
    if state == "planned":
        text = f"Workout: {esc(w.get('name'))} · {plural(int(w.get('exercises', 0)), 'exercise')}"
        if w.get("est_min"):
            text += f" · {about_minutes(float(w['est_min']))}"
        if w.get("is_deload"):
            text += " · lighter week"
        return text
    if state == "in_progress":
        return f"Workout: {esc(w.get('name'))} in progress"
    if state == "done":
        return f"Workout: {esc(w.get('name'))} done ✓"
    if state == "cardio":
        return "Optional cardio today: walk or cycle 30–45 min."
    if state == "rest":
        nxt = w.get("next") or {}
        if nxt.get("date"):
            return f"Rest day. Next: {day_label(_date(nxt['date']))} · {esc(nxt.get('name'))}"
        return "Rest day."
    return None


def today(out: Mapping[str, Any]) -> str:
    """``/today``: eaten against the targets, the day's meals, the workout."""
    day = _date(out["date"])
    lines = [f"<b>Today · {day_label(day)}</b>"]
    t, eaten = out.get("targets"), out.get("eaten") or {}
    if t:
        lines.append(
            f"Eaten {kcal_num(eaten.get('kcal', 0))} of {kcal(t['kcal'])} · "
            f"{int_text(eaten.get('protein_g', 0))} of {grams(t['protein_g'])} protein"
        )
    meals = out.get("meals") or []
    if meals:
        lines.append("")
        for m in meals:
            lines.append(
                f"• {_mark(m)}{esc(m.get('slot_label'))}: {_meal_name(m)} · {kcal(m['kcal'])} · "
                f"{grams(m['protein_g'])} protein"
            )
    elif not out.get("has_plan"):
        lines.append("No meal plan this week: /plan new makes one.")
    extras = out.get("extras") or []
    if extras:
        total = sum(int(x.get("kcal") or 0) for x in extras)
        lines.append(f"Extras: {kcal(total)}")
    workout = _workout_line(out.get("workout") or {})
    if workout:
        lines += ["", workout]
    return "\n".join(lines)


def week_days(week_monday: date) -> list[date]:
    return [week_monday + timedelta(days=i) for i in range(7)]
