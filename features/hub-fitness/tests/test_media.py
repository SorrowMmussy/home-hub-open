"""Exercise media in the catalog.

The shipped pictures, steps and video links meet every rule, and each rule catches a break.
Broken cases change a copy of the media in memory (``dataclasses.replace``) or a small picture
folder of their own; the shipped files are never touched.
"""

import hashlib
import json
import shutil
from dataclasses import replace
from importlib import resources
from pathlib import Path

from homehub_fitness.catalog.loader import DATA_DIR, default_catalog
from homehub_fitness.catalog.model import (
    MEDIA_LICENCES,
    Catalog,
    Credit,
    ExerciseMedia,
    Media,
    Picture,
    Video,
)
from homehub_fitness.catalog.validate import (
    MEDIA_FOLDER_MAX_BYTES,
    MIN_PICTURES,
    MIN_VIDEOS,
    PICTURE_MAX_BYTES,
    VIDEO_ID_RE,
    media_errors,
    png_size,
)

MEDIA = Path(resources.files("homehub_fitness.catalog") / "media")  # type: ignore[arg-type]


def _c() -> Catalog:
    return default_catalog()


def test_shipped_media_is_valid() -> None:
    assert media_errors(_c()) == []


def test_every_picture_has_exactly_one_credit_and_an_allowed_licence() -> None:
    m = _c().media
    files = [item.image.file for item in m.items.values() if item.image is not None]
    rows = [r.file for r in m.credits]
    assert sorted(files) == sorted(rows)
    assert len(rows) == len(set(rows))
    for r in m.credits:
        assert r.licence in MEDIA_LICENCES
        assert r.licence_url.startswith("https://creativecommons.org/")
        assert r.author and r.source_url.startswith("https://") and r.changes
        if r.after_url:  # traced from Everkinetic: both are credited
            assert r.author.endswith("after Everkinetic")


def test_no_orphan_pictures() -> None:
    m = _c().media
    on_disk = {p.name for p in (MEDIA / "exercises").iterdir()}
    assert on_disk == set(m.paths)
    assert on_disk == {r.file for r in m.credits}
    for name in on_disk:
        data = (MEDIA / "exercises" / name).read_bytes()
        assert hashlib.sha256(data).hexdigest()[:8] == name[-12:-4]
        assert len(data) <= PICTURE_MAX_BYTES and png_size(data) == (1024, 512)


def test_every_exercise_has_steps() -> None:
    c = _c()
    for x in c.exercises.values():
        if x.retired:
            continue
        steps = c.media.items[x.id].steps
        assert 3 <= len(steps) <= 6, x.id
        assert all(20 <= len(s) <= 160 and s.endswith(".") for s in steps), x.id


def test_main_exercises_have_a_picture() -> None:
    c = _c()
    exempt = dict(c.meta.media_exempt)
    for x in c.exercises.values():
        if x.rank in (1, 2) and not x.retired:
            assert c.media.picture(x.id) is not None or x.id in exempt, x.id
    assert all(reason for reason in exempt.values())


def test_media_coverage_floor() -> None:
    c = _c()
    live = [x for x in c.exercises.values() if not x.retired]
    assert sum(c.media.picture(x.id) is not None for x in live) >= MIN_PICTURES
    assert sum(c.media.items[x.id].video is not None for x in live) >= MIN_VIDEOS
    size = sum(p.stat().st_size for p in (MEDIA / "exercises").iterdir())
    assert size <= MEDIA_FOLDER_MAX_BYTES


def test_video_ids_and_channels_are_valid() -> None:
    m = _c().media
    assert m.channels
    for ch in m.channels.values():
        assert ch.url.startswith("https://www.youtube.com/")
    for item in m.items.values():
        if item.video is not None:
            assert VIDEO_ID_RE.match(item.video.id)
            assert item.video.channel in m.channels
            assert item.video.url == "https://www.youtube.com/watch?v=" + item.video.id
            assert 0 < len(item.video.title) <= 120


def test_ids_lock_and_exercises_json_are_unchanged() -> None:
    """Media is additive: exercises.json keeps exactly the locked ids, and old plans and logs
    (which hold only those ids) are untouched by it."""
    c = _c()
    raw = json.loads((DATA_DIR / "exercises.json").read_text(encoding="utf-8"))
    ids = [x["id"] for x in raw]
    assert len(ids) == len(set(ids)) and sorted(ids) == sorted(c.ids_lock["exercises"])
    assert set(c.exercises) == set(c.ids_lock["exercises"])
    assert all("media" not in x and "steps" not in x for x in raw)
    assert set(c.media.items) <= set(c.exercises)


def test_borrowed_pictures_name_the_same_movement() -> None:
    c = _c()
    for ex_id, item in c.media.items.items():
        if item.image_of is None:
            continue
        found = c.media.picture(ex_id)
        assert found is not None and found[1] == item.image_of
        assert c.exercises[item.image_of].pattern == c.exercises[ex_id].pattern


def test_wheel_holds_the_media() -> None:
    """The pictures, their credits and the media JSON are package data (``importlib``)."""
    pkg = resources.files("homehub_fitness.catalog")
    name = _c().media.items["back-squat"].image
    assert name is not None
    assert (pkg / "media" / "exercises" / name.file).is_file()
    assert (pkg / "media" / "ATTRIBUTION.json").is_file()
    assert "Attribution-ShareAlike 4.0" in (pkg / "media" / "LICENSE").read_text()
    assert (pkg / "data" / "exercise_media.json").is_file()


