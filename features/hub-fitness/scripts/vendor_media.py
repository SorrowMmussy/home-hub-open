"""Make the exercise pictures from upstream line drawings (dev tool, not in the package).

For every entry of ``scripts/media_map.json``
(``{our exercise id: {"source", "ref", "frames": [a, b], "shows"?}}``: the first frame is the
start and goes on the left; ``shows`` says how the drawing differs, e.g. "on a treadmill") it
takes two frames from a local checkout of the source at its pinned commit, draws them dark on
white, crops them to the figure, sets them side by side (1024 x 512, 16-grey palette PNG)
and writes:

- ``catalog/media/exercises/<id>-<sha8>.png`` (the 8 hex are the start of the file's SHA-256),
- the ``image`` entry of that id in ``catalog/data/exercise_media.json`` (nothing else),
- one row in ``catalog/media/ATTRIBUTION.json``.

Pictures of ids no longer in the map are deleted with their rows. Run it again with the same
inputs and nothing changes (the PNG bytes are deterministic; ``fetched_on`` stays).

Checkouts are untrusted downloads: keep each in its own empty folder outside the repo, pinned
to the commit below (a sparse checkout of the frames is enough), and run this with ``-I``::

    uv run --group media python -I scripts/vendor_media.py \\
        --checkout workout-guide=/tmp/wg --checkout everkinetic=/tmp/ek [--sheet /tmp/sheet]

``--sheet DIR`` also writes labelled contact sheets for checking the pictures by eye.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "homehub_fitness" / "catalog"
MAP = ROOT / "scripts" / "media_map.json"
MEDIA_JSON = PKG / "data" / "exercise_media.json"
EXERCISES_JSON = PKG / "data" / "exercises.json"
MEDIA_DIR = PKG / "media"
PICTURES = MEDIA_DIR / "exercises"
ATTRIBUTION = MEDIA_DIR / "ATTRIBUTION.json"

CC_BY_SA_4 = "https://creativecommons.org/licenses/by-sa/4.0/"
CHANGES = "Two frames drawn dark grey on white, cropped to the figure and set side by side."


@dataclass(frozen=True)
class Source:
    name: str
    repo: str
    commit: str
    # "alpha": white lines on a clear ground (the alpha is the ink); "dark": dark lines on white
    ink: str
    author: str


SOURCES = {
    "workout-guide": Source(
        name="Workout Guide",
        repo="https://github.com/bryllim/workout-guide",
        commit="aac599224bb9780305239607ef98540b7e0ce389",
        ink="alpha",
        author="Bryl Lim",
    ),
    "everkinetic": Source(
        name="Everkinetic",
        repo="https://github.com/everkinetic/data",
        commit="446bb9a3d0c3beb6b84f7c9d77dfc8af707a2ab6",
        ink="dark",
        author="Everkinetic (Greg Priday)",
    ),
}

CELL = 512
MARGIN = 20
INK = 40  # the darkest grey of a line
LEVELS = 16
MAX_UPSCALE = 2.0
SEPARATOR = 228


@dataclass(frozen=True)
class Upstream:
    paths: tuple[Path, Path]
    title: str
    author: str
    source_url: str
    after_url: str | None
    ref: str


def _read_head(checkout: Path) -> str | None:
    """The checked-out commit, read from the file (no git command runs in the download)."""
    head = checkout / ".git" / "HEAD"
    if not head.is_file():
        return None
    text = head.read_text(encoding="ascii", errors="replace").strip()
    return text if re.fullmatch(r"[0-9a-f]{40}", text) else None


def _workout_guide(checkout: Path, ref: str, frames: list[int]) -> Upstream:
    src = SOURCES["workout-guide"]
    pkg = checkout / "packages" / "workout-guide"
    manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    entry = next((e for e in manifest if e["slug"] == ref), None)
    if entry is None:
        raise SystemExit(f"workout-guide has no slug {ref!r}")
    after = None
    for frame in entry["frames"]:
        if frame["index"] in frames and frame["attribution"].get("source"):
            after = frame["attribution"]["source"]["url"]
    author = src.author + (", after Everkinetic" if after else "")
    a, b = frames
    return Upstream(
        paths=(pkg / "assets" / ref / f"frame-{a}.png", pkg / "assets" / ref / f"frame-{b}.png"),
        title=str(entry["name"]),
        author=author,
        source_url=f"{src.repo}/tree/{src.commit}/packages/workout-guide/assets/{ref}",
        after_url=after,
        ref=f"workout-guide@{src.commit[:7]}:{ref} frames {a},{b}",
    )


EK_FRAMES = {1: "relaxation", 2: "tension"}


def _everkinetic(checkout: Path, ref: str, frames: list[int]) -> Upstream:
    src = SOURCES["everkinetic"]
    data = json.loads((checkout / "dist" / "exercises.json").read_text(encoding="utf-8"))
    entry = next((e for e in data if e["id"] == ref), None)
    if entry is None:
        raise SystemExit(f"everkinetic has no id {ref!r}")
    a, b = (EK_FRAMES[f] for f in frames)
    png = checkout / "dist" / "png"
    return Upstream(
        paths=(png / f"{ref}-{a}.png", png / f"{ref}-{b}.png"),
        title=str(entry["title"]),
        author=src.author,
        source_url=f"{src.repo}/blob/{src.commit}/dist/png/{ref}-{a}.png",
        after_url=None,
        ref=f"everkinetic@{src.commit[:7]}:{ref} frames {a},{b}",
    )


def _ink(path: Path, mode: str) -> Image.Image:
    """The frame as an 8-bit ink layer: 255 where a line is, 0 on the ground."""
    with Image.open(path) as im:
        rgba = im.convert("RGBA")
    alpha = rgba.getchannel("A")
    if mode == "alpha":
        return alpha
    lum = rgba.convert("L")
    dark = lum.point(lambda v: 255 - v)
    return Image.composite(dark, Image.new("L", rgba.size, 0), alpha)


def _bbox(ink: Image.Image) -> tuple[int, int, int, int]:
    box = ink.point(lambda v: 255 if v > 12 else 0).getbbox()
    if box is None:
        raise SystemExit("an empty frame")
    return box


def render(paths: tuple[Path, Path], mode: str) -> bytes:
    """Two frames side by side on white, at one scale, as a 16-grey palette PNG."""
    inks = [_ink(p, mode) for p in paths]
    shared = inks[0].size == inks[1].size
    if shared:
        # Frames drawn on one canvas keep their places: crop both to the union of the figures.
        boxes = [_bbox(i) for i in inks]
        union = (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
        crops = [i.crop(union) for i in inks]
    else:
        # Frames trimmed one by one (same drawing scale): crop each, stand them on one floor.
        crops = [i.crop(_bbox(i)) for i in inks]
    room = CELL - 2 * MARGIN
    scale = min(MAX_UPSCALE, *(min(room / c.width, room / c.height) for c in crops))
    canvas = Image.new("L", (2 * CELL, CELL), 0)
    for n, crop in enumerate(crops):
        w, h = max(1, round(crop.width * scale)), max(1, round(crop.height * scale))
        small = crop.resize((w, h), Image.Resampling.LANCZOS)
        x = n * CELL + (CELL - w) // 2
        y = (CELL - h) // 2 if shared else CELL - MARGIN - h
        canvas.paste(small, (x, y))
    # Ink to grey on white, then 16 greys (a 4-bit palette keeps the file small).
    grey = canvas.point(lambda v: round(255 - v * (255 - INK) / 255))
    draw = ImageDraw.Draw(grey)
    draw.line([(CELL, 3 * MARGIN), (CELL, CELL - 3 * MARGIN)], fill=SEPARATOR, width=2)
    step = 255 / (LEVELS - 1)
    index = grey.point(lambda v: round(v / step))
    out = Image.frombytes("P", index.size, index.tobytes())
    palette: list[int] = []
    for i in range(LEVELS):
        v = round(i * step)
        palette += [v, v, v]
    out.putpalette(palette)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True, bits=4)
    return buf.getvalue()


def _load(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _dump(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sheets(out: Path, made: list[tuple[str, str, bytes]]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    per, cols, tw, th, label = 24, 4, 512, 256, 22
    for page in range(0, len(made), per):
        chunk = made[page : page + per]
        rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("L", (cols * tw, rows * (th + label)), 255)
        draw = ImageDraw.Draw(sheet)
        for n, (ex_id, ref, png) in enumerate(chunk):
            with Image.open(io.BytesIO(png)) as im:
                thumb = im.convert("L").resize((tw, th), Image.Resampling.LANCZOS)
            x, y = (n % cols) * tw, (n // cols) * (th + label)
            sheet.paste(thumb, (x, y + label))
            draw.rectangle([x, y + label, x + tw - 1, y + label + th - 1], outline=160)
            draw.text((x + 4, y + 4), f"{ex_id}  <-  {ref}", fill=0)
        sheet.save(out / f"sheet-{page // per + 1:02d}.png")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--checkout", action="append", default=[], help="source=PATH (each source)")
    ap.add_argument("--map", type=Path, default=MAP)
    ap.add_argument("--sheet", type=Path, help="also write contact sheets into this folder")
    ap.add_argument("--today", default=date.today().isoformat())
    args = ap.parse_args(argv)

    checkouts: dict[str, Path] = {}
    for item in args.checkout:
        name, _, path = item.partition("=")
        if name not in SOURCES or not path:
            raise SystemExit(f"bad --checkout {item!r}; sources: {', '.join(SOURCES)}")
        checkouts[name] = Path(path).resolve()
        head = _read_head(checkouts[name])
        if head is not None and head != SOURCES[name].commit:
            raise SystemExit(f"{name} is at {head[:7]}, pinned {SOURCES[name].commit[:7]}")

    mapping: dict[str, dict[str, Any]] = json.loads(args.map.read_text(encoding="utf-8"))
    exercises = {x["id"]: x for x in _load(EXERCISES_JSON, [])}
    media = _load(MEDIA_JSON, {"version": 1, "channels": {}, "items": {}})
    old_rows = {r["file"]: r for r in _load(ATTRIBUTION, {"items": []})["items"]}
    PICTURES.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    made: list[tuple[str, str, bytes]] = []
    keep: set[str] = set()
    for ex_id in sorted(mapping):
        entry = mapping[ex_id]
        if ex_id not in exercises:
            raise SystemExit(f"{ex_id} is not a catalog exercise")
        source = entry["source"]
        if source not in checkouts:
            raise SystemExit(f"{ex_id}: no --checkout for {source}")
        frames = list(entry.get("frames", [1, 3] if source == "workout-guide" else [1, 2]))
        reader = _workout_guide if source == "workout-guide" else _everkinetic
        up = reader(checkouts[source], str(entry["ref"]), frames)
        png = render(up.paths, SOURCES[source].ink)
        name = f"{ex_id}-{hashlib.sha256(png).hexdigest()[:8]}.png"
        target = PICTURES / name
        if not target.exists() or target.read_bytes() != png:
            target.write_bytes(png)
        keep.add(name)
        made.append((ex_id, f"{source}:{entry['ref']}", png))
        with Image.open(io.BytesIO(png)) as im:
            w, h = im.size
        item = media["items"].setdefault(ex_id, {})
        image: dict[str, Any] = {
            "file": name,
            "w": w,
            "h": h,
            "alt": f"{exercises[ex_id]['name_en']}: start on the left, end on the right",
        }
        if entry.get("shows"):
            # The drawing's equipment differs a little from ours: the caption says so.
            image["shows"] = str(entry["shows"])
        item["image"] = image
        item.pop("image_of", None)
        old = old_rows.get(name)
        rows.append(
            {
                "file": name,
                "exercise_id": ex_id,
                "title": up.title,
                "author": up.author,
                "source_url": up.source_url,
                "after_url": up.after_url,
                "licence": "CC-BY-SA-4.0",
                "licence_url": CC_BY_SA_4,
                "changes": CHANGES,
                "upstream_ref": up.ref,
                "fetched_on": old["fetched_on"] if old else args.today,
            }
        )
    for path in PICTURES.glob("*.png"):
        if path.name not in keep:
            path.unlink()
    for ex_id, item in media["items"].items():
        if ex_id not in mapping and "image" in item:
            del item["image"]
    media["items"] = dict(sorted(media["items"].items()))
    _dump(MEDIA_JSON, media)
    _dump(ATTRIBUTION, {"version": 1, "items": rows})
    if args.sheet:
        _sheets(args.sheet, made)
    size = sum(p.stat().st_size for p in PICTURES.glob("*.png"))
    biggest = max((p.stat().st_size for p in PICTURES.glob("*.png")), default=0)
    print(f"{len(rows)} pictures, {size / 1e6:.1f} MB, largest {biggest / 1e3:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
