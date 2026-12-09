"""Progress photos: sealed files, shown back only to their owner.

The "photo" is a few synthetic bytes; the server never decodes an image, so any bytes do.
"""

import os
import stat
from pathlib import Path

import pytest
from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.models import BotAction, Photo
from homehub_fitness.services import photos
from tests.bot.fake import ANN_TG, BEN_TG, GROUP, GROUP_ID, Harness, add_member, setup_owner, user

ANN = user(ANN_TG, "Ann")
BEN = user(BEN_TG, "Ben")
JPEG = b"\xff\xd8\xff\xe0 synthetic progress photo bytes \xff\xd9"


def _photos(h: Harness, member_id: int) -> list[Photo]:
    with h.factory() as db:
        return list(db.scalars(select(Photo).where(Photo.user_id == member_id)))


def _file(h: Harness, row: Photo) -> Path:
    return photos.folder(h.runner.runtime.config.data_dir, row.user_id) / row.file


def _downloads(h: Harness) -> list[str]:
    return [c.body["file_path"] for c in h.tg.calls if c.method == "download"]


def test_progress_photo_roundtrip(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, JPEG, caption="progress: week 1")
    h.step()
    assert _downloads(h) == ["photos/file_0_1280.jpg"]  # the largest size at most 1280 px
    (row,) = _photos(h, ann)
    path = _file(h, row)
    sealed = path.read_bytes()
    assert sealed != JPEG and JPEG not in sealed and sealed.startswith(b"HFB\x01")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert not [p for p in path.parent.iterdir() if p.name.endswith(".part")]
    assert row.caption is not None and b"week 1" not in row.caption
    assert h.tg.texts(ANN_TG) == [texts.PHOTO_SAVED]
    h.tg.clear()
    h.tg.text(ANN, "/photos")
    h.step()
    (sent,) = [c for c in h.tg.calls if c.method == "sendPhoto"]
    assert sent.files["photo"] == JPEG
    assert sent.body["protect_content"] == "true" and sent.body["chat_id"] == str(ANN_TG)
    assert sent.body["caption"] == "30 Nov: week 1"
    h.tg.photo(ANN, JPEG + b"2", GROUP, caption="Progress", unique="uniq-2")  # in the group too
    h.step()
    assert len(_photos(h, ann)) == 2
    assert h.tg.sent("sendMessage", GROUP_ID) == []  # a 👍 only, never the photo
    assert h.tg.sent("setMessageReaction", GROUP_ID)
    h.tg.clear()
    h.tg.text(ANN, "/photos")
    h.step()
    (album,) = [c for c in h.tg.calls if c.method == "sendMediaGroup"]
    assert [album.files["p0"], album.files["p1"]] == [JPEG, JPEG + b"2"]
    assert album.body["protect_content"] == "true"
    h.tg.text(ANN, "/photos", GROUP)  # in a group: only the pointer to the private chat
    h.step()
    assert h.tg.texts(GROUP_ID)[-1] == texts.PRIVATE_ONLY
    assert [c for c in h.tg.calls if c.method in ("sendPhoto", "sendMediaGroup")] == [album]