# --- each rule catches a break ---------------------------------------------------------------


def _with(c: Catalog, **items: ExerciseMedia) -> Catalog:
    return replace(c, media=replace(c.media, items=c.media.items | items))


def _has(errors: list[str], *parts: str) -> bool:
    return any(all(p in e for p in parts) for e in errors)


def test_rule_unknown_exercise_and_bad_image_of() -> None:
    c = _c()
    errors = media_errors(_with(c, **{"no-such-move": ExerciseMedia(steps=("A",))}))
    assert _has(errors, "no-such-move", "not a catalog exercise")
    errors = media_errors(_with(c, **{"plank": ExerciseMedia(image_of="reverse-nordic")}))
    assert _has(errors, "media plank", "has no picture of its own")


def test_rule_steps() -> None:
    c = _c()
    item = c.media.items["plank"]
    short = replace(item, steps=("Hold it.", "Breathe.", "Rest."))
    assert _has(media_errors(_with(c, plank=short)), "media plank", "step 1", "full stop")
    two = replace(item, steps=item.steps[:2])
    assert _has(media_errors(_with(c, plank=two)), "media plank", "needs 3-6 steps")
    none = replace(item, steps=())
    assert _has(media_errors(_with(c, plank=none)), "media plank: no steps")


def test_rule_video() -> None:
    c = _c()
    item = c.media.items["plank"]
    bad = replace(item, video=Video(id="short", channel="nowhere", title="x" * 121))
    errors = media_errors(_with(c, plank=bad))
    assert _has(errors, "plank", "11 YouTube characters")
    assert _has(errors, "plank", "not in channels")
    assert _has(errors, "plank", "title must be")


def test_rule_coverage_and_main_pictures() -> None:
    c = _c()
    bare = {k: replace(v, image=None, image_of=None, video=None) for k, v in c.media.items.items()}
    errors = media_errors(replace(c, media=replace(c.media, items=bare, credits=())))
    assert _has(errors, "back-squat", "ranked 1 in squat and has no picture")
    assert _has(errors, f"(at least {MIN_PICTURES})")
    assert _has(errors, f"(at least {MIN_VIDEOS})")


def test_rule_picture_files(tmp_path: Path) -> None:
    """A small picture folder of its own: missing, foreign, renamed, uncredited, too big."""
    c = _c()
    folder = tmp_path / "media"
    (folder / "exercises").mkdir(parents=True)
    pic = c.media.items["back-squat"].image
    assert pic is not None
    data = (MEDIA / "exercises" / pic.file).read_bytes()
    (folder / "exercises" / pic.file).write_bytes(data)
    (folder / "exercises" / "stray.png").write_bytes(data)
    big = b"\x89PNG\r\n\x1a\n" + b"\0" * (PICTURE_MAX_BYTES + 1)
    big_name = f"plank-{hashlib.sha256(big).hexdigest()[:8]}.png"
    (folder / "exercises" / big_name).write_bytes(big)
    credit = c.media.credit_for(pic.file)
    assert credit is not None
    items = {
        "back-squat": c.media.items["back-squat"],
        "plank": replace(c.media.items["plank"], image=Picture(big_name, 1024, 512, "Plank")),
        "push-up": replace(
            c.media.items["push-up"], image=Picture("push-up-00000000.png", 1024, 512, "x")
        ),
        "crunch": replace(c.media.items["crunch"], image=Picture("other.png", 1024, 512, "x")),
    }
    bad_licence = replace(credit, file="ghost-12345678.png", licence="all-rights-reserved")
    media = Media(folder=folder, channels=c.media.channels, items=items, credits=(credit,))
    media = replace(media, credits=(credit, bad_licence))
    errors = media_errors(replace(c, media=media))
    assert _has(errors, "media push-up", "is missing")
    assert _has(errors, "media crunch", "is not <id>-<8 hex>.png")
    assert _has(errors, "media plank", "bytes (max")
    assert _has(errors, "media plank", "is not a PNG")
    assert _has(errors, "media plank", "0 credit rows")
    assert _has(errors, "ghost-12345678.png has no picture")
    assert _has(errors, "ghost-12345678.png licence")
    assert _has(errors, "file stray.png is not a catalog picture")
    # the same bytes under another hash
    renamed = "back-squat-ffffffff.png"
    shutil.copy(folder / "exercises" / pic.file, folder / "exercises" / renamed)
    items["back-squat"] = replace(items["back-squat"], image=replace(pic, file=renamed))
    errors = media_errors(replace(c, media=replace(media, items=items)))
    assert _has(errors, "back-squat-ffffffff.png does not match the hash")


def test_picture_lookup_borrows_and_says_whose() -> None:
    c = _c()
    own = c.media.picture("back-squat")
    assert own is not None and own[1] is None
    borrowed = c.media.picture("bodyweight-reverse-lunge")
    assert borrowed is not None and borrowed[1] == "reverse-lunge"
    assert c.media.picture("reverse-nordic") is None
    assert isinstance(c.media.credits[0], Credit)
