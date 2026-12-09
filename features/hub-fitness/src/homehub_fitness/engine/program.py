"""Program generator: template, exercise picks, sets, session length.

Pure: catalog and profile answers in, a :class:`ProgramPlan` out. No DB, no clock.
"""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from homehub_fitness.catalog.model import EQUIPMENT, LEVELS, Catalog, Exercise, SlotTemplate

LEVEL_OF = {"new": 0, "some": 1, "experienced": 2}
PROFILE_EQUIPMENT = {
    "dumbbells": ("dumbbell",),
    "bench": ("bench",),
    "pullup-bar": ("pullup-bar",),
    "bands": ("band",),
    "bodyweight": (),
}
SECONDS_DEFAULT = (30, 60)
REPS_DEFAULT = (10, 15)
SWAP_HOPS = 5  # a chain of remembered swaps is followed this far
SAME_MAX, MUSCLE_MAX = 5, 3  # swap options offered: same movement, then same muscle
TIER_SAME, TIER_MUSCLE = "same", "muscle"


def available_equipment(profile_equipment: tuple[str, ...] | list[str]) -> set[str]:
    """Profile chips -> catalog equipment. "gym" means everything; "none" is always there."""
    if "gym" in profile_equipment:
        return set(EQUIPMENT)
    have = {"none"}
    for chip in profile_equipment:
        have.update(PROFILE_EQUIPMENT.get(chip, ()))
    return have


def fits(ex: Exercise, have: set[str]) -> bool:
    return not ex.retired and set(ex.equipment) <= have


@dataclass(frozen=True)
class PlannedSlot:
    order: int
    pattern: str  # the template's pattern
    used_pattern: str  # differs when a substitute was used
    exercise_id: str
    priority: int
    sets: int
    rep_lo: int
    rep_hi: int
    rest_s: int


@dataclass(frozen=True)
class PlannedDay:
    day_index: int
    name: str
    weekday: int
    slots: tuple[PlannedSlot, ...]


@dataclass(frozen=True)
class ProgramWarning:
    code: str  # substitute | dropped | swap_ignored
    day_index: int
    order: int
    text: str


@dataclass(frozen=True)
class ProgramPlan:
    template: str
    days_per_week: int
    lifting_weekdays: tuple[int, ...]
    optional_cardio_weekdays: tuple[int, ...]
    days: tuple[PlannedDay, ...]
    warnings: tuple[ProgramWarning, ...] = field(default=())


def est_minutes(slots: list[tuple[int, int]]) -> float:
    """``slots`` = [(sets, rest_s)]: 6 + sum sets*(0.75 + rest/60) + 1 per exercise."""
    return 6 + sum(s * (0.75 + r / 60) + 1 for s, r in slots)


def round_minutes(minutes: float) -> int:
    """Estimates are shown rounded to 5 min (49.5 -> 50)."""
    return int(5 * int(minutes / 5 + 0.5))


def eligible(c: Catalog, pattern: str, have: set[str], max_level: int) -> list[Exercise]:
    return sorted(
        (
            x
            for x in c.exercises.values()
            if x.pattern == pattern and fits(x, have) and LEVELS.index(x.level) <= max_level
        ),
        key=lambda x: (x.rank, x.id),
    )


def _slot_reps(slot: SlotTemplate, ex: Exercise) -> tuple[int, int]:
    if ex.measure == slot.measure:
        return slot.reps
    return measure_range(ex.measure)


def measure_range(measure: str) -> tuple[int, int]:
    """The range a slot takes when its exercise does not share the slot's measure: also the
    rule for a swap between a timed and a counted exercise."""
    return SECONDS_DEFAULT if measure == "seconds" else REPS_DEFAULT


def lifting_days(days_per_week: int, experience: str, cap_new: int = 4) -> int:
    return min(days_per_week, cap_new) if experience == "new" else days_per_week


