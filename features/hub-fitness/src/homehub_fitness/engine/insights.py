"""Analysis people read. Pure: no database, no clock.

- :func:`strength_trend`: one main lift: the best e1RM of its last 3 sessions now, 4 and 12
  weeks ago, and the trend word. The e1RM is the app's own (``progression.session_metric``:
  Epley, 12-rep cap, as the exercise page shows it); the word is ``progression.trend_word``.
  Lighter-week sessions are left out, as everywhere, so a deload never reads as a drop.
- :func:`volume_weeks`: sets per tracked muscle group and ISO week (1 primary, 0.5
  secondary, as ``engine/volume``) against the member's band, with a word for the 4-week
  average of the last full weeks (the current week is never in it; nor is a lighter week or
  a week before the first program).
- :func:`weeks_as_planned`: of the last 12 full weeks in which a program planned sessions,
  those with every planned session done. Each date uses the program that held it then. A week
  is never "missed": it is counted or not.
- :func:`effort_load` and :func:`effort_word`: session RPE times minutes per week, against the
  member's own 4-week average, in words. Never compared with anyone else.
- :func:`level_up_due`: a Beginner with 12 training weeks and 24 finished sessions is asked
  once about Intermediate.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from homehub_fitness.catalog.model import Exercise
from homehub_fitness.engine import progression as pg
from homehub_fitness.engine.program import scheduled_day_index

MAIN_LIFTS = 6  # strength rows at most: the active program's priority-1 exercises
RECENT = 3  # sessions in "the best of the last 3"
AVG_WEEKS = 4  # weeks in the averages (sets per muscle, effort)
PLANNED_WEEKS = 12  # weeks in "weeks as planned"
LOOK_BACK_WEEKS = 104  # how far "weeks as planned" walks back for 12 weeks with a program
NEXT_LEVEL = {"new": "some"}  # Beginner → Intermediate; nothing else is suggested
LEVEL_UP_WEEKS = 12
LEVEL_UP_SESSIONS = 24
VOLUME_WORDS = ("below", "in_range", "above")


# --- strength ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Strength:
    """One main lift. ``unit``: ``kg`` (best e1RM of a loaded lift), ``reps`` (bodyweight or
    assisted: best reps) or ``s`` (timed: best seconds). ``now``, ``then_4w`` and ``then_12w``:
    the best of the last 3 sessions as of today, 28 and 84 days ago (None: no session yet
    then). ``sessions``: finished, non-lighter sessions with working sets."""

    exercise_id: str
    unit: str
    now: float | None
    then_4w: float | None
    then_12w: float | None
    trend: str
    sessions: int

    def change(self, then: float | None) -> tuple[float | None, float | None]:
        """(change, change in %) against ``then``; None when either side is unknown."""
        if self.now is None or then is None or then <= 0:
            return None, None
        return self.now - then, (self.now - then) / then * 100


def unit_of(ex: Exercise) -> str:
    if ex.measure == "seconds":
        return "s"
    return "kg" if ex.load == "external" else "reps"


def best_recent(ex: Exercise, history: Sequence[pg.SessionRec], upto: date | None) -> float | None:
    """The best ``session_metric`` of the last 3 sessions on or before ``upto`` that have one
    (finished, not a lighter week; a loaded lift needs a set of 12 reps or fewer)."""
    values = [
        m
        for h in history
        if not h.is_deload and h.working and (upto is None or h.day <= upto)
        if (m := pg.session_metric(ex, h)) > 0
    ]
    return max(values[-RECENT:]) if values else None


def strength_trend(ex: Exercise, history: Sequence[pg.SessionRec], today: date) -> Strength:
    """``history``: the member's finished sessions of this exercise, oldest first, as
    ``services/workouts.history`` gives them (lighter weeks flagged, not removed)."""
    hist = [h for h in history if h.working and h.day <= today]
    return Strength(
        exercise_id=ex.id,
        unit=unit_of(ex),
        now=best_recent(ex, hist, today),
        then_4w=best_recent(ex, hist, today - timedelta(days=28)),
        then_12w=best_recent(ex, hist, today - timedelta(days=84)),
        trend=pg.trend_word(ex, hist),
        sessions=sum(1 for h in hist if not h.is_deload),
    )


# --- sets per muscle ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Volume:
    """One tracked group: done sets per week (oldest first, the last one the current week),
    the 4-week average and its word (None: no full week to average yet)."""

    group: str
    sets: tuple[float, ...]
    avg: float | None
    word: str | None


def volume_word(avg: float, band: tuple[int, int]) -> str:
    lo, hi = band
    return "below" if avg < lo else "above" if avg > hi else "in_range"


def volume_weeks(
    weeks: Sequence[Mapping[str, float]],
    groups: Sequence[str],
    band: tuple[int, int],
    usable: Sequence[bool],
) -> list[Volume]:
    """``weeks``: done sets per group of each ISO week, oldest first; the last is the current
    week and never counts in the average. ``usable[i]``: week ``i`` may count (a program
    existed, and it was not a lighter week). The average takes the last 4 usable full weeks."""
    picks = [i for i in range(len(weeks) - 1) if usable[i]][-AVG_WEEKS:]
    out = []
    for g in groups:
        sets = tuple(round(w.get(g, 0.0), 1) for w in weeks)
        if picks:
            avg = round(sum(weeks[i].get(g, 0.0) for i in picks) / len(picks), 1)
            out.append(Volume(g, sets, avg, volume_word(avg, band)))
        else:
            out.append(Volume(g, sets, None, None))
    return out


# --- weeks as planned --------------------------------------------------------------------------


@dataclass(frozen=True)
class Span:
    """A program as far as the schedule needs it. Where two cover a date, the active one
    wins, then the later one (a program taken back keeps a one-day row)."""

    id: int
    starts_on: date
    ended_on: date | None
    days: int  # program days (the template's)
    lifting_weekdays: tuple[int, ...]
    active: bool

    def covers(self, d: date) -> bool:
        return self.starts_on <= d and (self.ended_on is None or d <= self.ended_on)


def planned_on(spans: Sequence[Span], d: date) -> bool | None:
    """Was a session planned on ``d``? None: no program held that date."""
    covering = [s for s in spans if s.covers(d)]
    if not covering:
        return None
    s = max(covering, key=lambda s: (s.active, s.id))
    return scheduled_day_index(s.days, list(s.lifting_weekdays), d) is not None


@dataclass(frozen=True)
class PlannedWeek:
    monday: date
    planned: int
    done: int

    @property
    def as_planned(self) -> bool:
        return self.done >= self.planned


def weeks_as_planned(
    spans: Sequence[Span], done: Sequence[date], today: date, weeks: int = PLANNED_WEEKS
) -> list[PlannedWeek]:
    """The last ``weeks`` full ISO weeks in which a program planned at least one session,
    oldest first. ``done``: the dates of finished strength sessions (one entry each; a session
    on another day than planned still counts for its week). The current week never counts;
    weeks before the first program are never looked at."""
    if not spans:
        return []
    first = min(s.starts_on for s in spans)
    first_monday = first - timedelta(days=first.weekday())
    per_week: dict[date, int] = {}
    for d in done:
        monday = d - timedelta(days=d.weekday())
        per_week[monday] = per_week.get(monday, 0) + 1
    monday = today - timedelta(days=today.weekday() + 7)
    out: list[PlannedWeek] = []
    for _ in range(LOOK_BACK_WEEKS):
        if monday < first_monday or len(out) >= weeks:
            break
        planned = sum(1 for i in range(7) if planned_on(spans, monday + timedelta(days=i)) is True)
        if planned:
            out.append(PlannedWeek(monday, planned, per_week.get(monday, 0)))
        monday -= timedelta(days=7)
    out.reverse()
    return out


def week_has_program(spans: Sequence[Span], monday: date) -> bool:
    return any(planned_on(spans, monday + timedelta(days=i)) is not None for i in range(7))


# --- effort ------------------------------------------------------------------------------------


def effort_load(rated: Sequence[tuple[int, float]], sessions: int) -> float | None:
    """A week's effort: the sum of RPE × minutes of its rated sessions. A finished session
    without an answer counts as the week's rated average (so one skipped question does not make
    a week look light). None: no session of the week was rated."""
    if not rated:
        return None
    total = sum(rpe * minutes for rpe, minutes in rated)
    return total * max(sessions, len(rated)) / len(rated)


# (upper bound of the ratio, word, text), checked in order
EFFORT_WORDS: tuple[tuple[float, str, str], ...] = (
    (0.4, "lighter", "much lighter than usual"),
    (0.65, "lighter", "about half as hard as usual"),
    (0.85, "lighter", "about a quarter lighter than usual"),
    (1.15, "normal", "a normal week"),
    (1.375, "harder", "about a quarter harder than usual"),
    (1.75, "harder", "about half again as hard as usual"),
    (2.5, "harder", "about twice as hard as usual"),
    (float("inf"), "harder", "much harder than usual"),
)
EFFORT_FIRST = "the first week with answers: the next ones are compared with it"


@dataclass(frozen=True)
class EffortWord:
    word: str  # lighter | normal | harder | first
    text: str
    ratio: float | None  # the week against the average of the weeks before it


def effort_word(load: float | None, earlier: Sequence[float | None]) -> EffortWord | None:
    """``load`` against the average of the last 4 rated weeks of ``earlier`` (oldest first).
    None: the week has no answer."""
    if load is None:
        return None
    base = [x for x in earlier if x is not None][-AVG_WEEKS:]
    if not base or sum(base) <= 0:
        return EffortWord("first", EFFORT_FIRST, None)
    ratio = load / (sum(base) / len(base))
    for top, word, text in EFFORT_WORDS:
        if ratio < top or (word == "normal" and ratio <= top):
            return EffortWord(word, text, round(ratio, 2))
    raise AssertionError("unreachable")  # pragma: no cover - the last bound is infinite


# --- the level ---------------------------------------------------------------------------------


def level_up_due(experience: str, training_weeks: int, sessions: int) -> str | None:
    """The next level to suggest, or None: only a Beginner, after 12 training weeks (ISO weeks
    with a finished session) and 24 finished sessions."""
    nxt = NEXT_LEVEL.get(experience)
    if nxt is None or training_weeks < LEVEL_UP_WEEKS or sessions < LEVEL_UP_SESSIONS:
        return None
    return nxt
