r"""Build the hinted static Funnel Sans weights the Hub's text uses.

Funnel Sans ships without hints, and its x-height is half the font size: in Windows Chrome at
100 % scale, 13 and 15 px text is soft. For each of 400, 500, 600 and 700 this script takes the
instance of the two variable files in ``web/public/fonts/`` (Latin and Latin Extended), merges them
into one font, adds TrueType hints with ttfautohint (default settings) and writes
``web/public/fonts/funnel-sans-hinted-<weight>.woff2``. Every other weight stays variable.

The hints are switched on only where they measured better in Windows Chrome, by each file's ``gasp``
table: 600 and 700 up to 26 px per em; 400 and 500 up to 13, at 15 to 17 and at 21 to 26. Everywhere
else they are off (smoothing only, drawn as the variable font). Measured in Windows Chrome 158 (the
gap between the dot of i and its stem, 360 cases: 12 to 24 px, 400 to 700, light and dark, 100 to
200 % scale): the default hints make 500 lose the dot at 18.5 to 19.5 px per em (15 px at 125 %,
13 px at 150 %), make 400 and 500 worse at 14 and 400 worse at 20. 400 and 500 share one table so
regular and medium text on one line are drawn the same way. From 27 up the unhinted font already
measures clear, so hints stay off there. Chrome obeys ``gasp`` per size. With these tables 83 of the
360 cases measure clearer than the unhinted font by more than 0.1 (0 is merged, 1 is clear) and none
measures less clear by more than 0.07.

All four fonts are checked before any file is written; one failed check writes nothing. Checks: the
code points are the two files' together; hhea, OS/2 and post metrics and unitsPerEm equal the
source instance's; every advance width equals the source's; fpgm, prep and cvt are there; the
``gasp`` table is the weight's one in GASP. They run on the woff2 bytes that get written.

Same bytes on every run: the timestamps are the source file's. The one command (pinned versions):

    uv run --no-project --with fonttools==4.69.1 --with ttfautohint-py==0.6.1 \
        --with brotli==1.2.1 python scripts/build-fonts.py
"""

import os
from io import BytesIO
from pathlib import Path

from fontTools.merge import Merger
from fontTools.misc.timeTools import epoch_diff
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from ttfautohint import ttfautohint

FONTS = Path(__file__).resolve().parent.parent / "web" / "public" / "fonts"
# Latin first: where both files have a code point (a few marks), its glyph is the one kept.
SOURCES = ("funnel-sans-latin-wght-normal.woff2", "funnel-sans-latin-ext-wght-normal.woff2")
WEIGHTS = (400, 500, 600, 700)
METRICS = {
    "hhea": ("ascent", "descent", "lineGap", "caretSlopeRise", "caretSlopeRun", "caretOffset"),
    "OS/2": (
        "usWeightClass", "usWidthClass", "fsSelection", "sTypoAscender", "sTypoDescender",
        "sTypoLineGap", "usWinAscent", "usWinDescent", "sxHeight", "sCapHeight",
        "yStrikeoutSize", "yStrikeoutPosition", "ySubscriptXSize", "ySubscriptYSize",
        "ySubscriptXOffset", "ySubscriptYOffset", "ySuperscriptXSize", "ySuperscriptYSize",
        "ySuperscriptXOffset", "ySuperscriptYOffset",
    ),
    "post": ("italicAngle", "underlinePosition", "underlineThickness", "isFixedPitch"),
    "head": ("unitsPerEm",),
}  # fmt: skip
HINT_TABLES = ("fpgm", "prep", "cvt ")
# gasp version 1, max px per em -> 0x000F grid-fit and smooth (hints on), 0x000A smooth only (off).
ON, OFF = 0x000F, 0x000A
REGULAR = {13: ON, 14: OFF, 17: ON, 20: OFF, 26: ON, 65535: OFF}  # 400 and 500
BOLD = {26: ON, 65535: OFF}  # 600 and 700
GASP = {400: REGULAR, 500: REGULAR, 600: BOLD, 700: BOLD}


