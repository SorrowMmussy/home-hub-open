"""Exercise cards and credits in the bot.

Telegram is the fake one (a photo sent comes back with a file id); the socket guard stays on.
"""

import json
from typing import Any

from sqlalchemy import select

from homehub_fitness.bot import render_media, texts
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import MEDIA_DIR
from homehub_fitness.models import BotFile, BotOutbox
from homehub_fitness.services import media_status
from homehub_fitness.services.media_status import Verdict
from tests.bot.fake import ANN_TG, GROUP, Harness, add_member, user

ANN = user(ANN_TG, "Ann")


def _ann(h: Harness) -> None:
    add_member(h, ANN_TG, "Ann", "active")


def _photos(h: Harness) -> list[Any]:
    return [c for c in h.tg.calls if c.method == "sendPhoto"]


def _markup(body: dict[str, Any]) -> dict[str, Any]:
    raw = body.get("reply_markup") or {}
    return json.loads(raw) if isinstance(raw, str) else raw


def _picture(exercise_id: str) -> bytes:
    pic = default_catalog().media.items[exercise_id].image
    assert pic is not None
    return (MEDIA_DIR / "exercises" / pic.file).read_bytes()


def test_how_sends_the_picture_once_then_reuses_the_file_id(h: Harness) -> None:
    _ann(h)
    h.tg.text(ANN, "/how squat")
    h.step()
    first = _photos(h)
    assert len(first) == 1
    assert first[0].files["photo"] == _picture("back-squat")  # uploaded as the catalog's PNG
    assert first[0].filenames["photo"] == "card.png"
    body = first[0].body
    assert "<b>Barbell back squat</b>" in body["caption"]
    assert "CC BY-SA 4.0 · /credits" in body["caption"]
    assert body["parse_mode"] == "HTML" and "protect_content" not in body
    item = default_catalog().media.items["back-squat"]
    urls = [b.get("url") for row in _markup(body).get("inline_keyboard", []) for b in row]
    if item.video is not None:
        assert [u for u in urls if u] == [item.video.url]
    with h.factory() as db:
        rows = db.scalars(select(BotFile)).all()
        assert [(r.name, r.file_id) for r in rows] == [(item.image.file, "pic-1")]  # type: ignore[union-attr]
    h.tg.clear()
    h.tg.text(ANN, "/how back squat")
    h.step()
    again = _photos(h)
    assert len(again) == 1 and again[0].files == {}  # no upload: Telegram's file id
    assert again[0].body["photo"] == "pic-1"
    assert h.tg.uploads == 1


def test_a_file_id_telegram_forgot_is_uploaded_again(h: Harness) -> None:
    _ann(h)
    pic = default_catalog().media.items["plank"].image
    assert pic is not None
    with h.factory() as db:
        db.add(BotFile(name=pic.file, file_id="stale-id", at=h.clock.now()))
        db.commit()
    h.tg.fail("sendPhoto", 400, description="Bad Request: wrong file identifier")
    h.tg.text(ANN, "/how plank")
    h.step()
    calls = _photos(h)
    assert [c.body.get("photo") for c in calls] == ["stale-id", None]
    assert calls[1].files["photo"] == _picture("plank")
    with h.factory() as db:
        row = db.get(BotFile, pic.file)
        assert row is not None and row.file_id == "pic-1"


def test_another_400_keeps_the_file_id(h: Harness) -> None:
    _ann(h)
    pic = default_catalog().media.items["plank"].image
    assert pic is not None
    with h.factory() as db:
        db.add(BotFile(name=pic.file, file_id="good-id", at=h.clock.now()))
        db.commit()
    h.tg.fail("sendPhoto", 400, description="Bad Request: can't parse entities")
    h.tg.text(ANN, "/how plank")
    h.step()
    assert [c.body.get("photo") for c in _photos(h)] == ["good-id"]  # no upload
    with h.factory() as db:
        row = db.get(BotFile, pic.file)
        assert row is not None and row.file_id == "good-id"


def test_how_with_no_picture_is_text(h: Harness) -> None:
    _ann(h)
    h.tg.text(ANN, "/how reverse nordic")
    h.step()
    assert _photos(h) == []
    text = h.tg.texts(ANN_TG)[-1]
    assert "<b>Reverse Nordic</b>" in text or "Reverse Nordic" in text
    steps = default_catalog().media.items["reverse-nordic"].steps
    assert f"1. {texts.esc(steps[0])}" in text
    assert "/credits" not in text  # no picture, no picture licence


def test_a_borrowed_picture_says_whose_it_is(h: Harness) -> None:
    _ann(h)
    h.tg.text(ANN, "/how bodyweight reverse lunge")
    h.step()
    (call,) = _photos(h)
    assert call.files["photo"] == _picture("reverse-lunge")
    assert "The picture shows the dumbbell reverse lunge" in call.body["caption"]


