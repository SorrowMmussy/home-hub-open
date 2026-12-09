"""Tomorrow's workout as a mail, and the code mail (pure).

:func:`preview_mail` turns a ``services/preview.Preview`` into one ``multipart/alternative``
message: plain text first, then HTML. Both carry the numbers ``bot/render_preview.py`` writes
for Telegram ("3 × 5–8 · 62.5 kg (+2.5) · rest 3 min"), so the mail, the bot and
``GET /workouts/preview`` say the same (a test). Every exercise gets its block (a mail is one
scroll, not eight alerts); the picture and the steps follow the member's ``cards`` choice.

- **Subject and preheader** hold no weight and no body number (a lock screen shows them).
- **Links** open the bot (``https://t.me/<bot>?start=…``): [Swap] is ``sw_<slot id>``, the
  footer's "open the bot" is ``mail``, the credits ``credits``. The bot acts for the Telegram
  account that taps, so a forwarded mail gives nothing. [Watch how] is the plain YouTube link.
  Nothing is rewritten for click counting and there is no tracking pixel. No
  ``List-Unsubscribe`` header: there is no public address.
- **Pictures** (``HUB_FITNESS_MAIL_IMAGES``): ``cid`` attaches them (``multipart/related``),
  ``url`` points at ``HUB_FITNESS_MEDIA_URL``, ``off`` leaves them out. No other host is named.
- **HTML**: one column, at most 600 px, tables and inline styles, system fonts, 16 px text,
  44 px buttons, off-white and dark grey, ``color-scheme: light dark``; under 60 KB (Gmail
  cuts at about 102 KB). Every dynamic piece goes through ``html.escape``; no template engine.

The address is not here: the job adds the ``To`` header, in memory, right before the send.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, make_msgid, parseaddr
from html import escape
from typing import Any

from homehub_fitness.bot import render_media
from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot import render_preview as rpv
from homehub_fitness.bot.texts import start_url
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.services.common import level_word
from homehub_fitness.services.emails import CODE_TTL, show_code
from homehub_fitness.services.preview import Preview, PreviewExercise

HTML_MAX = 60_000  # bytes of the HTML part
PICTURE_W, PICTURE_H = 560, 280
PAGE, CARD, INK, MUTED, LINE, BUTTON = (
    "#f2f2ee", "#fbfbf8", "#222222", "#5a5a55", "#e0e0da", "#2e5a4f",
)  # fmt: skip
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
WATCH = "Watch how"
SWAP = "Swap"
FOOTER = (
    "You get this because you asked the fitness bot for it. General guidance, not medical "
    "advice. Replies are not read."
)
SETTINGS = "Change the time or stop these mails: open the bot"
CREDITS = "Pictures: CC BY-SA 4.0, credits in the bot"
CODE_SUBJECT = "Your code for the fitness bot"


@dataclass(frozen=True)
class Links:
    """Where a mail's links go: the bot (by its @name), never a page of ours."""

    bot: str | None

    def start(self, payload: str) -> str:
        return start_url(self.bot, payload)

    def swap(self, slot_id: int) -> str:
        return self.start(f"sw_{slot_id}")

    @property
    def settings(self) -> str:
        return self.start("mail")

    @property
    def credits(self) -> str:
        return self.start("credits")


@dataclass(frozen=True)
class Images:
    mode: str = "off"  # off | cid | url (HUB_FITNESS_MAIL_IMAGES)
    base_url: str = ""  # HUB_FITNESS_MEDIA_URL, for url


@dataclass(frozen=True)
class Block:
    """One exercise as the mail shows it (both parts read these same strings)."""

    n: int
    e: PreviewExercise
    numbers: str  # "3 × 5–8 · 62.5 kg (+2.5) · rest 3 min"
    note: str | None
    last: str | None  # "Last time: 60 × 8, 8, 8"
    steps: tuple[str, ...]  # empty: no steps for this one (the member's cards choice)
    picture: str | None  # a catalog file name, when pictures are on and it has one
    picture_alt: str
    picture_note: str | None
    video: tuple[str, str] | None  # (label, url)
    swap: str  # the bot link


def h(text: object) -> str:
    return escape(str(text), quote=True)


# --- what is said ---------------------------------------------------------------------------


def _detailed(p: Preview, cards: str) -> set[int]:
    """The slots that get the picture and the steps: new exercises (``new``), all, or none."""
    if cards == "all":
        return {e.slot_id for e in p.exercises}
    if cards == "none":
        return set()
    return {e.slot_id for e in p.exercises if not e.known}


