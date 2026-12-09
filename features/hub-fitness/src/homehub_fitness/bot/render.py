"""Reply text for log items. Pure and HTML-escaped.

Every dynamic piece goes through :func:`html.escape`, so the result is safe to send with
``parse_mode=HTML``. Numbers follow the Hub (``ui/units.ts``): loads as ``fmt_kg`` writes them,
body weight with one decimal, the real signs × and −. Body weight and journal text are never
part of a group reply: :func:`logged` renders lifts only, :func:`weight_private` is for the
member's private chat. No Telegram types here.
"""

from collections.abc import Collection, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from types import MappingProxyType

from homehub_fitness.bot.grammar import Item, Lift, Option, SetSpec
from homehub_fitness.engine.progression import e1rm, fmt_kg

MINUS = "−"
NO_PRS: Mapping[str, Collection[str]] = MappingProxyType({})
PR_WORDS = {"weight": "heaviest yet", "reps": "most reps yet"}


def _esc(text: str) -> str:
    return escape(text, quote=False)


def _kg(x: Decimal | float) -> str:
    return fmt_kg(float(x))


def _one_decimal(x: Decimal | float) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.1"), ROUND_HALF_UP)


def body_kg(x: Decimal | float) -> str:
    """Body weight, one decimal, as the Hub shows it: "82.4", "82.0", "−0.4"."""
    d = _one_decimal(x)
    return f"{MINUS}{-d}" if d < 0 else str(abs(d))  # abs: no "-0.0"


def seconds_text(s: int) -> str:
    """ "45 s" under a minute, else a clock: "1:30", "30:00"."""
    return f"{s} s" if s < 60 else f"{s // 60}:{s % 60:02d}"


def _value(s: SetSpec) -> str:
    return seconds_text(s.seconds) if s.seconds is not None else str(s.reps or 0)


def _single(s: SetSpec) -> str:
    if s.seconds is not None:
        return seconds_text(s.seconds)
    if s.weight_kg is None:
        return f"{s.reps or 0} reps"
    return f"{_kg(s.weight_kg)} kg × {s.reps or 0}"


def _run(s: SetSpec, n: int) -> str:
    if n == 1:
        return _single(s)
    if s.weight_kg is None or s.seconds is not None:
        return f"{n} × {_value(s)}"
    return f"{n} × {s.reps or 0} at {_kg(s.weight_kg)} kg"


def sets_text(sets: Sequence[SetSpec]) -> str:
    """ "100 kg × 5", "3 × 5 at 140 kg", "2 × 5 at 100 kg, 95 kg × 6", "8, 8, 6 reps", "3 × 45 s".

    Plain text (escape it before sending; :func:`logged` and :func:`ask` do)."""
    runs: list[tuple[SetSpec, int]] = []
    for s in sets:
        if runs and runs[-1][0] == s:
            runs[-1] = (s, runs[-1][1] + 1)
        else:
            runs.append((s, 1))
    if len(runs) > 1 and all(s.weight_kg is None for s, _ in runs):
        if all(s.seconds is not None for s, _ in runs):
            return ", ".join(_value(s) for s in sets)
        if all(s.seconds is None for s, _ in runs):
            return ", ".join(_value(s) for s in sets) + " reps"
    return ", ".join(_run(s, n) for s, n in runs)


def best_e1rm(lift: Lift) -> float | None:
    """The best Epley estimate of the lift's sets (reps 12 or fewer), as the engine counts it."""
    vals = [
        v
        for s in lift.sets
        if (v := e1rm(None if s.weight_kg is None else float(s.weight_kg), s.reps)) is not None
    ]
    return max(vals, default=None)


def lift_line(lift: Lift, name: str, kinds: Collection[str] = ()) -> str:
    """ "Bench press 100 kg × 5 · est. 1RM 116.7 kg (PR!)", escaped.

    ``kinds`` are the PR kinds to announce (``e1rm``, ``weight``, ``reps``), already filtered by
    the caller (consent, once per day)."""
    text = f"{_esc(name)} {_esc(sets_text(lift.sets))}"
    best = best_e1rm(lift)
    if best is not None:
        text += f" · est. 1RM {_kg(_one_decimal(best))} kg"
        if "e1rm" in kinds:
            text += " (PR!)"
    others = [PR_WORDS[k] for k in ("weight", "reps") if k in kinds]
    if others:
        text += " · " + " and ".join(others)
        if best is None or "e1rm" not in kinds:
            text += " (PR!)"
    return text


def logged(
    items: Sequence[Item], names: Mapping[str, str], prs: Mapping[str, Collection[str]] = NO_PRS
) -> str:
    """The reply to a log: its lifts only (weight and journal are never echoed).

    ``names`` maps exercise ids to display names (the id is the fallback); ``prs`` maps exercise
    ids to the PR kinds to announce."""
    lines = [
        lift_line(
            item, names.get(item.exercise_id, item.exercise_id), prs.get(item.exercise_id, ())
        )
        for item in items
        if isinstance(item, Lift)
    ]
    if not lines:
        return "Logged."
    if len(lines) == 1:
        return f"Logged: {lines[0]}"
    return "Logged:\n" + "\n".join(f"• {line}" for line in lines)


def weight_private(kg: Decimal | float, trend: Decimal | float | None = None) -> str:
    """ "Logged 82.4 kg · trend 82.9": for the member's private chat only."""
    text = f"Logged {body_kg(kg)} kg"
    return text if trend is None else f"{text} · trend {body_kg(trend)}"


def ask(question: str, options: Sequence[Option]) -> str:
    """The question and its numbered options (the caller adds one button per option)."""
    lines = [_esc(question)]
    lines.extend(f"{n}. {_esc(option.label)}" for n, option in enumerate(options, 1))
    return "\n".join(lines)
