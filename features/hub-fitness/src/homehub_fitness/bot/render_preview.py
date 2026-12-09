"""Tomorrow's workout as the bot shows it (pure).

:func:`summary` is one message: the day, how long, the level, then one line per exercise with
the numbers ``services/preview.build`` took from the Hub's plan, written as
``bot/render_plans.py`` writes them ("3 × 5–8 · 62.5 kg (+2.5) · rest 3 min"). Under it one
button per exercise, numbered as the lines (its card), then four
buttons. :func:`card` is the exercise card (``render_media``) with [Swap] next to the video link.
The settings views of ``/tomorrow`` are here too. Every dynamic piece is escaped; a summary
holds target weights, so it only ever goes to the member's private chat.
"""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from homehub_fitness.bot import render_howto, render_media
from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot.texts import Button, esc, keyboard, lower
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.services.common import level_word
from homehub_fitness.services.preview import Preview, PreviewExercise

VERB = "pv"
MAX_NEW_CARDS = 4  # cards sent by themselves for new exercises; the rest behind the button
HOW, SWAP, TIME, STOP = "How to do them", "Swap an exercise", "Change the time", "Stop these"
BACK = "← Back"
LIGHTER_WEEK = "Lighter week: fewer sets, about 10 % lighter."
FIRST_TIME = "first time"
FIRST_TIME_HOW = (
    "First time: pick a weight you can lift for the top of the range with 2 reps to spare."
)
# A second line under an exercise whose target changed for a reason worth knowing the evening
# before. The engine's own texts say "today"; these do not.
NOTES = {
    "reset": "Reset: two hard sessions in a row, so lighter, then build back up.",
    "break": "Back after a break: lighter, then build back up.",
}
ZONES: tuple[tuple[str, str], ...] = (
    ("Vilnius", "Europe/Vilnius"),
    ("Helsinki", "Europe/Helsinki"),
    ("Berlin", "Europe/Berlin"),
    ("Oslo", "Europe/Oslo"),
    ("London", "Europe/London"),
    ("Dublin", "Europe/Dublin"),
)
TIMES = ("07:00", "12:00", "16:00", "17:00", "18:00", "19:00", "20:00", "21:00", "22:00")
CARD_WORDS = {
    "new": "for exercises that are new to you",
    "all": "for every exercise",
    "none": "none",
}
CARD_LABELS = {"new": "New exercises only", "all": "Every exercise", "none": "No cards"}
LOCK_SCREEN = "What your lock screen shows of it is your phone's setting."

Keyboard = dict[str, Any]


# --- the summary ----------------------------------------------------------------------------


def when(for_date: date, today: date) -> str:
    """ "Tomorrow · Tue 1 Dec"; "Today · …" once the day has come."""
    label = rp.day_label(for_date)
    if for_date == today + timedelta(days=1):
        return f"Tomorrow · {label}"
    return f"Today · {label}" if for_date == today else label


def first_time(e: PreviewExercise) -> bool:
    """A loaded lift the member has no weight for yet."""
    kg = e.target_weight_kg
    return (
        (kg is None or kg <= 0)
        and e.last is None
        and e.load == "external"
        and (e.measure == "reps")
    )


def weight_text(e: PreviewExercise, *, alone: bool = True) -> str | None:
    """ "62.5 kg (+2.5)": the target, and the step when the weight went up. A first time says
    how to pick a weight on its own line when it is the only one (``alone``); several say
    "first time" and the summary explains it once underneath."""
    kg = e.target_weight_kg
    if kg is not None and kg > 0:
        text = f"{rp.num(kg, 2)} kg"
        kind = (e.suggestion or {}).get("kind")
        if kind == "increase" and e.delta_kg:
            sign = "+" if e.delta_kg > 0 else rp.MINUS
            text += f" ({sign}{rp.num(abs(e.delta_kg), 2)})"
        return text
    if first_time(e):
        how = f": a weight you can lift {e.rep_hi} times with 2 to spare"
        return FIRST_TIME + (how if alone else "")
    return None