def _numbers(e: PreviewExercise, alone: bool) -> tuple[str, str | None]:
    """The Telegram line's numbers and its note, from ``bot/render_preview`` (same words)."""
    parts = [rp.reps_text(e.sets, e.rep_lo, e.rep_hi, e.measure)]
    weight = rpv.weight_text(e, alone=alone)
    if weight:
        parts.append(weight)
    parts.append(rp.rest_text(e.rest_s))
    suggestion = e.suggestion or {}
    note = rpv.NOTES.get(str(suggestion.get("kind")))
    if note is None and suggestion.get("kind") == "variation":
        note = str(suggestion.get("text") or "") or None
    return " · ".join(parts), note


def _picture_note(image: dict[str, Any]) -> str | None:
    other = image.get("of")
    if isinstance(other, dict) and other.get("name_en"):
        return f"The picture shows the {str(other['name_en']).lower()}: the same movement."
    if image.get("shows"):
        return f"The picture shows it {image['shows']}."
    return None


def blocks(c: Catalog, p: Preview, links: Links, images: Images, cards: str) -> list[Block]:
    detailed = _detailed(p, cards)
    several = sum(rpv.first_time(e) for e in p.exercises) > 1
    out: list[Block] = []
    for n, e in enumerate(p.exercises, 1):
        numbers, note = _numbers(e, alone=not several)
        media = e.media or {}
        steps: tuple[str, ...] = ()
        picture, alt, picture_note = None, "", None
        if e.slot_id in detailed:
            x = c.exercises.get(e.exercise_id)
            steps = tuple(media.get("steps") or (x.cues if x is not None else ()))
            found = c.media.picture(e.exercise_id)
            image = media.get("image")
            if images.mode != "off" and found is not None and isinstance(image, dict):
                picture, alt = found[0].file, found[0].alt
                picture_note = _picture_note(image)
        video = media.get("video")
        watch = None
        if isinstance(video, dict) and video.get("url"):
            label = " · ".join(
                part
                for part in (WATCH, video.get("channel"), render_media.length(video.get("seconds")))
                if part
            )
            watch = (label, str(video["url"]))
        last = e.last.get("sets") if isinstance(e.last, dict) else None
        out.append(
            Block(
                n=n, e=e, numbers=numbers, note=note,
                last=f"Last time: {last}" if last else None,
                steps=steps, picture=picture, picture_alt=alt, picture_note=picture_note,
                video=watch, swap=links.swap(e.slot_id),
            )
        )  # fmt: skip
    return out


def _day(p: Preview, today: date) -> str:
    return "Tomorrow" if p.for_date == today + timedelta(days=1) else rp.day_label(p.for_date)


def subject(p: Preview, today: date) -> str:
    """ "Tomorrow: Upper A · 6 exercises · about 55 min": no weight, no body number."""
    return (
        f"{_day(p, today)}: {p.name} · {rp.plural(len(p.exercises), 'exercise')} · "
        f"{rp.about_minutes(p.est_min)}"
    )


def preheader(p: Preview) -> str:
    """ "Bench press, barbell row, overhead press and 3 more": names only."""
    names = [e.name_en for e in p.exercises]
    shown = [names[0]] + [n.lower() for n in names[1:3]] if names else []
    more = len(names) - len(shown)
    text = ", ".join(shown)
    return f"{text} and {more} more" if more > 0 else text


def _head(p: Preview, today: date) -> tuple[str, str, str | None]:
    line = (
        f"{rp.plural(len(p.exercises), 'exercise')} · {rp.about_minutes(p.est_min)} · "
        f"{level_word(p.experience)}"
    )
    return rpv.when(p.for_date, today), line, rpv.LIGHTER_WEEK if p.is_deload else None


def _first_time_note(p: Preview) -> str | None:
    return rpv.FIRST_TIME_HOW if sum(rpv.first_time(e) for e in p.exercises) > 1 else None


# --- the plain text -------------------------------------------------------------------------


