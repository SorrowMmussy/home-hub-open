"""An exercise card and the picture credits as the bot shows them (pure).

A card is the picture (by name) with a caption: the English and Lithuanian names, 3 to 6 steps,
a line when the picture shows a neighbour movement or other equipment, and the licence line.
Under it: [▶ Video · channel · length] (a plain YouTube link) and [Swap]. With no
picture the same words go as a message. A caption is at most 1,024 characters after escaping:
whole steps are dropped from the end, never a sentence cut in half.
A card opened from a list also says where it stands in it ("Upper A · 2
of 6") and has more rows of buttons: Prev, Next, Back.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from homehub_fitness.bot.texts import Button, esc, keyboard
from homehub_fitness.catalog.model import Catalog, Credit, Exercise, Video

CAPTION_MAX = 1024
LICENCE_NAMES = {
    "CC-BY-SA-4.0": "CC BY-SA 4.0",
    "CC-BY-SA-3.0": "CC BY-SA 3.0",
    "CC0-1.0": "CC0 1.0",
    "own": "our own",
}
LICENCE_LINE = "Picture: CC BY-SA 4.0 · /credits"
MORE_STEPS = "More steps in the Hub."


@dataclass(frozen=True)
class Card:
    caption: str
    picture: str | None  # a catalog picture file name, or None: send the caption as text
    buttons: dict[str, Any] | None


def length(seconds: int | None) -> str | None:
    """``40 s``, ``2:30``; None when unknown."""
    if seconds is None or seconds <= 0:
        return None
    if seconds < 60:
        return f"{seconds} s"
    return f"{seconds // 60}:{seconds % 60:02d}"


def video_button(video: Video, channel_name: str) -> Button:
    parts = ["▶ Video", channel_name, length(video.seconds)]
    return " · ".join(p for p in parts if p)[:60], "url:" + video.url


def _picture_note(c: Catalog, x: Exercise, of: str | None, shows: str | None) -> str | None:
    if of is not None:
        other = c.exercises.get(of)
        if other is not None:
            return f"The picture shows the {other.name_en.lower()}: the same movement."
    if shows:
        return f"The picture shows it {shows}."
    return None


def card(
    c: Catalog,
    exercise_id: str,
    *,
    video_dead: bool = False,
    extra: Sequence[Button] = (),
    where: str | None = None,
    rows: Sequence[Sequence[Button]] = (),
) -> Card:
    """The card of one exercise. ``video_dead``: the link check hid its video. ``extra``:
    more buttons on the video's row ([Swap]). ``where``: a line under the names that
    says where the card stands in its list (escaped HTML). ``rows``: more rows of buttons."""
    x = c.exercises[exercise_id]
    item = c.media.items.get(exercise_id)
    found = c.media.picture(exercise_id)
    picture, of = (found[0].file, found[1]) if found is not None else (None, None)
    shows = found[0].shows if found is not None else None
    head = [f"<b>{esc(x.name_en)}</b>"]
    if x.name_lt and x.name_lt != x.name_en:
        head.append(f"<i>{esc(x.name_lt)}</i>")
    if where:
        head.append(where)
    tail: list[str] = []
    note = _picture_note(c, x, of, shows)
    if note:
        tail.append(f"<i>{esc(note)}</i>")
    if picture is not None:
        tail.append(esc(LICENCE_LINE))
    steps = list(item.steps if item is not None and item.steps else x.cues)
    caption = _fit(head, steps, tail)
    row: list[Button] = []
    if item is not None and item.video is not None and not video_dead:
        channel = c.media.channels.get(item.video.channel)
        if channel is not None:
            row.append(video_button(item.video, channel.name))
    row.extend(extra)
    lines: list[Sequence[Button]] = [r for r in (row, *rows) if r]
    return Card(caption, picture, keyboard(*lines) if lines else None)


def _compose(head: list[str], steps: list[str], tail: list[str], cut: bool) -> str:
    lines = [f"{n}. {esc(s)}" for n, s in enumerate(steps, 1)]
    if cut:
        lines.append(f"<i>{esc(MORE_STEPS)}</i>")
    blocks = ["\n".join(head), "\n".join(lines)] + (["\n".join(tail)] if tail else [])
    return "\n\n".join(b for b in blocks if b)


def _fit(head: list[str], steps: list[str], tail: list[str]) -> str:
    for keep in range(len(steps), 0, -1):
        text = _compose(head, steps[:keep], tail, keep < len(steps))
        if len(text) <= CAPTION_MAX:
            return text
    return _compose(head, [], tail, bool(steps))[:CAPTION_MAX]  # pragma: no cover - names fit


# --- credits ---------------------------------------------------------------------------------


def _home(url: str) -> str:
    """``github.com/owner/repo`` of a source link (the project, not one file)."""
    u = urlparse(url)
    parts = [p for p in u.path.split("/") if p][:2]
    return "/".join([u.hostname or "", *parts])


def credits_summary(c: Catalog) -> str:
    """Who drew the pictures, under which licence, what we changed; one line per author."""
    m = c.media
    by: Counter[tuple[str, str]] = Counter((r.author, _home(r.source_url)) for r in m.credits)
    lines = ["<b>Exercise pictures</b>"]
    for (author, home), n in sorted(by.items(), key=lambda kv: (-kv[1], kv[0])):
        word = "picture" if n == 1 else "pictures"
        lines.append(f"• {esc(author)}, {esc(home)}: {n} {word}")
    lines += [
        "",
        f"Licence: CC BY-SA 4.0, {esc(m.licence_url)}",
        "Changed by us: two frames drawn dark on white, cropped and set side by side. "
        "The changed pictures stay under the same licence.",
        "Steps and names are our own words. Video links open YouTube; nothing is sent to "
        "YouTube unless you tap one.",
        "",
        "/credits squat: where one picture comes from.",
    ]
    return "\n".join(lines)


def credit_line(c: Catalog, x: Exercise, row: Credit | None, of: str | None) -> str:
    """Where the picture of one exercise comes from."""
    if row is None:
        return f"{esc(x.name_en)} has no picture."
    lines = [f"<b>{esc(x.name_en)}</b>"]
    if of is not None and of in c.exercises:
        lines.append(f"The picture of the {esc(c.exercises[of].name_en.lower())}.")
    lines += [
        f"“{esc(row.title)}” by {esc(row.author)}",
        f"Source: {esc(row.source_url)}",
    ]
    if row.after_url:
        lines.append(f"Traced from: {esc(row.after_url)}")
    lines += [
        f"Licence: {esc(LICENCE_NAMES.get(row.licence, row.licence))}, {esc(row.licence_url)}",
        f"Changes: {esc(row.changes)}",
    ]
    return "\n".join(lines)