def line(n: int, e: PreviewExercise, *, alone: bool = True) -> str:
    parts = [rp.reps_text(e.sets, e.rep_lo, e.rep_hi, e.measure)]
    weight = weight_text(e, alone=alone)
    if weight:
        parts.append(weight)
    parts.append(rp.rest_text(e.rest_s))
    text = f"{n}. {esc(e.name_en)}: {' · '.join(parts)}"
    suggestion = e.suggestion or {}
    note = NOTES.get(str(suggestion.get("kind")))
    if note is None and suggestion.get("kind") == "variation":
        note = str(suggestion.get("text") or "")
    return f"{text}\n    <i>{esc(note)}</i>" if note else text


def summary(p: Preview, today: date) -> str:
    """The whole session in one message."""
    head = [
        f"<b>{when(p.for_date, today)} · {esc(p.name)}</b>",
        f"{rp.plural(len(p.exercises), 'exercise')} · {rp.about_minutes(p.est_min)} · "
        f"{esc(level_word(p.experience))}",
    ]
    if p.is_deload:
        head.append(LIGHTER_WEEK)
    if p.recovery:  # the owner's own nights; general guidance, no target changes
        head.append(f"<i>{esc(p.recovery)}</i>")
    several = sum(first_time(e) for e in p.exercises) > 1
    lines = [line(n, e, alone=not several) for n, e in enumerate(p.exercises, 1)]
    if several:
        lines += ["", f"<i>{FIRST_TIME_HOW}</i>"]
    return "\n".join(head) + "\n\n" + "\n".join(lines)


def swapped(p: Preview, today: date, note: str) -> str:
    """The summary after a swap (or its Undo) made from it: the session as it is now, and one
    line that says what changed (``note`` is escaped HTML already)."""
    return f"{summary(p, today)}\n\n<i>{note}</i>"


def summary_buttons(
    preview_id: int, c: Catalog | None = None, slots: Sequence[tuple[int, str]] = ()
) -> Keyboard:
    """Under a summary: the session's exercises (``slots``: slot id, exercise id; each button
    opens that card), then the four of 3.5."""
    rows = render_howto.plan_rows(c, slots) if c is not None else []
    return keyboard(
        *rows,
        [(HOW, f"{VERB}:how:{preview_id}"), (SWAP, f"{VERB}:swap:{preview_id}")],
        [(TIME, f"{VERB}:time"), (STOP, f"{VERB}:off")],
    )


def slots_of(p: Preview) -> list[tuple[int, str]]:
    return [(e.slot_id, e.exercise_id) for e in p.exercises]


def swap_menu(preview_id: int, slots: Sequence[tuple[int, str]]) -> Keyboard:
    """[Swap an exercise]: the session's exercises as buttons (``sw:<slot id>``,
    which shows the options), and the way back."""
    rows: list[list[Button]] = [[(name[:60], f"sw:{slot_id}")] for slot_id, name in slots]
    return keyboard(*rows, [(BACK, f"{VERB}:back:{preview_id}")])


def nothing(reason: str, for_date: date, today: date, nxt: tuple[date, str] | None) -> str:
    """ "Show it now" with no session that day."""
    day = when(for_date, today)
    if reason == "started":
        return f"{day}: that session is already started or done."
    more = f" Next session: {rp.day_label(nxt[0])} · {esc(nxt[1])}." if nxt else ""
    return f"{day} is a rest day.{more}"


# --- cards ----------------------------------------------------------------------------------


def card(c: Catalog, e: PreviewExercise) -> render_media.Card:
    """The exercise's card with [Swap] (``sw:<slot id>``) next to the video link. The link
    check's verdict rides in ``media``: no video there means none on the card."""
    hidden = e.media is None or e.media.get("video") is None
    return slot_card(c, e.slot_id, e.exercise_id, video_dead=hidden)


def slot_card(
    c: Catalog, slot_id: int, exercise_id: str, *, video_dead: bool = False
) -> render_media.Card:
    return render_media.card(
        c, exercise_id, video_dead=video_dead, extra=[("Swap", f"sw:{slot_id}")]
    )


def cards_for(p: Preview, mode: str) -> list[PreviewExercise]:
    """Which exercises get a card with the preview: the new ones (at most 4), all, or none."""
    if mode == "all":
        return list(p.exercises)
    if mode == "none":
        return []
    return [e for e in p.exercises if not e.known][:MAX_NEW_CARDS]