def text_part(p: Preview, today: date, bs: Sequence[Block], links: Links) -> str:
    when, line, lighter = _head(p, today)
    out = [f"{when} · {p.name}", line]
    if lighter:
        out.append(lighter)
    for b in bs:
        out.append("")
        name = b.e.name_en
        if b.e.name_lt and b.e.name_lt != name:
            name += f" ({b.e.name_lt})"
        out += [f"{b.n}. {name}", f"   {b.numbers}"]
        if b.note:
            out.append(f"   {b.note}")
        if b.last:
            out.append(f"   {b.last}")
        out += [f"   {i}) {step}" for i, step in enumerate(b.steps, 1)]
        if b.video:
            out.append(f"   {b.video[0]}: {b.video[1]}")
        out.append(f"   {SWAP}: {b.swap}")
    first = _first_time_note(p)
    if first:
        out += ["", first]
    out += ["", "--", f"{SETTINGS}: {links.settings}"]
    if any(b.picture for b in bs):
        out.append(f"{CREDITS}: {links.credits}")
    out.append(FOOTER)
    return "\n".join(out) + "\n"


# --- the HTML -------------------------------------------------------------------------------


def _button(label: str, url: str, *, quiet: bool = False) -> str:
    bg, fg = (CARD, BUTTON) if quiet else (BUTTON, "#ffffff")
    return (
        f'<a href="{h(url)}" style="display:inline-block;min-height:44px;line-height:44px;'
        f"padding:0 18px;margin:4px 8px 4px 0;border-radius:6px;border:1px solid {BUTTON};"
        f'background:{bg};color:{fg};font-weight:bold;text-decoration:none;">{h(label)}</a>'
    )


def _img(b: Block, src: str) -> str:
    return (
        f'<img src="{h(src)}" width="{PICTURE_W}" height="{PICTURE_H}" alt="{h(b.picture_alt)}" '
        'style="display:block;width:100%;max-width:560px;height:auto;border:0;'
        f'margin:10px 0;background:#ffffff;">'
    )


def _block_html(b: Block, picture_src: str | None) -> str:
    lt = (
        f' <span style="font-weight:normal;color:{MUTED};">({h(b.e.name_lt)})</span>'
        if b.e.name_lt and b.e.name_lt != b.e.name_en
        else ""
    )
    rows = [
        f'<div style="font-size:18px;font-weight:bold;">{b.n}&nbsp; {h(b.e.name_en)}{lt}</div>',
        f"<div>{h(b.numbers)}</div>",
    ]
    if b.note:
        rows.append(f'<div style="color:{MUTED};font-style:italic;">{h(b.note)}</div>')
    if b.last:
        rows.append(f'<div style="color:{MUTED};">{h(b.last)}</div>')
    if picture_src is not None:
        rows.append(_img(b, picture_src))
        if b.picture_note:
            rows.append(
                f'<div style="color:{MUTED};font-size:14px;font-style:italic;">'
                f"{h(b.picture_note)}</div>"
            )
    if b.steps:
        items = "".join(f'<li style="margin:2px 0;">{h(s)}</li>' for s in b.steps)
        rows.append(f'<ol style="margin:8px 0;padding-left:22px;">{items}</ol>')
    buttons = ([_button(*b.video)] if b.video else []) + [_button(SWAP, b.swap, quiet=True)]
    rows.append(f'<div style="padding-top:6px;">{"".join(buttons)}</div>')
    return (
        f'<tr><td style="padding:14px 20px;border-top:1px solid {LINE};">'
        + "".join(rows)
        + "</td></tr>"
    )


def html_part(
    p: Preview,
    today: date,
    bs: Sequence[Block],
    links: Links,
    sources: dict[str, str],
) -> str:
    """The HTML; ``sources``: picture file name → ``src`` (``cid:…`` or the media URL)."""
    when, line, lighter = _head(p, today)
    head = [
        f'<div style="font-size:14px;color:{MUTED};">{h(when)}</div>',
        f'<div style="font-size:22px;font-weight:bold;margin:2px 0;">{h(p.name)}</div>',
        f"<div>{h(line)}</div>",
    ]
    if lighter:
        head.append(f'<div style="color:{MUTED};font-style:italic;">{h(lighter)}</div>')
    body = [f'<tr><td style="padding:20px 20px 12px;">{"".join(head)}</td></tr>']
    body += [_block_html(b, sources.get(b.picture) if b.picture else None) for b in bs]
    first = _first_time_note(p)
    if first:
        body.append(
            f'<tr><td style="padding:10px 20px;color:{MUTED};font-style:italic;">{h(first)}'
            "</td></tr>"
        )
    foot = [f'<a href="{h(links.settings)}" style="color:{BUTTON};">{h(SETTINGS)}</a>']
    if any(b.picture for b in bs):
        foot.append(f'<a href="{h(links.credits)}" style="color:{BUTTON};">{h(CREDITS)}</a>')
    foot.append(h(FOOTER))
    body.append(
        f'<tr><td style="padding:16px 20px 22px;border-top:1px solid {LINE};font-size:14px;'
        f'color:{MUTED};">' + "<br>".join(foot) + "</td></tr>"
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        '<meta name="supported-color-schemes" content="light dark">'
        f"<title>{h(subject(p, today))}</title></head>"
        f'<body style="margin:0;padding:0;background:{PAGE};">'
        '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
        f"{h(preheader(p))}</div>"
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="background:{PAGE};"><tr><td align="center" style="padding:16px 8px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="max-width:600px;background:{CARD};color:{INK};font-family:{FONT};'
        'font-size:16px;line-height:1.5;border-radius:8px;">'
        + "".join(body)
        + "</table></td></tr></table></body></html>"
    )


