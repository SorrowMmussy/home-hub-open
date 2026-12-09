"""What the weekly link check heard of each exercise video.

The checker (``outbound/linkcheck.py``, the bot process only) asks YouTube's oEmbed address
about each video and hands its :class:`Verdict` list here; this module only reads and writes the
global table ``fitness_media_status``. The rules:

- 200: alive (``ok`` True, the 404 count starts again).
- 404: one more fail; two in a row: dead (``ok`` False). A dead video is hidden everywhere
  (:func:`dead_ids`) until a later check answers 200, or the catalog names another video.
- 401 or 403: unsure (``ok`` None): kept and reported. YouTube answers 401 for a video whose
  embedding is switched off, and such a video still plays.
- anything else (a timeout, 5xx, 429): no verdict; the row stays as it was.

A row belongs to one video id: when the catalog names a new video for the exercise, the old
row's verdict does not carry over. Ids and codes only; never a title.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_fitness.catalog.model import Catalog
from homehub_fitness.models import MediaStatus

DEAD_AFTER = 2  # 404s in a row
UNSURE_CODES = frozenset({401, 403})


@dataclass(frozen=True)
class Verdict:
    """One oEmbed answer: the HTTP status, or None when there was no answer."""

    exercise_id: str
    video_id: str
    code: int | None


def videos(catalog: Catalog) -> list[tuple[str, str]]:
    """(exercise id, video id) of every exercise in use with a video, in id order."""
    out = []
    for ex_id, item in sorted(catalog.media.items.items()):
        x = catalog.exercises.get(ex_id)
        if x is not None and not x.retired and item.video is not None:
            out.append((ex_id, item.video.id))
    return out


def apply(db: Session, verdicts: Iterable[Verdict], now: datetime) -> dict[str, int]:
    """Write the verdicts (the caller commits). Returns counts: alive, dead, unsure, none."""
    counts = {"alive": 0, "dead": 0, "unsure": 0, "none": 0}
    for v in verdicts:
        if v.code is None or (v.code not in UNSURE_CODES and v.code not in (200, 404)):
            counts["none"] += 1
            continue
        row = db.get(MediaStatus, v.exercise_id)
        if row is None:
            row = MediaStatus(exercise_id=v.exercise_id, video_id=v.video_id, ok=None, fails=0)
            db.add(row)
        elif row.video_id != v.video_id:  # the catalog names another video now
            row.video_id, row.ok, row.fails = v.video_id, None, 0
        if v.code == 200:
            row.ok, row.fails = True, 0
        elif v.code == 404:
            row.fails = (row.fails or 0) + 1
            if row.fails >= DEAD_AFTER:
                row.ok = False
        else:
            row.ok, row.fails = None, 0
        row.code, row.checked_at = v.code, now
        counts["alive" if row.ok else "dead" if row.ok is False else "unsure"] += 1
    db.flush()
    return counts


def _rows(db: Session, catalog: Catalog) -> dict[str, MediaStatus]:
    """Status rows that still speak of the catalog's current video of each exercise."""
    current = dict(videos(catalog))
    return {
        r.exercise_id: r
        for r in db.scalars(select(MediaStatus))
        if current.get(r.exercise_id) == r.video_id
    }


def dead_ids(db: Session, catalog: Catalog) -> set[str]:
    """Exercises whose video link is hidden (two 404s in a row)."""
    return {k for k, r in _rows(db, catalog).items() if r.ok is False}


def is_dead(db: Session, catalog: Catalog, exercise_id: str) -> bool:
    item = catalog.media.items.get(exercise_id)
    if item is None or item.video is None:
        return False
    row = db.get(MediaStatus, exercise_id)
    return row is not None and row.video_id == item.video.id and row.ok is False


def summary(db: Session, catalog: Catalog) -> dict[str, Any]:
    """``GET /agent/media``: how many videos, how many alive, which dead or unsure, when."""
    rows = _rows(db, catalog)
    checked = [r.checked_at for r in rows.values()]
    return {
        "videos": len(videos(catalog)),
        "alive": sum(r.ok is True for r in rows.values()),
        "dead": sorted(k for k, r in rows.items() if r.ok is False),
        "unsure": sorted(k for k, r in rows.items() if r.ok is None),
        "checked_at": max(checked).isoformat() if checked else None,
    }
