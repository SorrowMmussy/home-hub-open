"""Insights as the bot shows them (pure).

:func:`progress` is ``/progress``: the numbers of ``GET /progress/insights`` (the same dict,
from ``services/insights.insights``), written with the helpers below so a test can read them
back. :func:`recap` is the Monday recap, at most 12 lines, plain words; :func:`effort_question`
the one tap after a session. Every dynamic piece is escaped. All of it goes to the member's
own private chat only: none of it names anyone else, and nothing here compares members.

Never written: a score, a streak, "missed", a red number.
"""

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot.texts import Button, esc, keyboard, lower
from homehub_fitness.services.insights import Recap

INS, EFF = "ins", "eff"  # button verbs: the settings of /recap; the effort answer
MAX_LINES = 12  # the recap never has more (a test holds it to that)
TREND = {"up": "up", "steady": "steady", "stalled": "stalled", "new": "new"}
UNITS = {"kg": "kg est. 1RM", "reps": "reps", "s": "s"}
SCALE = "1 = very easy · 5 = hard · 10 = all-out"


# --- numbers -----------------------------------------------------------------------------------


def whole(x: float) -> int:
    """Half up to a whole number, as the e1RM is shown everywhere (82.5 × 7 → 102)."""
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


def signed(x: float) -> str:
    n = whole(x)
    return f"+{n}" if n > 0 else f"−{-n}" if n < 0 else "±0"


def pct(x: float) -> str:
    text = f"{abs(x):.1f}".rstrip("0").rstrip(".")
    return f"+{text} %" if x > 0 else f"−{text} %" if x < 0 else "±0 %"


def value(row: Mapping[str, Any], key: str = "now") -> str:
    """ "96 kg est. 1RM", "12 reps", "45 s"."""
    return f"{whole(float(row[key]))} {UNITS[str(row['unit'])]}"


def short_unit(unit: str) -> str:
    return "kg" if unit == "kg" else UNITS[unit]


def strength_line(row: Mapping[str, Any]) -> str:
    """ "Bench press: 85 kg est. 1RM · +3 kg (+3.6 %) in 4 weeks · +8 kg in 12 weeks · up"."""
    name = esc(str(row["name_en"]))
    if row["now"] is None:
        return f"{name}: no session yet"
    parts = [f"{name}: {value(row)}"]
    unit = short_unit(str(row["unit"]))
    if row["change_4w"] is not None:
        parts.append(f"{signed(row['change_4w'])} {unit} ({pct(row['change_4w_pct'])}) in 4 weeks")
    if row["change_12w"] is not None:
        parts.append(f"{signed(row['change_12w'])} {unit} in 12 weeks")
    parts.append(TREND.get(str(row["trend"]), str(row["trend"])))
    return " · ".join(parts)


def band_text(band: Sequence[int]) -> str:
    return f"{band[0]}–{band[1]}"