# --- the messages ---------------------------------------------------------------------------


def _base(subject_line: str, sender: str, now: datetime) -> EmailMessage:
    msg = EmailMessage(policy=SMTP)
    domain = parseaddr(sender)[1].rpartition("@")[2] or "localhost"
    msg["Subject"] = subject_line
    msg["From"] = sender
    msg["Date"] = format_datetime(now.replace(tzinfo=UTC))
    msg["Message-ID"] = make_msgid(idstring="fitness", domain=domain)
    msg["Auto-Submitted"] = "auto-generated"
    msg["X-Auto-Response-Suppress"] = "All"
    return msg


def preview_mail(
    c: Catalog,
    p: Preview,
    today: date,
    links: Links,
    images: Images,
    *,
    sender: str,
    now: datetime,
    cards: str = "new",
) -> EmailMessage:
    """Tomorrow's session as a mail (no ``To`` yet). ``today``: the member's local date."""
    bs = blocks(c, p, links, images, cards)
    names = sorted({b.picture for b in bs if b.picture})
    if images.mode == "url":
        sources = {name: f"{images.base_url}/{name}" for name in names}
    elif images.mode == "cid":
        sources = {name: f"cid:p{n}.{name.split('.')[0]}@pictures" for n, name in enumerate(names)}
    else:
        sources = {}
    attached = {name: src for name, src in sources.items() if src.startswith("cid:")}
    pngs: dict[str, bytes] = {}
    for name in attached:
        path = c.media.paths.get(name)
        if path is not None and path.is_file():
            pngs[name] = path.read_bytes()
    sources = {n: s for n, s in sources.items() if not s.startswith("cid:") or n in pngs}
    msg = _base(subject(p, today), sender, now)
    msg.set_content(text_part(p, today, bs, links))
    msg.add_alternative(html_part(p, today, bs, links, sources), subtype="html")
    if pngs:
        html_payload = list(msg.iter_parts())[1]  # text/plain, then text/html
        for name, png in pngs.items():
            cid = sources[name].removeprefix("cid:")
            html_payload.add_related(png, "image", "png", cid=f"<{cid}>", filename=name)
    return msg


def code_mail(code: str, links: Links, *, sender: str, now: datetime) -> EmailMessage:
    """The one-time code (6 digits, 30 minutes). The code is not in the subject."""
    minutes = int(CODE_TTL.total_seconds() // 60)
    shown = show_code(code)
    text = (
        f"Your code: {shown}\n\n"
        f"Type it to the fitness bot in Telegram within {minutes} minutes: {links.settings}\n\n"
        "If you did not ask for this, ignore this mail: nothing happens without the code.\n"
        "Replies are not read.\n"
    )
    html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="color-scheme" content="light dark"></head>'
        f'<body style="margin:0;padding:20px;background:{PAGE};color:{INK};font-family:{FONT};'
        'font-size:16px;line-height:1.5;">'
        f'<div style="max-width:600px;">Your code:<div style="font-size:28px;font-weight:bold;'
        f'letter-spacing:2px;margin:6px 0 12px;">{h(shown)}</div>'
        f"<div>Type it to the fitness bot in Telegram within {minutes} minutes.</div>"
        f'<div style="padding:10px 0;">{_button("Open the bot", links.settings)}</div>'
        f'<div style="color:{MUTED};font-size:14px;">If you did not ask for this, ignore this '
        "mail: nothing happens without the code. Replies are not read.</div></div>"
        "</body></html>"
    )
    msg = _base(CODE_SUBJECT, sender, now)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg
