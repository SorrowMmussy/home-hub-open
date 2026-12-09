"""Tomorrow's workout as a mail: pure, no network.

The preview is made by hand from the real catalog (its media through ``media_of``). Every
message is parsed back with the standard library's parser.
"""

import email
import re
from dataclasses import replace
from datetime import date, datetime
from email.message import EmailMessage
from email.policy import default
from html.parser import HTMLParser
from urllib.parse import urlparse

import pytest

from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot import render_preview as rpv
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.outbound import mail_render as mr
from homehub_fitness.services import catalog as catalog_svc
from homehub_fitness.services.preview import Preview, PreviewExercise

TODAY = date(2026, 11, 30)
TOMORROW = date(2026, 12, 1)
NOW = datetime(2026, 11, 30, 16, 0)
SENDER = "Fitness bot <fitbot@example.org>"
LINKS = mr.Links("example_fit_bot")
ALLOWED_HOSTS = {"t.me", "www.youtube.com"}


@pytest.fixture(scope="module")
def c() -> Catalog:
    return default_catalog()


def ex(
    c: Catalog,
    slot_id: int,
    exercise_id: str,
    *,
    kg: float | None = 60.0,
    known: bool = False,
    delta: float | None = None,
    kind: str | None = None,
    last: str | None = "57.5 × 8, 8, 7",
) -> PreviewExercise:
    x = c.exercises[exercise_id]
    return PreviewExercise(
        slot_id=slot_id, exercise_id=x.id, name_en=x.name_en, name_lt=x.name_lt, sets=3,
        rep_lo=5, rep_hi=8, rest_s=180, measure=x.measure, load=x.load, target_weight_kg=kg,
        target_reps=(8, 8, 8), delta_kg=delta,
        suggestion={"kind": kind, "text": "x"} if kind else None,
        last={"date": "2026-11-23", "sets": last} if last else None, known=known,
        media=catalog_svc.media_of(c, x.id),
    )  # fmt: skip


def session(c: Catalog, **kw: object) -> Preview:
    exercises = (
        ex(c, 11, "bench-press", kg=62.5, delta=2.5, kind="increase"),
        ex(c, 12, "back-squat", known=True),
        ex(c, 13, "goblet-squat", kg=None, last=None),
        ex(c, 14, "dumbbell-squat", known=True),  # no picture in the catalog
    )
    p = Preview(
        for_date=TOMORROW, name="Upper A", est_min=55, experience="some", is_deload=False,
        exercises=exercises,
    )  # fmt: skip
    return replace(p, **kw)  # type: ignore[arg-type]


def build(c: Catalog, p: Preview, images: str = "off", cards: str = "new") -> EmailMessage:
    base = "https://pictures.example.org/m" if images == "url" else ""
    return mr.preview_mail(
        c, p, TODAY, LINKS, mr.Images(images, base), sender=SENDER, now=NOW, cards=cards
    )


def parsed(msg: EmailMessage) -> EmailMessage:
    out = email.message_from_bytes(msg.as_bytes(), policy=default)
    assert isinstance(out, EmailMessage)
    return out


def parts(msg: EmailMessage) -> tuple[str, str]:
    m = parsed(msg)
    plain = m.get_body(("plain",))
    html = m.get_body(("html",))
    assert plain is not None and html is not None
    return str(plain.get_content()), str(html.get_content())


class Refs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[tuple[str, str, str]] = []  # (tag, attribute, value)
        self.tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        for name, value in attrs:
            if name in ("src", "href", "background", "action") and value:
                self.refs.append((tag, name, value))


def refs(html: str) -> Refs:
    r = Refs()
    r.feed(html)
    return r


# --- the numbers ----------------------------------------------------------------------------