def instance(name: str, wght: int) -> TTFont:
    """One weight of a variable file, as a plain TrueType font without the old hint tables."""
    font = instantiateVariableFont(TTFont(FONTS / name), {"wght": wght})
    font.flavor = None
    for tag in (*HINT_TABLES, "gasp"):  # ttfautohint writes its own
        if tag in font:
            del font[tag]
    return font


def check(font: TTFont, sources: list[TTFont], wght: int) -> list[str]:
    """What is wrong with the hinted font of a weight, measured against the source instances."""
    problems = [f"no {tag.strip()} table" for tag in HINT_TABLES if tag not in font]
    if "gasp" not in font or (font["gasp"].version, font["gasp"].gaspRange) != (1, GASP[wght]):
        problems.append(f"gasp is not version 1 with the ranges of GASP[{wght}]")
    cmap = font.getBestCmap()
    want = set().union(*(source.getBestCmap() for source in sources))
    if set(cmap) != want:
        missing, extra = len(want - set(cmap)), len(set(cmap) - want)
        problems.append(f"code points: {missing} missing, {extra} extra")
    for source in sources:
        for tag, attrs in METRICS.items():
            for attr in attrs:
                was, now = getattr(source[tag], attr), getattr(font[tag], attr)
                if was != now:
                    problems.append(f"{tag}.{attr} is {now}, source {was}")
    # The merge keeps every glyph of both files, in order, so each source glyph has a fixed index.
    order = font.getGlyphOrder()
    if len(order) != sum(len(source.getGlyphOrder()) for source in sources):
        return [*problems, f"{len(order)} glyphs, not the sources' sum"]
    offset, seen = 0, set()
    for source in sources:
        names = source.getGlyphOrder()
        for i, name in enumerate(names):
            if font["hmtx"][order[offset + i]][0] != source["hmtx"][name][0]:
                problems.append(f"advance of {name} moved")
        index = {name: offset + i for i, name in enumerate(names)}
        for cp, name in source.getBestCmap().items():
            if cp not in seen and cmap.get(cp) != order[index[name]]:
                problems.append(f"U+{cp:04X} maps to another glyph")
            seen.add(cp)
        offset += len(names)
    return problems


def build(wght: int, epoch: int) -> bytes:
    """The hinted woff2 of one weight; stops the script if a check fails."""
    sources = [instance(name, wght) for name in SOURCES]
    plain = BytesIO()
    Merger().merge(sources).save(plain)
    font = TTFont(BytesIO(ttfautohint(in_buffer=plain.getvalue(), epoch=epoch)))
    font["gasp"].version = 1
    font["gasp"].gaspRange = dict(GASP[wght])
    font.flavor = "woff2"
    out = BytesIO()
    font.save(out)
    font = TTFont(BytesIO(out.getvalue()))  # the checks read the bytes that get written
    if problems := check(font, sources, wght):
        raise SystemExit(f"wght {wght}: nothing written.\n  " + "\n  ".join(problems))
    print(f"wght {wght}: {len(font.getBestCmap())} code points, {len(font.getGlyphOrder())} glyphs")
    return out.getvalue()


def main() -> None:
    # The source's date in Unix seconds (head counts from 1904; epoch_diff is 1904 in Unix seconds).
    # fontTools stamps head.created/modified with SOURCE_DATE_EPOCH when it is set.
    epoch = TTFont(FONTS / SOURCES[0])["head"].modified + epoch_diff
    os.environ["SOURCE_DATE_EPOCH"] = str(epoch)
    built = {wght: build(wght, epoch) for wght in WEIGHTS}
    for wght, data in built.items():
        target = FONTS / f"funnel-sans-hinted-{wght}.woff2"
        target.write_bytes(data)
        print(f"{target.name}: {len(data)} bytes")


if __name__ == "__main__":
    main()