def test_photos_first_shows_the_first_and_the_latest(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    for n in range(3):
        h.tg.photo(ANN, JPEG + bytes([n]), caption="progress", unique=f"u{n}")
        h.step()
        h.clock.advance(7 * 24 * 3600)
    h.tg.clear()
    h.tg.text(ANN, "/photos first")
    h.step()
    (album,) = [c for c in h.tg.calls if c.method == "sendMediaGroup"]
    assert [album.files["p0"], album.files["p1"]] == [JPEG + b"\x00", JPEG + b"\x02"]


def test_private_photo_without_caption_asks_first(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    add_member(h, BEN_TG, "Ben")
    h.tg.photo(ANN, JPEG)
    h.step()
    assert h.tg.texts(ANN_TG) == [texts.PHOTO_ASK]
    save, skip = h.tg.buttons(ANN_TG)
    assert save.startswith("psave:") and skip.startswith("pskip:")
    assert _downloads(h) == [] and _photos(h, ann) == []  # nothing fetched before the press
    h.tg.press(BEN, save)
    h.step()
    assert h.tg.answers()[-1] == texts.NOT_YOURS and _downloads(h) == []
    h.tg.press(ANN, save)
    h.step()
    assert len(_photos(h, ann)) == 1 and h.tg.texts(ANN_TG)[-1] == texts.PHOTO_SAVED
    h.tg.photo(ANN, JPEG + b"x", unique="u-other")
    h.step()
    _, skip = h.tg.buttons(ANN_TG)
    h.tg.press(ANN, skip)
    h.step()
    assert len(_photos(h, ann)) == 1 and h.tg.texts(ANN_TG)[-1] == texts.PHOTO_SKIPPED
    with h.factory() as db:  # the offered file's reference is not kept
        offered = db.scalars(select(BotAction).where(BotAction.kind == "photo_ask")).all()
    assert [r.payload for r in offered] == [{}]


def test_group_photo_without_progress_caption_is_ignored(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, JPEG, GROUP)
    h.tg.photo(ANN, JPEG, GROUP, caption="look at this view", unique="u2")
    h.step()
    assert _downloads(h) == [] and _photos(h, ann) == []
    assert h.tg.texts(GROUP_ID) == [] and h.count(BotAction) == 0


def test_a_photo_caption_can_be_a_log(h: Harness) -> None:
    from tests.bot.test_logging import _sets, _setup

    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    _setup(h, ann)
    h.tg.photo(ANN, JPEG, GROUP, caption="bench 100x5")
    h.step()
    assert _sets(h, ann) == [("bench-press", 100.0, 5)]
    assert _downloads(h) == [] and _photos(h, ann) == []


def test_image_sent_as_file_is_refused(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    doc = {"file_id": "d1", "file_unique_id": "du1", "mime_type": "image/jpeg"}
    h.tg.text(ANN, "", document=doc)
    h.tg.text(ANN, "", GROUP, document=doc, caption="progress")
    h.tg.text(ANN, "", GROUP, document=doc)  # any other file in the group: not ours
    h.step()
    assert h.tg.texts(ANN_TG) == [texts.PHOTO_FILE]
    assert h.tg.texts(GROUP_ID) == [texts.PHOTO_FILE]
    assert not [c for c in h.tg.calls if c.method in ("getFile", "download")]
    assert _photos(h, ann) == []


def test_photo_above_5_mb_is_refused(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, b"x" * (photos.MAX_BYTES + 1), caption="progress")
    h.step()
    assert h.tg.texts(ANN_TG) == [texts.PHOTO_TOO_BIG]
    assert _downloads(h) == [] and _photos(h, ann) == []


def test_undo_removes_the_photo_and_its_file(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, JPEG, caption="progress")
    h.step()
    (row,) = _photos(h, ann)
    path = _file(h, row)
    h.tg.press(ANN, h.tg.buttons(ANN_TG)[0])
    h.step()
    assert _photos(h, ann) == [] and not path.exists()


def test_a_failed_turn_leaves_no_file(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    """The file is written before the commit; when the turn fails after that, it goes again."""
    from homehub_fitness.bot.handlers import photos as handler

    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")

    def boom(**kwargs: object) -> object:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(handler, "BotAction", boom)
    h.tg.photo(ANN, JPEG, caption="progress")
    h.step()
    assert h.tg.texts(ANN_TG) == [texts.FAILED]
    folder = photos.folder(h.runner.runtime.config.data_dir, ann)
    assert _photos(h, ann) == []
    assert list(folder.iterdir()) == []  # written, then removed with the rollback


def test_forget_deletes_files(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, JPEG, caption="progress")
    h.step()
    folder = _file(h, _photos(h, ann)[0]).parent
    assert folder.is_dir()
    h.tg.text(ANN, "/forget")
    h.step()
    h.tg.press(ANN, "forget:1")
    h.step()
    h.tg.press(ANN, "forget:2")
    h.step()
    assert _photos(h, ann) == [] and not folder.exists()


def test_missing_file_is_reported_not_crashed(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, JPEG, caption="progress")
    h.step()
    _file(h, _photos(h, ann)[0]).unlink()  # a restored database, a file that is gone
    h.tg.clear()
    h.tg.text(ANN, "/photos")
    h.step()
    assert h.tg.texts(ANN_TG) == [texts.PHOTO_GONE]
    assert not [c for c in h.tg.calls if c.method in ("sendPhoto", "sendMediaGroup")]


def test_the_same_photo_twice_is_saved_once(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.photo(ANN, JPEG, caption="progress", unique="same")
    h.tg.photo(ANN, JPEG, caption="progress", unique="same")
    h.step()
    assert len(_photos(h, ann)) == 1 and len(_downloads(h)) == 1