def swap_end(c: Catalog, exercise_id: str, swaps: Mapping[str, str], have: set[str]) -> str | None:
    """Where a swapped-away exercise leads: the end of its chain (at most ``SWAP_HOPS``), if
    that exercise exists, is not retired and fits the equipment. None: a cycle, a missing id,
    a chain that is too long or a misfit."""
    seen = {exercise_id}
    cur = exercise_id
    for _ in range(SWAP_HOPS):
        cur = swaps[cur]
        if cur in seen:
            return None
        if cur not in swaps:
            end = c.exercises.get(cur)
            return cur if end is not None and fits(end, have) else None
        seen.add(cur)
    return None


def apply_swaps(
    pool: list[Exercise], swaps: Mapping[str, str], c: Catalog, have: set[str]
) -> list[Exercise]:
    """``pool`` with every swapped-away exercise replaced **in place** by what the member does
    instead. Duplicates stay, so the list keeps its length and no other
    pick moves; an entry whose swap leads nowhere is dropped."""
    out: list[Exercise] = []
    for ex in pool:
        if ex.id not in swaps:
            out.append(ex)
            continue
        end = swap_end(c, ex.id, swaps, have)
        if end is not None:
            out.append(c.exercises[end])
    return out


def generate_program(
    c: Catalog,
    days_per_week: int,
    weekdays: list[int],
    equipment: tuple[str, ...] | list[str],
    experience: str,
    session_min: int,
    swaps: Mapping[str, str] | None = None,
) -> ProgramPlan:
    """``swaps``: the member's remembered swaps (exercise -> what they do instead). With none
    the output is what it always was (``tests/engine/test_program_golden.py``)."""
    have = available_equipment(equipment)
    swaps = swaps or {}
    level = LEVEL_OF[experience]
    n_lift = lifting_days(days_per_week, experience, c.programs.max_lifting_days_new)
    wds = sorted(weekdays)[:days_per_week]
    lift_wds, cardio_wds = wds[:n_lift], wds[n_lift:]
    template = c.programs.templates[c.programs.by_days[n_lift]]
    sets_by_priority = c.programs.sets[experience]
    used_count: dict[str, int] = defaultdict(int)
    warnings: list[ProgramWarning] = []
    # Picks go in priority order (all P1 slots of the program first, then P2, then P3), so the
    # k-th occurrence of a pattern gets the k-th eligible exercise and main lifts get the
    # top-ranked ones (Upper B's h-push P1 = the second-ranked, Lower A's squat P3 = the next).
    order = sorted(
        ((slot.priority, di, si) for di, day in enumerate(template.days)
         for si, slot in enumerate(day.slots)),
    )  # fmt: skip
    in_day: dict[int, set[str]] = defaultdict(set)
    chosen: dict[tuple[int, int], tuple[Exercise, str]] = {}
    for _, di, si in order:
        slot = template.days[di].slots[si]
        ex, used_pattern = _pick(c, slot.pattern, have, level, used_count, in_day[di], swaps)
        if ex is None:
            warnings.append(ProgramWarning("dropped", di, si, f"No exercise for {slot.pattern}"))
            continue
        if ex.id in swaps:  # only a fallback of _pick returns a swapped-away exercise
            text = f"Your swap for {ex.name_en.lower()} does not fit this program, so it stays."
            warnings.append(ProgramWarning("swap_ignored", di, si, text))
        if used_pattern != slot.pattern:
            text = c.programs.substitute_texts.get(slot.pattern, "")
            warnings.append(ProgramWarning("substitute", di, si, text))
        in_day[di].add(ex.id)
        chosen[(di, si)] = (ex, used_pattern)
    days: list[PlannedDay] = []
    for di, day in enumerate(template.days):
        picked: list[PlannedSlot] = []
        for si, slot in enumerate(day.slots):
            if (di, si) not in chosen:
                continue
            ex, used_pattern = chosen[(di, si)]
            lo, hi = _slot_reps(slot, ex)
            picked.append(
                PlannedSlot(
                    order=len(picked),
                    pattern=slot.pattern,
                    used_pattern=used_pattern,
                    exercise_id=ex.id,
                    priority=slot.priority,
                    sets=sets_by_priority[slot.priority],
                    rep_lo=lo,
                    rep_hi=hi,
                    rest_s=slot.rest_s,
                )
            )
        picked = trim_to_session(picked, session_min)
        weekday = lift_wds[di] if di < len(lift_wds) else lift_wds[di % len(lift_wds)]
        days.append(PlannedDay(di, day.name, weekday, tuple(picked)))
    return ProgramPlan(
        template=template.id,
        days_per_week=days_per_week,
        lifting_weekdays=tuple(lift_wds),
        optional_cardio_weekdays=tuple(cardio_wds),
        days=tuple(days),
        warnings=tuple(warnings),
    )