# --- /tomorrow: the settings ----------------------------------------------------------------


def zone_label(n: dict[str, Any]) -> str:
    return str(n.get("tz") or n.get("tz_default") or "")


def settings(n: dict[str, Any], *, paused: bool = False) -> tuple[str, Keyboard]:
    """``/tomorrow``: what is set (``services/notify.get``) and the buttons to change it.
    ``paused``: the owner's switch is off for the whole bot."""
    on = n.get("preview") in ("telegram", "both")
    lines = ["<b>Tomorrow's workout</b>"]
    if on:
        lines += [
            f"On: at {esc(n['preview_time'])} ({esc(zone_label(n))} time), the evening before "
            "a training day. Nothing on rest days.",
            f"Picture cards: {CARD_WORDS.get(str(n.get('cards')), '')}.",
        ]
    else:
        lines.append(
            "Off. Switched on, I send you the next day's session the evening before a training "
            "day: every exercise with sets, reps, target weight and rest, and a picture card "
            "for exercises that are new to you. Nothing on rest days, nothing after 23:30."
        )
    if n.get("preview") == "both":
        lines.append("By email too (/email).")
    elif n.get("preview") == "email":
        lines.append("By email only (/email); in Telegram it is off.")
    if paused:
        lines.append("<i>Paused for everyone on this bot right now; your choice is kept.</i>")
    lines.append(f"<i>{LOCK_SCREEN}</i>")
    if on:
        rows: list[list[Button]] = [
            [(TIME, f"{VERB}:s:time"), ("Time zone", f"{VERB}:s:tz")],
            [("Picture cards", f"{VERB}:s:cards")],
            [("Show it now", f"{VERB}:s:now"), (STOP, f"{VERB}:s:off")],
        ]
    else:
        rows = [
            [(f"Turn on at {n['preview_time']}", f"{VERB}:s:on")],
            [("Show it now", f"{VERB}:s:now")],
        ]
    return "\n".join(lines), keyboard(*rows)


def _grid(buttons: Sequence[Button], per_row: int) -> list[list[Button]]:
    return [list(buttons[i : i + per_row]) for i in range(0, len(buttons), per_row)]


def time_picker(n: dict[str, Any]) -> tuple[str, Keyboard]:
    text = (
        f"<b>When?</b> Your time ({esc(zone_label(n))}), the evening before a training day.\n"
        "Another time: <code>/tomorrow 19:30</code> (06:00 to 22:00, 15-minute steps)."
    )
    current = n.get("preview_time")
    buttons = [
        (("✓ " if t == current else "") + t, f"{VERB}:t:{t.replace(':', '')}") for t in TIMES
    ]
    return text, keyboard(*_grid(buttons, 3), [(BACK, f"{VERB}:s:back")])


def zone_picker(n: dict[str, Any]) -> tuple[str, Keyboard]:
    text = (
        f"<b>Your time zone?</b> Now: {esc(zone_label(n))}.\n"
        "Another one near it: <code>/tomorrow Europe/Riga</code>."
    )
    current = zone_label(n)
    buttons = [
        (("✓ " if name == current else "") + label, f"{VERB}:z:{i}")
        for i, (label, name) in enumerate(ZONES)
    ]
    return text, keyboard(*_grid(buttons, 3), [(BACK, f"{VERB}:s:back")])


def cards_picker(n: dict[str, Any]) -> tuple[str, Keyboard]:
    text = (
        "<b>Picture cards</b> with the preview: the picture, the steps and a video link.\n"
        "[How to do them] under a preview always shows all of them."
    )
    current = n.get("cards")
    rows = [
        [(("✓ " if mode == current else "") + label, f"{VERB}:c:{mode}")]
        for mode, label in CARD_LABELS.items()
    ]
    return text, keyboard(*rows, [(BACK, f"{VERB}:s:back")])


def swap_note(old: str, new: str) -> str:
    return f"Swapped {lower(old)} → {lower(new)}, from now on."


def undo_note(old: str) -> str:
    return f"Undone: {lower(old)} is back."