def test_how_asks_when_a_word_names_several(h: Harness) -> None:
    _ann(h)
    h.tg.text(ANN, "/how curl")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.HOW_WHICH
    options = h.tg.buttons(ANN_TG)
    assert options[:2] == ["how:barbell-curl", "how:dumbbell-curl"]
    h.tg.clear()
    h.tg.press(ANN, "how:dumbbell-curl")
    h.step()
    (call,) = [c for c in h.tg.calls if c.method == "editMessageMedia"]  # in the question's place
    assert "Dumbbell" in json.loads(call.body["media"])["caption"] and _photos(h) == []
    h.tg.clear()
    h.tg.press(ANN, "how:no-such-move")
    h.step()
    assert _photos(h) == [] and h.tg.answers() == [texts.EXPIRED_BUTTON]


def test_how_unknown_word_and_no_word(h: Harness) -> None:
    """Both open the picker (``tests/bot/test_howto.py``); an unknown
    word says so first. Never a card."""
    _ann(h)
    h.tg.text(ANN, "/how zumba")
    h.tg.text(ANN, "/how")
    h.step()
    unknown, picker = h.tg.texts(ANN_TG)[-2:]
    assert unknown.startswith(texts.HOW_TITLE) and texts.HOW_UNKNOWN in unknown
    assert picker.startswith(texts.HOW_TITLE) and texts.HOW_UNKNOWN not in picker
    assert _photos(h) == []


def test_how_is_private(h: Harness) -> None:
    _ann(h)
    h.tg.text(ANN, "/how squat", GROUP)
    h.step()
    assert _photos(h) == []


def test_a_dead_video_has_no_button(h: Harness) -> None:
    _ann(h)
    c = default_catalog()
    ex_id, vid = next((e, v) for e, v in media_status.videos(c) if c.media.picture(e) is not None)
    with h.factory() as db:
        media_status.apply(db, [Verdict(ex_id, vid, 404)] * 2, h.clock.now())
        db.commit()
    card = render_media.card(c, ex_id, video_dead=True)
    assert card.buttons is None
    h.tg.text(ANN, f"/how {c.exercises[ex_id].name_en}")
    h.step()
    (call,) = _photos(h)
    buttons = [b for row in _markup(call.body)["inline_keyboard"] for b in row]
    assert buttons and all("url" not in b for b in buttons)  # the way on, but no video


def test_credits(h: Harness) -> None:
    _ann(h)
    h.tg.text(ANN, "/credits")
    h.step()
    summary = h.tg.texts(ANN_TG)[-1]
    assert "Bryl Lim" in summary and "Everkinetic" in summary
    assert "CC BY-SA 4.0" in summary and "creativecommons.org/licenses/by-sa/4.0" in summary
    h.tg.text(ANN, "/credits squat")
    h.step()
    one = h.tg.texts(ANN_TG)[-1]
    row = default_catalog().media.credits
    squat = next(r for r in row if r.exercise_id == "back-squat")
    assert texts.esc(squat.source_url) in one and texts.esc(squat.author) in one
    h.tg.text(ANN, "/credits reverse nordic")
    h.step()
    assert "has no picture" in h.tg.texts(ANN_TG)[-1]


def test_a_picture_waits_in_the_outbox_as_its_name(h: Harness) -> None:
    _ann(h)
    h.tg.fail("sendPhoto", 0)  # the connection drops, and stays down for the cycle's drain
    h.tg.fail("sendPhoto", 0)
    h.tg.text(ANN, "/how plank")
    h.step()
    with h.factory() as db:
        (row,) = db.scalars(select(BotOutbox)).all()
        assert row.sent_at is None
        pic = default_catalog().media.items["plank"].image
        assert pic is not None
        assert row.method == "sendPicture" and row.payload["picture"] == pic.file
        assert all(not isinstance(v, bytes) for v in row.payload.values())
    h.tg.clear()
    assert h.runner.drain_outbox() == 1
    (call,) = _photos(h)
    assert call.files["photo"] == _picture("plank")


def test_runner_send_card_is_the_job_path(h: Harness) -> None:
    _ann(h)
    c = default_catalog()
    card = render_media.card(c, "plank")
    assert card.picture is not None
    h.runner.send_card(ANN_TG, card.picture, card.caption, card.buttons)
    (call,) = _photos(h)
    assert call.body["caption"] == card.caption


def test_every_card_fits_a_caption() -> None:
    c = default_catalog()
    for x in c.exercises.values():
        card = render_media.card(c, x.id)
        assert len(card.caption) <= render_media.CAPTION_MAX, x.id
        assert texts.esc(x.name_en) in card.caption
        assert (card.picture is None) == (c.media.picture(x.id) is None)


def test_a_long_caption_drops_whole_steps() -> None:
    long_steps = [f"Step number {n} says something long. " * 6 for n in range(6)]
    text = render_media._fit(["<b>Name</b>"], [s.strip() for s in long_steps], ["tail"])
    assert len(text) <= render_media.CAPTION_MAX
    assert render_media.MORE_STEPS in text
    kept = [line for line in text.split("\n") if line[:2].rstrip(".").isdigit()]
    assert kept and all(line.endswith("long.") for line in kept)  # never half a step