def test_mail_has_text_and_html_with_the_same_numbers(c: Catalog) -> None:
    p = session(c)
    text, html = parts(build(c, p))
    for e in p.exercises:
        numbers = mr.blocks(c, p, LINKS, mr.Images(), "new")[p.exercises.index(e)].numbers
        assert rp.reps_text(e.sets, e.rep_lo, e.rep_hi, e.measure) in numbers
        assert rp.rest_text(e.rest_s) in numbers
        # the Telegram summary line carries the very same numbers
        assert numbers in rpv.line(1, e, alone=True).replace("&amp;", "&")
        assert numbers in text and mr.h(numbers) in html
    assert "62.5 kg (+2.5)" in text and "62.5 kg (+2.5)" in html
    assert "Last time: 57.5 × 8, 8, 7" in text and "Last time: 57.5 × 8, 8, 7" in html
    assert "first time: a weight you can lift 8 times with 2 to spare" in text
    assert "Tomorrow · Tue 1 Dec · Upper A" in text
    assert "4 exercises · about 55 min · Intermediate" in text
    assert "4 exercises · about 55 min · Intermediate" in html


def test_lighter_week_and_notes_are_said(c: Catalog) -> None:
    p = session(c, is_deload=True)
    reset = replace(p.exercises[1], suggestion={"kind": "reset", "text": "x"})
    p = replace(p, exercises=(p.exercises[0], reset, *p.exercises[2:]))
    text, html = parts(build(c, p))
    assert rpv.LIGHTER_WEEK in text and mr.h(rpv.LIGHTER_WEEK) in html
    assert rpv.NOTES["reset"] in text


def test_cards_choose_the_steps_and_pictures(c: Catalog) -> None:
    p = session(c)
    new = mr.blocks(c, p, LINKS, mr.Images("cid"), "new")
    assert [bool(b.steps) for b in new] == [True, False, True, False]  # the new ones only
    assert [b.picture is not None for b in new] == [True, False, True, False]
    every = mr.blocks(c, p, LINKS, mr.Images("cid"), "all")
    assert [bool(b.steps) for b in every] == [True, True, True, True]
    assert [b.picture is not None for b in every] == [True, True, True, False]  # none drawn
    assert all(not b.steps for b in mr.blocks(c, p, LINKS, mr.Images("cid"), "none"))
    assert all(b.picture is None for b in mr.blocks(c, p, LINKS, mr.Images("off"), "all"))
    # every exercise has its block and both links, whatever the choice
    for b in mr.blocks(c, p, LINKS, mr.Images(), "none"):
        assert b.swap == f"https://t.me/example_fit_bot?start=sw_{b.e.slot_id}"


# --- privacy and safety ---------------------------------------------------------------------


def test_html_has_no_tracker_and_no_foreign_host(c: Catalog) -> None:
    for mode in ("off", "cid", "url"):
        _, html = parts(build(c, session(c), mode, "all"))
        r = refs(html)
        for tag, _attr, value in r.refs:
            if value.startswith("cid:"):
                assert tag == "img" and mode == "cid"
                continue
            host = urlparse(value).hostname
            assert urlparse(value).scheme == "https"
            if tag == "img":
                assert mode == "url" and host == "pictures.example.org"
            else:
                assert host in ALLOWED_HOSTS, value
        assert not {"script", "link", "iframe", "form", "object", "embed"} & set(r.tags)
        assert "url(" not in html and "@import" not in html
        imgs = re.findall(r"<img [^>]*>", html)
        assert all('width="560"' in i and 'height="280"' in i for i in imgs)  # no 1x1 pixel
        if mode == "off":
            assert imgs == []


def test_html_is_under_60_kb(c: Catalog) -> None:
    many = tuple(
        ex(c, 100 + n, x)
        for n, x in enumerate(sorted(i for i in c.exercises if c.media.picture(i))[:12])
    )
    p = session(c, exercises=many)
    for mode in ("off", "cid", "url"):
        _, html = parts(build(c, p, mode, "all"))
        assert len(html.encode()) < mr.HTML_MAX


def test_every_dynamic_piece_is_escaped(c: Catalog) -> None:
    hostile = '<script>alert(1)</script> & "quoted" <b>'
    first = replace(session(c).exercises[0], name_en=hostile, name_lt="<i>lt</i>")
    p = session(c, name='<img src="https://evil.example/x">Day', exercises=(first,))
    msg = build(c, p, "cid", "all")
    text, html = parts(msg)
    assert "<script>" not in html and '<img src="https://evil' not in html and "<i>lt" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;quoted&quot; &lt;b&gt;" in html
    assert hostile in text  # plain text is plain
    assert {urlparse(v).hostname for _t, _a, v in refs(html).refs} <= ALLOWED_HOSTS | {None}