def _pick(
    c: Catalog,
    pattern: str,
    have: set[str],
    level: int,
    used_count: dict[str, int],
    in_day: set[str],
    swaps: Mapping[str, str],
) -> tuple[Exercise | None, str]:
    """The exercise for one slot. A swap never costs a slot: when the swapped lists leave it
    empty (what the member does instead is in that day already), the plain lists fill it, and
    the caller warns ``swap_ignored`` for the swapped-away exercise that came back."""
    found = _search(c, pattern, have, level, used_count, in_day, swaps)
    if found[0] is None and swaps:
        found = _search(c, pattern, have, level, used_count, in_day, {})
    return found


def _search(
    c: Catalog,
    pattern: str,
    have: set[str],
    level: int,
    used_count: dict[str, int],
    in_day: set[str],
    swaps: Mapping[str, str],
) -> tuple[Exercise | None, str]:
    patterns = [pattern]
    if pattern in c.programs.substitutes:
        patterns.append(c.programs.substitutes[pattern])
    for p in patterns:
        for lvl in (level, min(level + 1, len(LEVELS) - 1)):
            pool = eligible(c, p, have, lvl)
            if not pool:
                continue
            if swaps:
                # Rewritten in place, never filtered first: the k-th pick of a pattern stays
                # the k-th entry. If every entry's swap leads nowhere, the swaps are ignored
                # for this list (the caller warns ``swap_ignored``).
                pool = apply_swaps(pool, swaps, c, have) or pool
            k = used_count[p]
            for step in range(len(pool)):
                ex = pool[(k + step) % len(pool)]
                if ex.id not in in_day:
                    used_count[p] += 1
                    return ex, p
            # every eligible exercise at this level is already in the day: try one level up
    return None, pattern


def trim_to_session(slots: list[PlannedSlot], session_min: int) -> list[PlannedSlot]:
    """Drop P3 slots from the end, then P2 sets -1 (min 2), then P1 sets -1 (min 2)."""
    out = list(slots)

    def est() -> float:
        return est_minutes([(s.sets, s.rest_s) for s in out])

    while est() > session_min:
        p3 = [i for i, s in enumerate(out) if s.priority == 3]
        if p3:
            out.pop(p3[-1])
            continue
        changed = False
        for prio in (2, 1):
            for i in range(len(out) - 1, -1, -1):
                s = out[i]
                if s.priority == prio and s.sets > 2:
                    out[i] = _with_sets(s, s.sets - 1)
                    changed = True
                    break
            if changed:
                break
        if not changed:
            break
    return [_with_order(s, i) for i, s in enumerate(out)]


def _with_sets(s: PlannedSlot, sets: int) -> PlannedSlot:
    return PlannedSlot(
        s.order, s.pattern, s.used_pattern, s.exercise_id, s.priority, sets, s.rep_lo, s.rep_hi,
        s.rest_s,
    )  # fmt: skip


