"""Progression targets, PRs and stalls. Pure functions over set history."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from homehub_fitness.catalog.model import Exercise
from homehub_fitness.engine.units import ceil_to, floor_to

EPLEY_MAX_REPS = 12
TIMED_STEP_S = 5
RESET_FACTOR = 0.9
TREND_UP = 0.01
BREAK_DAYS = 21  # a loaded lift not done for this long starts lighter
BREAK_FACTOR = 0.9


@dataclass(frozen=True)
class SetRec:
    weight_kg: float | None
    reps: int | None
    seconds: int | None
    done: bool = True
    is_warmup: bool = False


@dataclass(frozen=True)
class SessionRec:
    """One finished session of one exercise (oldest first in lists)."""

    day: date
    workout_id: int
    is_deload: bool
    sets: tuple[SetRec, ...]

    @property
    def working(self) -> list[SetRec]:
        return [s for s in self.sets if s.done and not s.is_warmup]


@dataclass(frozen=True)
class Target:
    weight_kg: float | None
    reps: tuple[int, ...]  # per set (seconds for timed exercises)
    suggestion: str | None  # increase | reset | variation | break | None
    text: str | None = None
    last: SessionRec | None = None
    extra: dict[str, str] = field(default_factory=dict)


def e1rm(weight: float | None, reps: int | None) -> float | None:
    """Epley, reps <= 12 only; stored exact."""
    if not weight or not reps or reps > EPLEY_MAX_REPS or weight <= 0:
        return None
    return weight * (1 + reps / 30)


def fmt_kg(x: float) -> str:
    text = f"{x:.2f}".rstrip("0").rstrip(".")
    return text


def main_load(sets: list[SetRec]) -> float | None:
    """The most frequent load; ties -> heavier."""
    loads = [s.weight_kg for s in sets if s.weight_kg is not None]
    if not loads:
        return None
    counts = Counter(loads)
    return max(counts, key=lambda w: (counts[w], w))


def _value(s: SetRec, ex: Exercise) -> int:
    return (s.seconds or 0) if ex.measure == "seconds" else (s.reps or 0)


def session_metric(ex: Exercise, sess: SessionRec) -> float:
    """Best e1RM (reps <= 12, as shown) for loaded lifts; best reps (or seconds) otherwise."""
    work = sess.working
    if ex.load == "external" and ex.measure == "reps":
        vals = [v for s in work if (v := e1rm(s.weight_kg, s.reps)) is not None]
        return max(vals, default=0.0)
    return float(max((_value(s, ex) for s in work), default=0))


def progress_metric(ex: Exercise, sess: SessionRec) -> float:
    """Like session_metric, but Epley without the 12-rep cap: only compared (stalls, trend
    words), never shown, so a 2 x 15 curl that gains weight counts as progress."""
    if ex.load == "external" and ex.measure == "reps":
        vals = [
            s.weight_kg * (1 + s.reps / 30)
            for s in sess.working
            if s.weight_kg and s.weight_kg > 0 and s.reps
        ]
        return max(vals, default=0.0)
    return session_metric(ex, sess)


def lighter(ex: Exercise, w: float, step: float, factor: float = RESET_FACTOR) -> float:
    """About ``factor`` of the effort of ``w`` on the step grid, for resets and deloads.

    Assisted machines get more assistance (rounded up); loaded lifts less weight, but
    never 0 kg (a 2 kg goblet squat stays at 2 kg).
    """
    if ex.load == "assisted":
        return ceil_to(w * (2 - factor), step)
    return max(min(w, step), floor_to(w * factor, step))


def targets(
    ex: Exercise,
    history: list[SessionRec],
    sets_planned: int,
    rep_lo: int,
    rep_hi: int,
    step: float,
    next_fits: bool = False,
    next_name: str | None = None,
    day: date | None = None,
) -> Target:
    """Targets for the sets of ``day`` from finished, non-deload history (oldest first).

    **Break rule** (needs ``day``): a loaded lift last done ``BREAK_DAYS`` or more before
    ``day`` starts 10 % lighter at the low end of the range. It wins over increase, hold and
    reset; bodyweight, timed and assisted exercises are left alone.
    """
    hist = [h for h in history if not h.is_deload and h.working]
    if not hist:
        return Target(None, (rep_lo,) * sets_planned, None)
    last = hist[-1]
    rested = _break_target(ex, history, last, sets_planned, rep_lo, step, day)
    if rested is not None:
        return rested
    work = last.working
    vals = [_value(s, ex) for s in work]

    def per_set(f: Callable[[int], int]) -> tuple[int, ...]:
        out = []
        for k in range(sets_planned):
            base = vals[k] if k < len(vals) else (vals[-1] if vals else rep_lo)
            out.append(f(base))
        return tuple(out)

    if ex.measure == "seconds":
        reps = per_set(lambda v: min(rep_hi, v + TIMED_STEP_S))
        return Target(main_load(work), reps, None, None, last)
    if ex.load == "bodyweight":
        reps = per_set(lambda v: min(rep_hi, v + 1))
        topped = [
            len(h.working) >= sets_planned and all(_value(s, ex) >= rep_hi for s in h.working)
            for h in hist[-2:]
        ]
        if len(topped) == 2 and all(topped) and next_fits and next_name:
            return Target(
                main_load(work), reps, "variation", f"Ready for {next_name.lower()}", last
            )
        return Target(main_load(work), reps, None, None, last)
    w = main_load(work)
    if w is None:
        return Target(None, per_set(lambda v: min(rep_hi, max(v, rep_lo))), None, None, last)
    sign = -1 if ex.load == "assisted" else 1
    if len(work) >= sets_planned and all(v >= rep_hi for v in vals):
        nw = max(0.0, w + sign * step)
        text = f"You hit {rep_hi} on every set last time. {fmt_kg(nw)} kg today."
        return Target(nw, (rep_lo,) * sets_planned, "increase", text, last)
    if len(hist) >= 2:
        prev = hist[-2]
        failed = [
            main_load(h.working) == w and any(_value(s, ex) < rep_lo for s in h.working)
            for h in (prev, last)
        ]
        if all(failed):
            nw = lighter(ex, w, step)
            text = (
                f"Two hard sessions at {fmt_kg(w)} kg. Reset to {fmt_kg(nw)} kg and build back up."
            )
            return Target(nw, (rep_lo,) * sets_planned, "reset", text, last)
    return Target(w, per_set(lambda v: min(rep_hi, v)), None, None, last)


def _break_target(
    ex: Exercise,
    history: list[SessionRec],
    last: SessionRec,
    sets_planned: int,
    rep_lo: int,
    step: float,
    day: date | None,
) -> Target | None:
    """The target after a break, or None when the rule does not apply. A lighter-week session
    counts as "done" (it is training), though targets never build on it."""
    if day is None or ex.load != "external" or ex.measure != "reps":
        return None
    w = main_load(last.working)
    if w is None:
        return None
    done = max(h.day for h in history if h.working)
    away = (day - done).days
    if away < BREAK_DAYS:
        return None
    nw = lighter(ex, w, step, BREAK_FACTOR)
    how = "10% lighter today" if nw < w else "the low end of the range today"
    text = f"Back after {away // 7} weeks: {how}, then build back up."
    return Target(nw, (rep_lo,) * sets_planned, "break", text, last)


@dataclass(frozen=True)
class Records:
    best_e1rm: tuple[float, SetRec, date] | None
    heaviest: tuple[float, SetRec, date] | None
    most_reps: tuple[int, SetRec, date] | None


def records(history: list[SessionRec], load: str = "external") -> Records:
    """Best e1RM, heaviest set and most reps. Assisted kg is help, so it sets no e1RM or
    heaviest record (more help is not stronger)."""
    best: tuple[float, SetRec, date] | None = None
    heavy: tuple[float, SetRec, date] | None = None
    reps: tuple[int, SetRec, date] | None = None
    for h in history:
        if h.is_deload:
            continue
        for s in h.working:
            if load == "assisted":
                if s.reps is not None and (reps is None or s.reps > reps[0]):
                    reps = (s.reps, s, h.day)
                continue
            v = e1rm(s.weight_kg, s.reps)
            if v is not None and (best is None or v > best[0]):
                best = (v, s, h.day)
            if s.weight_kg is not None and (heavy is None or s.weight_kg > heavy[0]):
                heavy = (s.weight_kg, s, h.day)
            if s.reps is not None and (reps is None or s.reps > reps[0]):
                reps = (s.reps, s, h.day)
    return Records(best, heavy, reps)


def set_prs(earlier: list[SessionRec], s: SetRec, load: str = "external") -> list[str]:
    """PR kinds a done working set sets against every earlier finished, non-deload set.

    No PRs before there is any history (the first session is a baseline, not a record).
    Assisted kg is help: only "most reps at this assistance" counts.
    """
    prior = [x for h in earlier if not h.is_deload for x in h.working]
    if not prior or not s.done or s.is_warmup:
        return []
    if load == "assisted":
        same = [x.reps or 0 for x in prior if x.weight_kg == s.weight_kg]
        return ["reps"] if same and (s.reps or 0) > max(same) else []
    kinds = []
    v = e1rm(s.weight_kg, s.reps)
    best = max((e for x in prior if (e := e1rm(x.weight_kg, x.reps)) is not None), default=None)
    if v is not None and best is not None and v > best + 1e-9:
        kinds.append("e1rm")
    if s.weight_kg is not None:
        heaviest = max((x.weight_kg for x in prior if x.weight_kg is not None), default=None)
        if heaviest is not None and s.weight_kg > heaviest + 1e-9:
            kinds.append("weight")
        same = [x.reps or 0 for x in prior if x.weight_kg == s.weight_kg]
        if same and (s.reps or 0) > max(same):
            kinds.append("reps")
    return kinds


def is_stalled(ex: Exercise, history: list[SessionRec]) -> bool:
    """>= 4 sessions and the best of the last 3 is not above the best before them."""
    hist = [h for h in history if not h.is_deload and h.working]
    if len(hist) < 4:
        return False
    recent = max(progress_metric(ex, h) for h in hist[-3:])
    before = max(progress_metric(ex, h) for h in hist[:-3])
    return recent <= before + 1e-9


def trend_word(ex: Exercise, history: list[SessionRec]) -> str:
    hist = [h for h in history if not h.is_deload and h.working]
    if len(hist) < 4:
        return "new"
    if is_stalled(ex, hist):
        return "stalled"
    recent = max(progress_metric(ex, h) for h in hist[-3:])
    before = max(progress_metric(ex, h) for h in hist[-6:-3])
    return "up" if before > 0 and recent >= before * (1 + TREND_UP) else "steady"


def sets_text(sets: list[SetRec], measure: str) -> str:
    """ "80 × 8, 8, 8" (most frequent load), "BW × 12, 10", "45 s, 40 s"."""
    if not sets:
        return ""
    if measure == "seconds":
        return ", ".join(f"{s.seconds or 0} s" for s in sets)
    w = main_load(sets)
    head = fmt_kg(w) if w is not None else "BW"
    return f"{head} × " + ", ".join(str(s.reps or 0) for s in sets)
