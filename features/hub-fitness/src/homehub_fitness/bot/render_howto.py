"""The way to an exercise card without typing its name (pure).

Three places lead to a card:

- **Under a plan** (``/program``, ``/today``, tomorrow's preview): one button per exercise,
  numbered as the lines above it ("1 · Barbell bench press", ``hw:x:<slot id>``). A tap sends
  the card as a new message; the plan stays.
- **The picker** (``/how``, the How-to key): one message that is edited in place. For a member
  with a program it opens on the day view: the row [Today] [This week], under it the exercises
  of that day as buttons (``hw:o:<slot id>``); [This week] adds a row of the program's days
  (``hw:d:<day id>``). [By muscle] (``hw:m``) lists the muscles, each (``hw:m:<muscle>:<page>``)
  its exercises, 8 a page (``hw:c:<muscle>:<exercise id>``). [Search] (``hw:s``) says what to
  type. A member without a program starts at the muscles.
- **Typed words** (``bot/search.py``): one exercise is its card; several are buttons
  (``how:<exercise id>``).

A card opened from a list says where it stands ("Upper A · 2 of 6") and has [◀ Prev] [Next ▶]
within that list and [← Back] to it. Every button names its target itself (a slot id, an
exercise id, a page): nothing is kept in memory, so a button works after a restart, and a
catalog that grew never makes one open another exercise. Button data is at most 64 bytes
(``texts.keyboard`` refuses more; the longest here is 48).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from homehub_fitness.bot import render_media, texts
from homehub_fitness.bot.search import clean
from homehub_fitness.bot.texts import Button, esc, keyboard
from homehub_fitness.catalog.model import Catalog, Exercise

VERB = "hw"
PAGE = 8  # exercises on a page of a muscle's list
DAYS_A_ROW = 4
MUSCLES_A_ROW = 3
MAX_ROWS = 40  # exercise buttons under one message (Telegram takes 100 buttons)
LABEL_MAX = 60
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MARK = "• "  # the open tab, the open day

# The lists of [By muscle], in the order they are shown. The first ten are the catalog's
# tracked muscle groups; an exercise that trains none of them is cardio, mobility, or grip.
GROUPS: tuple[tuple[str, str], ...] = (
    ("chest", "Chest"),
    ("back", "Back"),
    ("shoulders", "Shoulders"),
    ("biceps", "Biceps"),
    ("triceps", "Triceps"),
    ("core", "Abs & core"),
    ("quads", "Quads"),
    ("hamstrings", "Hamstrings"),
    ("glutes", "Glutes"),
    ("calves", "Calves"),
    ("grip", "Grip & traps"),
    ("cardio", "Cardio"),
    ("mobility", "Mobility"),
)
GROUP_LABELS = dict(GROUPS)
# Button data is at most 64 bytes, and a list's button names its list and the exercise
# (``hw:c:<list>:<exercise id>``): an id longer than this is left out of the lists (the
# packaged catalog's longest is 32; ``tests/bot/test_howto.py`` fails before one is lost).
MAX_ID = 64 - len(f"{VERB}:c::") - max(len(key) for key, _ in GROUPS)
_OWN = ("cardio", "mobility")  # patterns that are their own list
# Typed words that mean a muscle's list ("how chest"), in the search's clean form.
_GROUP_WORDS = {
    "chest": "chest pecs pec krūtinė krūtinės",
    "back": "back lats lat nugara nugaros",
    "shoulders": "shoulders shoulder delts delt pečiai pečių",
    "biceps": "bicepsai",
    "triceps": "tricepsai",
    "core": "abs ab core pilvas pilvo",
    "quads": "quads quad quadriceps šlaunys",
    "hamstrings": "hamstrings hamstring hams",
    "glutes": "glutes glute butt sėdmenys sėdmenų",
    "calves": "blauzda",
    "grip": "grip forearms forearm traps trap dilbiai",
    "cardio": "cardio kardio",
    "mobility": "mobility stretch stretching stretches tempimas",
}
GROUP_WORDS = {clean(w): key for key, words in _GROUP_WORDS.items() for w in words.split()}


@dataclass(frozen=True)
class View:
    """What the how-to message shows: a text with buttons, or a picture with a caption."""

    text: str
    buttons: dict[str, Any] | None
    picture: str | None = None  # a catalog picture's file name


@dataclass(frozen=True)
class Day:
    """A day of the member's program as the picker needs it."""

    id: int
    name: str
    weekday: int  # 1 Monday to 7 Sunday
    slots: tuple[tuple[int, str], ...]  # (slot id, exercise id), in order