def _with_order(s: PlannedSlot, order: int) -> PlannedSlot:
    return PlannedSlot(
        order, s.pattern, s.used_pattern, s.exercise_id, s.priority, s.sets, s.rep_lo, s.rep_hi,
        s.rest_s,
    )  # fmt: skip


def scheduled_day_index(n_template_days: int, lifting_weekdays: list[int], d: date) -> int | None:
    """Which program day falls on ``d`` (None = no lifting that day).

    Weekdays map to program days in order. With more weekdays than template days (3 days on the
    A/B full-body template) the days rotate: odd ISO weeks A, B, A; even weeks B, A, B.
    """
    wds = sorted(lifting_weekdays)
    wd = d.isoweekday()
    if wd not in wds or n_template_days == 0:
        return None
    k = wds.index(wd)
    if len(wds) <= n_template_days:
        return k
    offset = 0 if d.isocalendar().week % 2 == 1 else 1
    return (k + offset) % n_template_days


def main_group(c: Catalog, ex: Exercise) -> str | None:
    """The tracked group of the exercise's first primary muscle (None: cardio, mobility)."""
    if not ex.primary_muscles:
        return None
    return c.muscles.map.get(ex.primary_muscles[0])


def swap_options(
    c: Catalog,
    exercise_id: str,
    equipment: tuple[str, ...] | list[str],
    experience: str,
    in_day: set[str],
    swaps: Mapping[str, str] | None = None,
    same_max: int | None = SAME_MAX,
    muscle_max: int | None = MUSCLE_MAX,
) -> list[tuple[Exercise, str]]:
    """What a member may do instead of ``exercise_id``, best first.

    Tier ``same``: the same movement (:func:`exercise_alternatives`). Tier ``muscle``: another
    movement with the same main muscle group and the same type, by (rank, id). Both fit the
    equipment and the level and leave out what is in the day already and what the member
    swapped away (the keys of ``swaps``). ``same_max`` and ``muscle_max`` cap what is offered;
    None lifts a cap (the rule itself: what a swap may be).
    """
    ex = c.exercises[exercise_id]
    away = set(swaps or ())
    movement = exercise_alternatives(c, exercise_id, equipment, experience, in_day)
    same = [x for x in movement if x.id not in away]
    out = [(x, TIER_SAME) for x in same[:same_max]]
    group = main_group(c, ex)
    if group is None:
        return out
    have = available_equipment(equipment)
    max_level = LEVEL_OF[experience]
    skip = {ex.id} | {x.id for x in movement} | in_day | away
    muscle = sorted(
        (
            x
            for x in c.exercises.values()
            if x.id not in skip
            and x.type == ex.type
            and main_group(c, x) == group
            and fits(x, have)
            and LEVELS.index(x.level) <= max_level
        ),
        key=lambda x: (x.rank, x.id),
    )
    return out + [(x, TIER_MUSCLE) for x in muscle[:muscle_max]]


def exercise_alternatives(
    c: Catalog,
    exercise_id: str,
    equipment: tuple[str, ...] | list[str],
    experience: str,
    in_session: set[str],
) -> list[Exercise]:
    """Swap candidates: same pattern (or its substitute), fits equipment and level, not in the
    session. The exercise's own ``alternatives`` first (in order), then by (rank, id)."""
    ex = c.exercises[exercise_id]
    have = available_equipment(equipment)
    max_level = LEVEL_OF[experience]
    patterns = {ex.pattern}
    if ex.pattern in c.programs.substitutes:
        patterns.add(c.programs.substitutes[ex.pattern])
    pool = [
        x
        for x in c.exercises.values()
        if x.pattern in patterns
        and fits(x, have)
        and LEVELS.index(x.level) <= max_level
        and x.id != ex.id
        and x.id not in in_session
    ]
    own = [a for a in ex.alternatives if any(x.id == a for x in pool)]
    rest = sorted((x for x in pool if x.id not in own), key=lambda x: (x.rank, x.id))
    return [c.exercises[a] for a in own] + rest