def sets_text(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def below(groups: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The groups of ``insights()['volume']`` whose 4-week average is under the band."""
    return [{"id": g["id"], "avg": g["avg_4w"]} for g in groups if g["word"] == "below"]


def below_text(rows: Sequence[Mapping[str, Any]], band: Sequence[int]) -> str | None:
    """ "hamstrings 6 · calves 4 (your range 10–20)"; None when no group is below.
    ``rows``: ``{id, avg}`` (:func:`below`)."""
    if not rows:
        return None
    named = " · ".join(f"{esc(str(g['id']))} {sets_text(float(g['avg']))}" for g in rows)
    return f"{named} (your range {band_text(band)})"


def mmss(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


# --- /progress ---------------------------------------------------------------------------------


def progress(out: Mapping[str, Any]) -> str:
    """``/progress``: the insights in a few lines (the Hub draws the same as tables)."""
    lines = [f"<b>Your progress</b> · last {out['weeks']} weeks", ""]
    strength = list(out["strength"])
    lines.append("<b>Strength</b> (best of your last 3 sessions)")
    if strength:
        lines += [strength_line(r) for r in strength]
    else:
        lines.append("No program yet: /setup makes one.")
    lines.append("")
    vol = out["volume"]
    groups = vol["groups"]
    low = below_text(below(groups), vol["band"])
    lines.append("<b>Sets per muscle</b> (a week, average of the last 4 weeks)")
    if all(g["avg_4w"] is None for g in groups):
        lines.append("After your first full week.")
    elif low is None:
        lines.append(f"Every muscle in your range ({band_text(vol['band'])}) or above.")
    else:
        lines.append(f"Below your range: {low}")
    planned = out["as_planned"]
    if planned["weeks"]:
        lines.append(
            f"<b>Weeks as planned</b>: {planned['as_planned']} of the last {planned['weeks']}"
        )
    last = out["effort"]["last_week"]
    if last is not None:
        lines.append(f"<b>Effort last week</b>: {esc(last['text'])}")
    lines += ["", "/records: your best lifts · /recap: the Monday recap · /progress 12: 12 weeks"]
    return "\n".join(lines)


# --- the Monday recap --------------------------------------------------------------------------


def _week_span(monday: date) -> str:
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        return f"{monday.day}–{rp.day_month(sunday)}"
    return f"{rp.day_month(monday)} – {rp.day_month(sunday)}"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _strength_bit(row: Mapping[str, Any]) -> str | None:
    if row["now"] is None:
        return None
    name = lower(str(row["name_en"]))
    then, now = row["then_4w"], row["now"]
    if then is not None and whole(then) != whole(now):
        unit = short_unit(str(row["unit"]))
        return f"{name} {whole(then)} → {whole(now)} {unit} in 4 weeks"
    return f"{name} {TREND.get(str(row['trend']), str(row['trend']))}"


def _next(found: tuple[date, str] | None, today: date) -> str | None:
    if found is None:
        return None
    d, name = found
    day = "today" if d == today else rp.WEEKDAYS[d.weekday()]
    return f"Next: {day} · {esc(name)}"


def recap(r: Recap, today: date) -> str:
    """The recap of ``r.monday``'s week, at most 12 lines; ``today``: the member's own."""
    head = f"<b>Last week</b> ({_week_span(r.monday)}): "
    if r.sessions:
        done = (
            f"{r.sessions} of {r.planned} sessions"
            if r.planned
            else _plural(r.sessions, "session", "sessions")
        )
    else:
        done = "no session logged"
    bits = [done]
    if r.records:
        bits.append(_plural(r.records, "record", "records"))
    if not r.sessions and r.weighins:
        bits.append(f"weighed in {_plural(r.weighins, 'time', 'times')}")
    lines = [head + " · ".join(bits)]
    strength = [b for b in map(_strength_bit, r.strength) if b]
    if strength:
        lines.append("Strength: " + " · ".join(strength))
    low = below_text(r.below, r.band)
    if low:
        lines.append(f"Below your range (sets a week): {low}")
    if r.as_planned is not None:
        lines.append(f"Weeks as planned: {r.as_planned[0]} of the last {r.as_planned[1]}")
    if r.effort is not None:
        lines.append(f"Effort: {esc(r.effort['text'])}")
    if r.weight is not None:
        lines.append(f"Weight: {r.weight['trend_kg']:.1f} kg trend, {esc(r.weight['text'])}")
    if r.rest is not None:
        lines.append(f"Rest on the watch: {mmss(r.rest[0])} on average, planned {mmss(r.rest[1])}")
    nxt = _next(r.next, today)
    if nxt:
        lines.append(nxt)
    if r.level is not None:
        label = esc(str(r.level["label"]))
        lines += [
            "",
            f"{r.level['weeks']} weeks of training behind you. Move to {label}? More sets a "
            "muscle; your program stays until you ask for a new one.",
        ]
    return "\n".join(lines)


def recap_buttons(r: Recap) -> dict[str, Any] | None:
    if r.level is None:
        return None
    return keyboard([(f"Yes, {r.level['label']}", "lvl:yes"), ("Not now", "lvl:later")])


NOTHING = "Nothing to recap: last week had no session and no weigh-in."


# --- the effort question -----------------------------------------------------------------------


def effort_question(workout_id: int, name: str) -> tuple[str, dict[str, Any]]:
    text = (
        f"How hard was your session ({esc(name)})?\n{SCALE}\n"
        "One tap. It only goes into your effort per week (/progress)."
    )
    rows: list[list[Button]] = [
        [(str(n), f"{EFF}:{workout_id}:{n}") for n in range(1, 6)],
        [(str(n), f"{EFF}:{workout_id}:{n}") for n in range(6, 11)],
    ]
    return text, keyboard(*rows)


def effort_saved(rpe: int, name: str) -> str:
    return f"Saved: {rpe} of 10 for {esc(name)}. /progress shows your effort per week."


# --- /recap: the settings ----------------------------------------------------------------------


def settings(values: Mapping[str, Any], paused: bool = False) -> tuple[str, dict[str, Any]]:
    recap_on, effort_on = bool(values["recap"]), bool(values["ask_effort"])
    lines = [
        f"<b>Weekly recap</b>: {'on' if recap_on else 'off'}",
        "Monday 08:00 your time, here only: last week's sessions, strength, sets per muscle, "
        "effort and weight. Silent after a week with nothing logged.",
        "",
        f"<b>How hard was it?</b>: {'on' if effort_on else 'off'}",
        "45 minutes after your last log of a training day, one tap from 1 to 10.",
    ]
    if paused:
        lines += ["", "The owner has paused what the bot sends by itself for now."]
    buttons = keyboard(
        [("Recap: switch off", f"{INS}:recap:off") if recap_on else
         ("Recap: switch on", f"{INS}:recap:on")],
        [("Effort question: switch off", f"{INS}:effort:off") if effort_on else
         ("Effort question: switch on", f"{INS}:effort:on")],
        [("Last week's recap now", f"{INS}:now")],
    )  # fmt: skip
    return "\n".join(lines), buttons