def label(text: str) -> str:
    return text if len(text) <= LABEL_MAX else text[: LABEL_MAX - 1] + "…"


def weekday(n: int) -> str:
    return WEEKDAYS[n - 1] if 1 <= n <= 7 else "?"


# --- muscles ----------------------------------------------------------------------------------


def groups_of(x: Exercise) -> tuple[str, ...]:
    """The lists an exercise is in: every tracked group of its primary muscles; else cardio
    or mobility by its pattern; else grip."""
    found = tuple(key for key, _ in GROUPS if key in x.primary_groups)
    if found:
        return found
    return (x.pattern,) if x.pattern in _OWN else ("grip",)


_LISTS: dict[int, dict[str, tuple[str, ...]]] = {}


def group_lists(c: Catalog) -> dict[str, tuple[str, ...]]:
    """Each list's exercises (not retired), the most common first (catalog rank, then the
    catalog's own order). Built once per catalog."""
    if id(c) not in _LISTS:
        lists: dict[str, list[str]] = {key: [] for key, _ in GROUPS}
        live = [x for x in c.exercises.values() if not x.retired and len(x.id.encode()) <= MAX_ID]
        for _, x in sorted(enumerate(live), key=lambda nx: (nx[1].rank, nx[0])):
            for key in groups_of(x):
                lists[key].append(x.id)
        _LISTS[id(c)] = {key: tuple(ids) for key, ids in lists.items()}
    return _LISTS[id(c)]