def test_subject_and_preheader_hold_no_weight(c: Catalog) -> None:
    p = session(c)
    msg = parsed(build(c, p))
    subject = str(msg["Subject"])
    assert subject == "Tomorrow: Upper A · 4 exercises · about 55 min"
    head = mr.preheader(p)
    assert head == "Barbell bench press, barbell back squat, goblet squat and 1 more"
    for line in (subject, head):
        assert "kg" not in line and "62.5" not in line and "60" not in line
    _, html = parts(build(c, p))
    assert html.index(mr.h(head)) < html.index("1&nbsp; Barbell bench press")  # first in the body


def test_swap_link_is_a_telegram_link_and_nothing_is_rewritten(c: Catalog) -> None:
    p = session(c)
    text, html = parts(build(c, p, "off", "all"))
    for e in p.exercises:
        link = f"https://t.me/example_fit_bot?start=sw_{e.slot_id}"
        assert link in text and mr.h(link) in html
    assert "https://t.me/example_fit_bot?start=mail" in text
    videos = [v for _t, _a, v in refs(html).refs if "youtube" in v]
    assert videos and all(v.startswith("https://www.youtube.com/watch?v=") for v in videos)


def test_no_unsubscribe_header_without_a_public_url(c: Catalog) -> None:
    msg = parsed(build(c, session(c)))
    assert msg["List-Unsubscribe"] is None and msg["List-Unsubscribe-Post"] is None
    assert msg["Auto-Submitted"] == "auto-generated"
    assert msg["From"] == SENDER and msg["To"] is None  # the job adds To, in memory
    assert str(msg["Message-ID"]).endswith("@example.org>")
    assert msg["Date"] is not None


def test_images_url_cid_and_off(c: Catalog) -> None:
    p = session(c, name="Viršutinė A")  # a non-ASCII subject: encoded by the library
    off = build(c, p, "off")
    raw = off.as_bytes()
    assert b"Vir\xc5\xa1utin\xc4\x97" not in raw.split(b"\r\n\r\n", 1)[0]  # header encoded
    assert parsed(off)["Subject"].startswith("Tomorrow: Viršutinė A")
    assert parsed(off).get_content_type() == "multipart/alternative"
    assert [x.get_content_type() for x in parsed(off).iter_parts()] == ["text/plain", "text/html"]

    cid = parsed(build(c, p, "cid"))
    plain, related = list(cid.iter_parts())
    assert related.get_content_type() == "multipart/related"
    html_part, *pictures = list(related.iter_parts())
    html = str(html_part.get_content())
    assert len(pictures) == 2 and all(x.get_content_type() == "image/png" for x in pictures)
    for picture in pictures:
        content_id = str(picture["Content-ID"]).strip("<>")
        assert f'src="cid:{content_id}"' in html
        assert picture.get_content()[:8] == b"\x89PNG\r\n\x1a\n"
    assert "credits" in str(plain.get_content())

    url = parsed(build(c, p, "url"))
    _, html = parts(url)
    srcs = [v for t, _a, v in refs(html).refs if t == "img"]
    assert srcs and all(s.startswith("https://pictures.example.org/m/") for s in srcs)
    assert all(not x.get_content_type().startswith("image/") for x in url.walk())


def test_code_mail(c: Catalog) -> None:
    msg = parsed(mr.code_mail("482913", LINKS, sender=SENDER, now=NOW))
    assert msg["Subject"] == mr.CODE_SUBJECT and "482" not in str(msg["Subject"])
    text, html = (str(msg.get_body((k,)).get_content()) for k in ("plain", "html"))  # type: ignore[union-attr]
    assert "Your code: 482 913" in text and "482 913" in html
    assert "https://t.me/example_fit_bot?start=mail" in text
    assert {urlparse(v).hostname for _t, _a, v in refs(html).refs} == {"t.me"}