def pages(n: int) -> int:
    return max(1, -(-n // PAGE))


def page_of(position: int) -> int:
    return position // PAGE


def group_word(text: str) -> str | None:
    """The muscle list a typed text means ("how chest"), or None."""
    return GROUP_WORDS.get(clean(text))


# --- buttons under a plan -------------------------------------------------------------------


def numbered(c: Catalog, slots: Sequence[tuple[int, str]], verb: str) -> list[list[Button]]:
    """One row per exercise, numbered as the plan's lines: ``<verb>:<slot id>``. A slot whose
    exercise the catalog no longer knows has no card and no button; the others keep their
    line's number."""
    rows: list[list[Button]] = []
    for n, (slot_id, exercise_id) in enumerate(slots[:MAX_ROWS], 1):
        x = c.exercises.get(exercise_id)
        if x is not None:
            rows.append([(label(f"{n} · {x.name_en}"), f"{VERB}:{verb}:{slot_id}")])
    return rows


def plan_rows(c: Catalog, slots: Sequence[tuple[int, str]]) -> list[list[Button]]:
    """The exercise buttons under ``/program``, ``/today`` and a preview: a tap sends the card
    as a new message (``hw:x:<slot id>``)."""
    return numbered(c, slots, "x")


# --- the picker -----------------------------------------------------------------------------


def _foot(back: Button | None = None) -> list[Button]:
    row: list[Button] = [back] if back is not None else []
    return [*row, (texts.HOW_SEARCH, f"{VERB}:s")]


def day_view(
    c: Catalog, days: Sequence[Day], shown: Day, *, tab: str, heading: str, note: str | None = None
) -> View:
    """The member's own exercises: ``tab`` ``t`` (today's session, or the next) or ``w`` (the
    week: a row of days, ``shown`` marked). ``heading``: escaped HTML that says which day it
    is; ``note``: a line above it (what was not found)."""
    tabs: list[Button] = [
        ((MARK if tab == "t" else "") + texts.HOW_TODAY, f"{VERB}:t"),
        ((MARK if tab == "w" else "") + texts.HOW_WEEK, f"{VERB}:w"),
    ]
    rows: list[list[Button]] = [tabs]
    if tab == "w":
        picks: list[Button] = [
            ((MARK if d.id == shown.id else "") + weekday(d.weekday), f"{VERB}:d:{d.id}")
            for d in days
        ]
        rows += [picks[n : n + DAYS_A_ROW] for n in range(0, len(picks), DAYS_A_ROW)]
    rows += numbered(c, shown.slots, "o")
    rows.append([(texts.HOW_BY_MUSCLE, f"{VERB}:m"), (texts.HOW_SEARCH, f"{VERB}:s")])
    lines = [texts.HOW_TITLE]
    if note:
        lines.append(note)
    lines += [heading, texts.HOW_TAP, f"<i>{texts.HOW_TYPE}</i>"]
    return View("\n".join(lines), keyboard(*rows))


def muscles_view(*, has_program: bool, note: str | None = None) -> View:
    """[By muscle]: the lists. A member with no program starts here (no way back to a day)."""
    picks: list[Button] = [(name, f"{VERB}:m:{key}:0") for key, name in GROUPS]
    rows = [picks[n : n + MUSCLES_A_ROW] for n in range(0, len(picks), MUSCLES_A_ROW)]
    rows.append(_foot((texts.HOW_BACK, f"{VERB}:r") if has_program else None))
    lines = [texts.HOW_TITLE if note or not has_program else texts.HOW_MUSCLES_TITLE]
    if note:
        lines.append(note)
    if not has_program:
        lines.append(texts.HOW_NO_PROGRAM)
    lines.append(f"<i>{texts.HOW_TYPE}</i>")
    return View("\n".join(lines), keyboard(*rows))


def group_view(c: Catalog, group: str, page: int) -> View:
    """One muscle's exercises, :data:`PAGE` a page, ◀ ▶ between the pages."""
    ids = group_lists(c)[group]
    last = pages(len(ids)) - 1
    page = min(max(page, 0), last)
    rows: list[list[Button]] = [
        [(label(c.exercises[i].name_en), f"{VERB}:c:{group}:{i}")]
        for i in ids[page * PAGE : (page + 1) * PAGE]
    ]
    if last > 0:
        turn: list[Button] = []
        if page > 0:
            turn.append(("◀", f"{VERB}:m:{group}:{page - 1}"))
        turn.append((f"{page + 1}/{last + 1}", f"{VERB}:n"))
        if page < last:
            turn.append(("▶", f"{VERB}:m:{group}:{page + 1}"))
        rows.append(turn)
    rows.append(_foot((texts.HOW_MUSCLES_BACK, f"{VERB}:m")))
    count = f"{len(ids)} exercise" + ("" if len(ids) == 1 else "s")
    head = f"<b>{esc(GROUP_LABELS[group])}</b> · {count}"
    if last > 0:
        head += f" · page {page + 1} of {last + 1}"
    return View(f"{head}\n{texts.HOW_TAP}", keyboard(*rows))


def search_view() -> View:
    return View(texts.HOW_SEARCH_TEXT, keyboard([(texts.HOW_BACK, f"{VERB}:r")]))


def options_view(c: Catalog, ids: Sequence[str], *, exact: bool) -> View:
    """Several exercises a typed text may mean: "Which one?" when the word names them all,
    "Did you mean…" for near misses; and the way to the picker."""
    rows: list[list[Button]] = [[(label(c.exercises[i].name_en), f"how:{i}")] for i in ids]
    rows.append([(texts.HOW_ALL, f"{VERB}:r")])
    return View(texts.HOW_WHICH if exact else texts.HOW_DID_YOU_MEAN, keyboard(*rows))


# --- the card -------------------------------------------------------------------------------


def card_view(
    c: Catalog,
    exercise_id: str,
    *,
    video_dead: bool = False,
    swap_slot: int | None = None,
    where: str | None = None,
    prev: str | None = None,
    nxt: str | None = None,
    back: Button | None = None,
) -> View:
    """An exercise card with its way on: [▶ Video] [Swap] / [◀ Prev] [Next ▶] / [← Back].
    ``swap_slot``: the member's own slot of this exercise ([Swap] only then). ``prev``,
    ``nxt``: the button data of the neighbours in the list it came from. ``where``: escaped."""
    extra: list[Button] = [("Swap", f"sw:{swap_slot}")] if swap_slot is not None else []
    turn: list[Button] = []
    if prev is not None:
        turn.append((texts.HOW_PREV, prev))
    if nxt is not None:
        turn.append((texts.HOW_NEXT, nxt))
    rows: list[list[Button]] = [turn] if turn else []
    if back is not None:
        rows.append([back])
    card = render_media.card(
        c, exercise_id, video_dead=video_dead, extra=extra, where=where, rows=rows
    )
    return View(card.caption, card.buttons, card.picture)
