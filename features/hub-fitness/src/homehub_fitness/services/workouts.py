"""Programs, sessions, sets, swaps, finish, exercise history and prefs."""

import math
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from homehub_fitness.catalog.model import Catalog, Exercise
from homehub_fitness.engine import program as prog
from homehub_fitness.engine import progression as pg
from homehub_fitness.engine.units import iso_week, parse_week
from homehub_fitness.models import (
    ExercisePrefs,
    ExerciseSwap,
    Profile,
    Program,
    ProgramDay,
    ProgramSlot,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.schemas import (
    ExercisePrefsIn,
    SetIn,
    SlotPatchIn,
    SwapIn,
    WorkoutIn,
)
from homehub_fitness.services import devices, members
from homehub_fitness.services.common import (
    WEEKDAY_SHORT,
    Ctx,
    fail,
    iso,
    level_word,
    not_found,
    num,
)

PROGRAM_VERSION = "program-1"
AUTO_CLOSE = timedelta(hours=12)
DELOAD_DAYS = 7
DELOAD_WEEKS = 6
CARDIO_NAME = "Walk or cycle 30–45 min"
RPE_MIN, RPE_MAX = 1, 10  # "how hard was it?" (session RPE)
# client ids of the bot's sets and sessions (the bot's logging)
BOT_NS = uuid.UUID("1d6f1b1e-5a43-5d0e-9a51-6c0f6b7e2a10")


def bot_session_id(member_id: int, day: date) -> str:
    """The client id of the session the bot logs a member's lifts of ``day`` into. A session
    with it was opened by a Telegram message, so it has no real start time (its
    minutes are read from the plan instead)."""
    return str(uuid.uuid5(BOT_NS, f"tg:w:{member_id}:{day.isoformat()}"))


# --- program -----------------------------------------------------------------------------------


def active_program(ctx: Ctx) -> Program | None:
    return ctx.db.scalar(
        select(Program)
        .where(Program.user_id == ctx.user_id, Program.is_active)
        .order_by(Program.id.desc())
        .limit(1)
    )


def program_days(ctx: Ctx, program: Program) -> list[ProgramDay]:
    return list(
        ctx.db.scalars(
            select(ProgramDay)
            .where(ProgramDay.program_id == program.id)
            .order_by(ProgramDay.day_index)
        ).all()
    )


def day_slots(ctx: Ctx, day: ProgramDay) -> list[ProgramSlot]:
    return list(
        ctx.db.scalars(
            select(ProgramSlot)
            .where(ProgramSlot.program_day_id == day.id)
            .order_by(ProgramSlot.order)
        ).all()
    )


def lifting_weekdays(ctx: Ctx, program: Program) -> list[int]:
    n = prog.lifting_days(
        program.days_per_week, program.experience, ctx.catalog.programs.max_lifting_days_new
    )
    return sorted(program.weekdays)[:n]


def cardio_weekdays(ctx: Ctx, program: Program) -> list[int]:
    return sorted(program.weekdays)[len(lifting_weekdays(ctx, program)) :]


def create_program(ctx: Ctx, profile: Profile, starts_on: date) -> Program:
    old = active_program(ctx)
    if old is not None:
        old.is_active = False
        old.ended_on = max(old.starts_on, starts_on - timedelta(days=1))
    plan = prog.generate_program(
        ctx.catalog,
        profile.training_days,
        list(profile.training_weekdays),
        list(profile.equipment),
        profile.experience,
        profile.session_min,
        swaps=load_swaps(ctx),
    )
    program = Program(
        user_id=ctx.user_id,
        template=plan.template,
        days_per_week=profile.training_days,
        weekdays=sorted(profile.training_weekdays),
        equipment=list(profile.equipment),
        experience=profile.experience,
        starts_on=starts_on,
        is_active=True,
        generator_version=PROGRAM_VERSION,
        created_at=ctx.now(),
    )
    ctx.db.add(program)
    ctx.db.flush()
    for d in plan.days:
        day = ProgramDay(
            program_id=program.id, day_index=d.day_index, name=d.name, weekday=d.weekday
        )
        ctx.db.add(day)
        ctx.db.flush()
        for s in d.slots:
            ctx.db.add(
                ProgramSlot(
                    program_day_id=day.id,
                    order=s.order,
                    pattern=s.pattern,
                    exercise_id=s.exercise_id,
                    priority=s.priority,
                    sets=s.sets,
                    rep_lo=s.rep_lo,
                    rep_hi=s.rep_hi,
                    rest_s=s.rest_s,
                )
            )
    ctx.db.flush()
    return program


def training_weeks(ctx: Ctx, program: Program, since: date | None = None) -> int:
    start = since or program.starts_on
    rows = ctx.db.scalars(
        select(Workout.date).where(
            Workout.user_id == ctx.user_id,
            Workout.status == "finished",
            Workout.kind == "strength",
            Workout.date >= start,
        )
    ).all()
    return len({iso_week(d) for d in rows})


def program_out(ctx: Ctx, program: Program) -> dict[str, Any]:
    c = ctx.catalog
    days = []
    warnings = []
    swaps = load_swaps(ctx) if program.is_active else {}
    chosen = set(swaps.values())  # there by the member's own swap: not a substitute to explain
    for d in program_days(ctx, program):
        slots = []
        for s in day_slots(ctx, d):
            ex = c.exercises.get(s.exercise_id)
            if (
                ex is not None
                and ex.pattern != s.pattern
                and s.pattern in c.programs.substitutes
                and ex.id not in chosen
            ):
                warnings.append(
                    {
                        "code": "substitute",
                        "slot_id": s.id,
                        "text": c.programs.substitute_texts.get(s.pattern, ""),
                    }
                )
            if ex is not None and ex.id in swaps:
                # A slot the swap kept (its day has the new exercise already), one the editor
                # left alone, or a swap the generator could not follow.
                new = c.exercises.get(swaps[ex.id])
                instead = new.name_en.lower() if new is not None else swaps[ex.id]
                text = f"{ex.name_en} is still in {d.name}, though you swapped it for {instead}."
                warnings.append({"code": "swap_ignored", "slot_id": s.id, "text": text})
            slots.append(
                {
                    "id": s.id,
                    "order": s.order,
                    "pattern": s.pattern,
                    "priority": s.priority,
                    "exercise_id": s.exercise_id,
                    "name_en": ex.name_en if ex else s.exercise_id,
                    "sets": s.sets,
                    "rep_lo": s.rep_lo,
                    "rep_hi": s.rep_hi,
                    "rest_s": s.rest_s,
                }
            )
        days.append(
            {
                "id": d.id,
                "day_index": d.day_index,
                "name": d.name,
                "weekday": d.weekday,
                "est_min": prog.round_minutes(
                    prog.est_minutes([(s["sets"], s["rest_s"]) for s in slots])  # type: ignore[misc]
                ),
                "slots": slots,
            }
        )
    unique: list[dict[str, Any]] = []
    for w in warnings:
        if all(u["text"] != w["text"] for u in unique):
            unique.append(w)
    return {
        "program": {
            "id": program.id,
            "template": program.template,
            "name": c.programs.templates[program.template].name
            if program.template in c.programs.templates
            else program.template,
            "days_per_week": program.days_per_week,
            "equipment": program.equipment,
            "experience": program.experience,
            "experience_label": level_word(program.experience),
            "starts_on": program.starts_on.isoformat(),
            "last_deload_on": iso(program.last_deload_on),
            "training_weeks": training_weeks(ctx, program),
            "days": days,
            "optional_cardio_weekdays": cardio_weekdays(ctx, program),
        },
        "warnings": unique,
    }


def get_program(ctx: Ctx) -> dict[str, Any]:
    program = active_program(ctx)
    if program is None:
        return {"program": None, "warnings": []}
    return program_out(ctx, program)


def next_monday(d: date) -> date:
    return d + timedelta(days=7 - d.weekday())


def regenerate_program(ctx: Ctx, profile: Profile, starts_on: date | None) -> dict[str, Any]:
    program = create_program(ctx, profile, starts_on or next_monday(ctx.today))
    ctx.db.commit()
    return program_out(ctx, program)["program"]  # type: ignore[no-any-return]


def undo_program(ctx: Ctx, program_id: int, previous_id: int) -> dict[str, Any]:
    """Take a new program back (the bot's Undo): the previous one is active again, the new one
    stays as an ended row (nothing is deleted). 409 ``program_changed`` when the new one is no
    longer the active program."""
    new = ctx.db.get(Program, program_id)
    old = ctx.db.get(Program, previous_id)
    if new is None or old is None or new.user_id != ctx.user_id or old.user_id != ctx.user_id:
        not_found("program")
    current = active_program(ctx)
    if current is None or current.id != new.id:
        fail(409, "program_changed", "The program changed since")
    new.is_active = False
    new.ended_on = new.starts_on
    old.is_active = True
    old.ended_on = None
    ctx.db.commit()
    return program_out(ctx, old)["program"]  # type: ignore[no-any-return]


def check_exercise(ctx: Ctx, exercise_id: str) -> Exercise:
    ex = ctx.catalog.exercises.get(exercise_id)
    if ex is None or ex.retired:
        fail(400, "unknown_exercise", f"Unknown exercise {exercise_id}")
    return ex


def fits_profile(ex: Exercise, equipment: list[str]) -> bool:
    return prog.fits(ex, prog.available_equipment(equipment))


def own_slot(ctx: Ctx, slot_id: int) -> tuple[Program, ProgramSlot, ProgramDay]:
    """A slot of the member's active program; 404 for any other (an earlier program too)."""
    program = active_program(ctx)
    slot = ctx.db.get(ProgramSlot, slot_id)
    day = ctx.db.get(ProgramDay, slot.program_day_id) if slot is not None else None
    if program is None or slot is None or day is None or day.program_id != program.id:
        not_found("program slot")
    return program, slot, day


def patch_slot(ctx: Ctx, profile: Profile, slot_id: int, body: SlotPatchIn) -> dict[str, Any]:
    """The program editor: this one slot, any exercise that fits the equipment. A like-for-like
    change (one of the slot's swap options) is a preference and is remembered like a swap; a
    free edit to another movement is not."""
    program, slot, day = own_slot(ctx, slot_id)
    if body.exercise_id is not None:
        ex = check_exercise(ctx, body.exercise_id)
        if not fits_profile(ex, program.equipment):
            fail(400, "not_allowed", "This exercise needs equipment you don't have")
        old_id = slot.exercise_id
        if ex.id != old_id:
            alike = _may_swap(ctx, program, old_id, ex.id, _in_day(ctx, day, old_id))
            slot.exercise_id = ex.id
            _fix_range(slot, ctx.catalog.exercises.get(old_id), ex)
            remember_swap(ctx, old_id, ex.id, alike=alike)
    for name in ("sets", "rep_lo", "rep_hi", "rest_s"):
        value = getattr(body, name)
        if value is not None:
            setattr(slot, name, value)
    if slot.rep_lo > slot.rep_hi:
        fail(422, "bad_reps", "rep_lo must be <= rep_hi")
    ctx.db.commit()
    return program_out(ctx, program)["program"]  # type: ignore[no-any-return]


# --- swaps the program remembers -----------------------------------------
#
# "From now on" changes every slot of the active program that holds the exercise and writes a
# row in ``fitness_exercise_swaps``; ``create_program`` hands those rows to the generator, so a
# new program keeps the choice. Logged sets, weights, finished sessions and earlier programs
# are never touched. The options come from the program's own equipment and level, not the
# profile's: a level change without a new program does not widen them.


def load_swaps(ctx: Ctx) -> dict[str, str]:
    """The member's remembered swaps: exercise -> what they do instead."""
    rows = ctx.db.execute(
        select(ExerciseSwap.exercise_id, ExerciseSwap.replacement_id)
        .where(ExerciseSwap.user_id == ctx.user_id)
        .order_by(ExerciseSwap.exercise_id)
    )
    return {old: new for old, new in rows}


def _swap_row(ctx: Ctx, exercise_id: str) -> ExerciseSwap | None:
    return ctx.db.get(ExerciseSwap, (ctx.user_id, exercise_id))


def remember_swap(ctx: Ctx, old_id: str, new_id: str, alike: bool = True) -> dict[str, Any]:
    """The swap rows after the member took ``new_id`` in place of ``old_id``. Flushes.

    The row that swapped ``new_id`` away goes (the member wants it again). For a like-for-like
    change (``alike``): ``old -> new`` is written and rows that led to ``old`` now lead to
    ``new``, so chains stay one step long (A→B then B→C gives A→C). Returns what changed, for
    :func:`undo_swap`.
    """
    out: dict[str, Any] = {"deleted": None, "before": None, "wrote": False, "repointed": []}
    if old_id == new_id:
        return out
    back = _swap_row(ctx, new_id)
    if back is not None:
        out["deleted"] = [back.replacement_id, back.created_at.isoformat()]
        ctx.db.delete(back)
        ctx.db.flush()
    if not alike:
        return out
    row = _swap_row(ctx, old_id)
    if row is None:
        ctx.db.add(
            ExerciseSwap(
                user_id=ctx.user_id, exercise_id=old_id, replacement_id=new_id, created_at=ctx.now()
            )
        )
    else:
        out["before"] = [row.replacement_id, row.created_at.isoformat()]
        row.replacement_id, row.created_at = new_id, ctx.now()
    out["wrote"] = True
    led_here = ctx.db.scalars(
        select(ExerciseSwap)
        .where(ExerciseSwap.user_id == ctx.user_id, ExerciseSwap.replacement_id == old_id)
        .order_by(ExerciseSwap.exercise_id)
    ).all()
    for r in led_here:
        r.replacement_id = new_id
        out["repointed"].append(r.exercise_id)
    ctx.db.flush()
    return out


def _fix_range(holder: ProgramSlot | WorkoutExercise, old: Exercise | None, new: Exercise) -> None:
    """A swap between a timed and a counted exercise takes the new measure's default range
    (plank 30–60 s → dead bug 10–15 reps, not "30–60 reps"). Sets, rest and priority stay."""
    if old is not None and old.measure != new.measure:
        holder.rep_lo, holder.rep_hi = prog.measure_range(new.measure)


def _in_day(ctx: Ctx, day: ProgramDay, but: str) -> set[str]:
    return {s.exercise_id for s in day_slots(ctx, day)} - {but}


def _options(
    c: Catalog,
    exercise_id: str,
    equipment: list[str],
    experience: str,
    taken: set[str],
    swaps: dict[str, str] | None,
    offered: bool = True,
) -> list[tuple[Exercise, str]]:
    if exercise_id not in c.exercises:
        return []
    if offered:
        return prog.swap_options(c, exercise_id, equipment, experience, taken, swaps)
    return prog.swap_options(c, exercise_id, equipment, experience, taken, None, None, None)


def _may_swap(ctx: Ctx, program: Program, old_id: str, new_id: str, taken: set[str]) -> bool:
    """Is ``new_id`` like-for-like for ``old_id`` in this program: the same movement or the same
    main muscle, fitting its equipment and level? The rule behind the offered options, without
    their caps, and without hiding what was swapped away (asked for by name, it is wanted)."""
    options = _options(
        ctx.catalog, old_id, program.equipment, program.experience, taken, None, offered=False
    )
    return any(x.id == new_id for x, _ in options)


def _last_sets(ctx: Ctx, ex: Exercise) -> str | None:
    hist = [h for h in history(ctx, ex.id) if h.working]
    return pg.sets_text(hist[-1].working, ex.measure) if hist else None


def _option_items(ctx: Ctx, options: list[tuple[Exercise, str]]) -> list[dict[str, Any]]:
    return [
        {
            "exercise_id": x.id,
            "name_en": x.name_en,
            "equipment": list(x.equipment),
            "tier": tier,
            "last": _last_sets(ctx, x),
        }
        for x, tier in options
    ]


def slot_options(ctx: Ctx, slot_id: int) -> list[tuple[Exercise, str]]:
    """What is offered instead of this slot's exercise: same movement, then same muscle."""
    program, slot, day = own_slot(ctx, slot_id)
    taken = _in_day(ctx, day, slot.exercise_id)
    return _options(
        ctx.catalog, slot.exercise_id, program.equipment, program.experience, taken, load_swaps(ctx)
    )


def slot_alternatives(ctx: Ctx, slot_id: int) -> dict[str, Any]:
    program, slot, day = own_slot(ctx, slot_id)
    c = ctx.catalog
    swaps = load_swaps(ctx)
    taken = _in_day(ctx, day, slot.exercise_id)
    args = (c, slot.exercise_id, program.equipment, program.experience, taken)
    hidden = [x for x, _ in _options(*args, None, offered=False) if x.id in swaps]
    return {
        "items": _option_items(ctx, _options(*args, swaps)),
        "swapped_away": [{"exercise_id": x.id, "name_en": x.name_en} for x in hidden],
    }


def _swap_in_program(
    ctx: Ctx, program: Program | None, old_id: str, new: Exercise
) -> dict[str, Any]:
    """Every slot of ``program`` that holds ``old_id`` gets ``new``, except in a day that has
    ``new`` already (that slot stays and is reported), then the swap row. Flushes."""
    old = ctx.catalog.exercises.get(old_id)
    changed: list[list[int]] = []
    kept: list[int] = []
    for day in program_days(ctx, program) if program is not None else ():
        slots = day_slots(ctx, day)
        has_new = any(s.exercise_id == new.id for s in slots)
        for s in slots:
            if s.exercise_id != old_id:
                continue
            if has_new:
                kept.append(s.id)
                continue
            changed.append([s.id, s.rep_lo, s.rep_hi])
            s.exercise_id = new.id
            _fix_range(s, old, new)
            has_new = True
    rows = remember_swap(ctx, old_id, new.id)
    members.audit(ctx.db, "swap", ctx.now(), actor_id=ctx.user_id, subject_id=ctx.user_id)
    return {
        "from": old_id,
        "to": new.id,
        "slots_changed": [slot_id for slot_id, _, _ in changed],
        "slots_kept": kept,
        "snapshot": {
            "program_id": program.id if program is not None else None,
            "from": old_id,
            "to": new.id,
            "slots": changed,
            "kept": kept,
            "rows": rows,
        },
    }


def swap_slot(ctx: Ctx, profile: Profile, slot_id: int, exercise_id: str) -> dict[str, Any]:
    """Swap "from now on", starting from one slot of the active program. 404 for a slot of
    another program, 400 ``not_allowed`` outside the like-for-like rule. ``snapshot`` is what
    :func:`undo_swap` needs. (``profile``: the caller's proof that setup is done; the options
    follow the program.)"""
    program, slot, day = own_slot(ctx, slot_id)
    ex = check_exercise(ctx, exercise_id)
    if not _may_swap(ctx, program, slot.exercise_id, ex.id, _in_day(ctx, day, slot.exercise_id)):
        fail(400, "not_allowed", "Pick the same movement or the same muscle, for your equipment")
    out = _swap_in_program(ctx, program, slot.exercise_id, ex)
    ctx.db.commit()
    return {"program": program_out(ctx, program)["program"], **out}


def undo_swap(ctx: Ctx, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Take a swap back: the slots hold the earlier exercise and range again, the swap rows are
    what they were. 409 ``program_changed`` (and nothing happens) when the program is another
    one, a slot no longer holds the new exercise, or its day has the old one again."""
    program = active_program(ctx)
    old_id, new_id = str(snapshot.get("from", "")), str(snapshot.get("to", ""))
    if program is None or program.id != snapshot.get("program_id"):
        fail(409, "program_changed", "The program changed since")
    restore: list[tuple[ProgramSlot, int, int]] = []
    kept = {int(slot_id) for slot_id in snapshot.get("kept", ())}  # they held the old one then
    for slot_id, lo, hi in snapshot.get("slots", ()):
        slot = ctx.db.get(ProgramSlot, int(slot_id))
        day = ctx.db.get(ProgramDay, slot.program_day_id) if slot is not None else None
        if slot is None or day is None or day.program_id != program.id:
            fail(409, "program_changed", "The program changed since")
        others = {
            s.exercise_id for s in day_slots(ctx, day) if s.id != slot.id and s.id not in kept
        }
        if slot.exercise_id != new_id or old_id in others:
            fail(409, "program_changed", "The program changed since")
        restore.append((slot, int(lo), int(hi)))
    for slot, lo, hi in restore:
        slot.exercise_id, slot.rep_lo, slot.rep_hi = old_id, lo, hi
    _restore_rows(ctx, old_id, new_id, dict(snapshot.get("rows") or {}))
    ctx.db.commit()
    return program_out(ctx, program)["program"]  # type: ignore[no-any-return]


def _restore_rows(ctx: Ctx, old_id: str, new_id: str, rows: dict[str, Any]) -> None:
    """Undo :func:`remember_swap`, touching only rows that still are as it left them."""
    for exercise_id in rows.get("repointed") or ():
        r = _swap_row(ctx, str(exercise_id))
        if r is not None and r.replacement_id == new_id:
            r.replacement_id = old_id
    row = _swap_row(ctx, old_id)
    if rows.get("wrote") and row is not None and row.replacement_id == new_id:
        before = rows.get("before")
        if before:
            row.replacement_id, row.created_at = str(before[0]), datetime.fromisoformat(before[1])
        else:
            ctx.db.delete(row)
    ctx.db.flush()
    deleted = rows.get("deleted")
    if deleted and _swap_row(ctx, new_id) is None:
        ctx.db.add(
            ExerciseSwap(
                user_id=ctx.user_id,
                exercise_id=new_id,
                replacement_id=str(deleted[0]),
                created_at=datetime.fromisoformat(deleted[1]),
            )
        )
        ctx.db.flush()
    settle_swaps(ctx)


def settle_swaps(ctx: Ctx) -> None:
    """Keep the swap rows one step long: no exercise is both swapped away and someone's
    replacement (so no chain and no cycle). :func:`remember_swap` keeps that by itself; an
    Undo puts back rows of its own moment, and later swaps may have moved on since (an
    old options message, a swap, Undo left bench → machine and machine → bench, and
    the generator dropped both). Newest first, as the member said them: a row whose exercise a
    newer row chose is dropped (they want it again); a row that leads to an exercise swapped
    away since leads on to its end; one that would lead back to itself is dropped. Flushes."""
    rows = ctx.db.scalars(
        select(ExerciseSwap)
        .where(ExerciseSwap.user_id == ctx.user_id)
        .order_by(ExerciseSwap.created_at.desc(), ExerciseSwap.exercise_id)
    ).all()
    kept: dict[str, str] = {}
    for r in rows:
        if r.exercise_id in kept.values():
            ctx.db.delete(r)
            continue
        end, hops = r.replacement_id, 0
        while end in kept and hops <= len(kept):
            end, hops = kept[end], hops + 1
        if end == r.exercise_id or end in kept:
            ctx.db.delete(r)
            continue
        if end != r.replacement_id:
            r.replacement_id = end
        kept[r.exercise_id] = end
    ctx.db.flush()


def swaps_out(ctx: Ctx) -> dict[str, Any]:
    """The remembered swaps, oldest first."""
    names = ctx.catalog.exercises
    rows = ctx.db.scalars(
        select(ExerciseSwap)
        .where(ExerciseSwap.user_id == ctx.user_id)
        .order_by(ExerciseSwap.created_at, ExerciseSwap.exercise_id)
    ).all()
    return {
        "items": [
            {
                "exercise_id": r.exercise_id,
                "name_en": names[r.exercise_id].name_en
                if r.exercise_id in names
                else r.exercise_id,
                "replacement_id": r.replacement_id,
                "replacement_name": names[r.replacement_id].name_en
                if r.replacement_id in names
                else r.replacement_id,
                "created_at": iso(r.created_at),
            }
            for r in rows
        ]
    }


def forget_swap(ctx: Ctx, exercise_id: str) -> None:
    """Forget one remembered swap: the exercise is offered again. The program does not change
    by itself. 404 when there is no such row."""
    row = _swap_row(ctx, exercise_id)
    if row is None:
        not_found("swap")
    ctx.db.delete(row)
    ctx.db.commit()


# --- schedule ----------------------------------------------------------------------------------


def scheduled_day(ctx: Ctx, program: Program, d: date) -> ProgramDay | None:
    if d < program.starts_on or (program.ended_on is not None and d > program.ended_on):
        return None
    days = program_days(ctx, program)
    idx = prog.scheduled_day_index(len(days), lifting_weekdays(ctx, program), d)
    return days[idx] if idx is not None and idx < len(days) else None


def is_cardio_day(ctx: Ctx, program: Program, d: date) -> bool:
    return d >= program.starts_on and d.isoweekday() in cardio_weekdays(ctx, program)


def is_deload(program: Program | None, d: date) -> bool:
    if program is None or program.last_deload_on is None:
        return False
    return program.last_deload_on <= d < program.last_deload_on + timedelta(days=DELOAD_DAYS)


def next_session(ctx: Ctx, program: Program, after: date) -> tuple[date, ProgramDay] | None:
    for i in range(1, 15):
        d = after + timedelta(days=i)
        day = scheduled_day(ctx, program, d)
        if day is not None:
            return d, day
    return None


# --- history and targets -----------------------------------------------------------------------


def auto_close(ctx: Ctx) -> None:
    """Close this user's sessions left in progress for more than 12 h (no background job)."""
    now = ctx.now()
    rows = ctx.db.scalars(
        select(Workout).where(
            Workout.user_id == ctx.user_id,
            Workout.status == "in_progress",
            Workout.started_at < now - AUTO_CLOSE,
        )
    ).all()
    for w in rows:
        last = ctx.db.scalar(
            select(WorkoutSet.done_at)
            .join(WorkoutExercise, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
            .where(WorkoutExercise.workout_id == w.id, WorkoutSet.done_at.is_not(None))
            .order_by(WorkoutSet.done_at.desc())
            .limit(1)
        )
        w.status = "finished"
        w.finished_at = last or w.started_at
    if rows:
        ctx.db.commit()


def history(
    ctx: Ctx, exercise_id: str, before: date | None = None, exclude: int | None = None
) -> list[pg.SessionRec]:
    """Finished sessions with this exercise, oldest first (deload flagged, not removed)."""
    q = (
        select(Workout, WorkoutExercise)
        .join(WorkoutExercise, WorkoutExercise.workout_id == Workout.id)
        .where(
            Workout.user_id == ctx.user_id,
            Workout.status == "finished",
            WorkoutExercise.exercise_id == exercise_id,
        )
        .order_by(Workout.date, Workout.id)
    )
    if before is not None:
        q = q.where(Workout.date <= before)
    out: list[pg.SessionRec] = []
    for w, we in ctx.db.execute(q).all():
        if exclude is not None and w.id == exclude:
            continue
        sets = tuple(set_rec(s) for s in exercise_sets(ctx, we.id))
        out.append(pg.SessionRec(w.date, w.id, w.is_deload, sets))
    return out


def exercise_sets(ctx: Ctx, we_id: int) -> list[WorkoutSet]:
    return list(
        ctx.db.scalars(
            select(WorkoutSet)
            .where(WorkoutSet.workout_exercise_id == we_id)
            .order_by(WorkoutSet.set_index, WorkoutSet.id)
        ).all()
    )


def set_rec(s: WorkoutSet) -> pg.SetRec:
    return pg.SetRec(num(s.weight_kg), s.reps, s.seconds, s.done, s.is_warmup)


def prefs_of(ctx: Ctx, exercise_id: str) -> ExercisePrefs | None:
    return ctx.db.get(ExercisePrefs, (ctx.user_id, exercise_id))


def step_for(ctx: Ctx, ex: Exercise) -> float:
    p = prefs_of(ctx, ex.id)
    if p is not None and p.step_kg is not None:
        return float(p.step_kg)
    return float(ex.step_kg or 2.5)


def slot_targets(
    ctx: Ctx,
    ex: Exercise,
    sets: int,
    rep_lo: int,
    rep_hi: int,
    equipment: list[str],
    day: date,
    deload: bool,
    exclude: int | None = None,
) -> tuple[int, pg.Target]:
    """(sets, target) for one exercise on ``day``; a deload halves sets and takes 10 % off."""
    p = prefs_of(ctx, ex.id)
    if p is not None:
        rep_lo = p.rep_lo or rep_lo
        rep_hi = p.rep_hi or rep_hi
    nxt = ctx.catalog.exercises.get(ex.next) if ex.next else None
    t = pg.targets(
        ex,
        history(ctx, ex.id, before=day, exclude=exclude),
        sets,
        rep_lo,
        rep_hi,
        step_for(ctx, ex),
        next_fits=nxt is not None and fits_profile(nxt, equipment),
        next_name=nxt.name_en if nxt else None,
        day=day,
    )
    if not deload:
        return sets, t
    n = math.ceil(sets / 2)
    w = pg.lighter(ex, t.weight_kg, step_for(ctx, ex), 0.9) if t.weight_kg else t.weight_kg
    text = f"Lighter week: {n} sets" + (f", {pg.fmt_kg(w)} kg." if w else ".")
    return n, pg.Target(w, (rep_lo,) * n, "deload", text, t.last)


def last_text(ex: Exercise, sess: pg.SessionRec | None) -> dict[str, Any] | None:
    if sess is None:
        return None
    return {"date": sess.day.isoformat(), "sets": pg.sets_text(sess.working, ex.measure)}


# --- the day's plan ----------------------------------------------------------------------------


def workout_on(ctx: Ctx, d: date) -> Workout | None:
    return ctx.db.scalar(
        select(Workout)
        .where(Workout.user_id == ctx.user_id, Workout.date == d, Workout.kind == "strength")
        .order_by(Workout.status.desc(), Workout.id.desc())  # in_progress before finished
        .limit(1)
    )


def plan_for_date(ctx: Ctx, profile: Profile, d: date) -> dict[str, Any]:
    auto_close(ctx)
    program = active_program(ctx)
    w = workout_on(ctx, d)
    nxt = next_session(ctx, program, d) if program is not None else None
    next_out = {"date": nxt[0].isoformat(), "name": nxt[1].name} if nxt else None
    if w is not None:
        state = "in_progress" if w.status == "in_progress" else "done"
        return {"state": state, "workout_id": w.id, "day": {"name": w.name}, "next": next_out}
    if program is None:
        return {"state": "none", "day": None, "next": None}
    day = scheduled_day(ctx, program, d)
    if day is None:
        cardio = is_cardio_day(ctx, program, d)
        return {
            "state": "cardio" if cardio else "rest",
            "day": {"name": CARDIO_NAME} if cardio else None,
            "next": next_out,
        }
    deload = is_deload(program, d)
    exercises: list[dict[str, Any]] = []
    for s in day_slots(ctx, day):
        ex = ctx.catalog.exercises.get(s.exercise_id)
        if ex is None:
            continue
        n, t = slot_targets(ctx, ex, s.sets, s.rep_lo, s.rep_hi, program.equipment, d, deload)
        before = pg.main_load(t.last.working) if t.last is not None else None
        exercises.append(
            {
                "slot_id": s.id,
                "exercise_id": ex.id,
                "name_en": ex.name_en,
                "sets": n,
                "rep_lo": s.rep_lo,
                "rep_hi": s.rep_hi,
                "rest_s": s.rest_s,
                "measure": ex.measure,
                "target_weight_kg": t.weight_kg,
                "target_reps": list(t.reps),
                # the target against last time's main load: 2.5 after a weight step, else 0
                "delta_kg": (
                    round(t.weight_kg - before, 2)
                    if t.weight_kg is not None and before is not None
                    else None
                ),
                "suggestion": {"kind": t.suggestion, "text": t.text} if t.suggestion else None,
                "last": last_text(ex, t.last),
            }
        )
    est = prog.est_minutes([(int(e["sets"]), int(e["rest_s"])) for e in exercises])
    return {
        "state": "planned",
        "program_day_id": day.id,
        "experience": program.experience,  # the program's level (the profile's may be newer)
        "is_deload": deload,
        "day": {"name": day.name, "est_min": prog.round_minutes(est), "exercises": exercises},
        "next": next_out,
    }


def week_out(ctx: Ctx, week: str) -> dict[str, Any]:
    auto_close(ctx)
    program = active_program(ctx)
    monday = parse_week(week)
    days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        w = workout_on(ctx, d)
        day = scheduled_day(ctx, program, d) if program is not None else None
        name = w.name if w is not None else day.name if day is not None else None
        if w is not None:
            state = "done" if w.status == "finished" else "in_progress"
        elif day is not None:
            state = "today" if d == ctx.today else "missed" if d < ctx.today else "planned"
        elif program is not None and is_cardio_day(ctx, program, d):
            cardio = ctx.db.scalar(
                select(Workout).where(
                    Workout.user_id == ctx.user_id, Workout.date == d, Workout.kind == "cardio"
                )
            )
            state, name = ("done" if cardio else "cardio"), CARDIO_NAME
            w = cardio
        else:
            state = "rest"
        days.append(
            {
                "date": d.isoformat(),
                "weekday": WEEKDAY_SHORT[i],
                "name": name,
                "state": state,
                "workout_id": w.id if w is not None else None,
            }
        )
    return {"week": week, "days": days}


# --- sessions ----------------------------------------------------------------------------------


def get_workout(ctx: Ctx, workout_id: int) -> Workout:
    w = ctx.db.get(Workout, workout_id)
    if w is None or w.user_id != ctx.user_id:
        not_found("workout")
    return w


def workout_exercises(ctx: Ctx, w: Workout) -> list[WorkoutExercise]:
    return list(
        ctx.db.scalars(
            select(WorkoutExercise)
            .where(WorkoutExercise.workout_id == w.id)
            .order_by(WorkoutExercise.order, WorkoutExercise.id)
        ).all()
    )


def _add_exercise(
    ctx: Ctx,
    w: Workout,
    ex: Exercise,
    order: int,
    sets: int,
    rep_lo: int,
    rep_hi: int,
    rest_s: int,
    slot_id: int | None,
    equipment: list[str],
) -> WorkoutExercise:
    n, t = slot_targets(ctx, ex, sets, rep_lo, rep_hi, equipment, w.date, w.is_deload, w.id)
    we = WorkoutExercise(
        workout_id=w.id,
        order=order,
        exercise_id=ex.id,
        slot_id=slot_id,
        sets_planned=n,
        rep_lo=rep_lo,
        rep_hi=rep_hi,
        rest_s=rest_s,
        target_weight_kg=t.weight_kg,
        target_reps=list(t.reps),
    )
    ctx.db.add(we)
    ctx.db.flush()
    return we


def create_workout(ctx: Ctx, profile: Profile, body: WorkoutIn) -> tuple[Workout, bool]:
    """(workout, created). Idempotent on ``client_id``; resumes an in-progress session."""
    auto_close(ctx)
    same = ctx.db.scalar(
        select(Workout).where(Workout.user_id == ctx.user_id, Workout.client_id == body.client_id)
    )
    if same is not None:
        return same, False
    program = active_program(ctx)
    now = ctx.now()
    if body.kind == "cardio":
        w = Workout(
            user_id=ctx.user_id, date=body.date, kind="cardio",
            program_id=program.id if program else None, name=CARDIO_NAME, status="finished",
            is_deload=False, started_at=now, finished_at=now, notes="", client_id=body.client_id,
        )  # fmt: skip
        ctx.db.add(w)
        ctx.db.commit()
        return w, True
    existing = ctx.db.scalar(
        select(Workout).where(
            Workout.user_id == ctx.user_id,
            Workout.date == body.date,
            Workout.kind == "strength",
            Workout.status == "in_progress",
        )
    )
    if existing is not None:
        return existing, False
    day: ProgramDay | None = None
    if body.program_day_id is not None:
        day = ctx.db.get(ProgramDay, body.program_day_id)
        if day is None or program is None or day.program_id != program.id:
            not_found("program day")
    elif program is not None:
        day = scheduled_day(ctx, program, body.date)
    w = Workout(
        user_id=ctx.user_id,
        date=body.date,
        kind="strength",
        program_id=program.id if program else None,
        program_day_id=day.id if day else None,
        name=day.name if day else "Workout",
        status="in_progress",
        is_deload=is_deload(program, body.date),
        started_at=now,
        notes="",
        client_id=body.client_id,
    )
    ctx.db.add(w)
    ctx.db.flush()
    if day is not None and program is not None:
        for s in day_slots(ctx, day):
            ex = ctx.catalog.exercises.get(s.exercise_id)
            if ex is None:
                continue
            _add_exercise(
                ctx, w, ex, s.order, s.sets, s.rep_lo, s.rep_hi, s.rest_s, s.id, program.equipment
            )
    devices.settle(ctx)  # a watch file sent before this session was logged finds it now
    ctx.db.commit()
    return w, True


def workout_out(ctx: Ctx, w: Workout) -> dict[str, Any]:
    c = ctx.catalog
    exercises: list[dict[str, Any]] = []
    for we in workout_exercises(ctx, w):
        ex = c.exercises.get(we.exercise_id)
        stored = {s.set_index: s for s in exercise_sets(ctx, we.id)}
        hist = history(ctx, we.exercise_id, before=w.date, exclude=w.id)
        last = hist[-1] if hist else None
        target_reps = list(we.target_reps or [])
        sets = []
        count = max([we.sets_planned, *(i + 1 for i in stored)])
        for i in range(count):
            s = stored.get(i)
            if s is not None:
                sets.append(
                    {
                        "client_id": s.client_id,
                        "set_index": i,
                        "weight_kg": num(s.weight_kg),
                        "reps": s.reps,
                        "seconds": s.seconds,
                        "done": s.done,
                        "done_at": iso(s.done_at),
                        "is_warmup": s.is_warmup,
                        "prefill": False,
                    }
                )
                continue
            tr = target_reps[i] if i < len(target_reps) else we.rep_lo
            timed = ex is not None and ex.measure == "seconds"
            sets.append(
                {
                    "client_id": f"{w.id}:{we.id}:{i}",
                    "set_index": i,
                    "weight_kg": num(we.target_weight_kg),
                    "reps": None if timed else tr,
                    "seconds": tr if timed else None,
                    "done": False,
                    "done_at": None,
                    "is_warmup": False,
                    "prefill": True,
                }
            )
        suggestion = None
        if ex is not None and w.status == "in_progress":
            _, t = slot_targets(
                ctx, ex, we.sets_planned, we.rep_lo, we.rep_hi, list(_equipment(ctx, w)),
                w.date, w.is_deload, w.id,
            )  # fmt: skip
            if t.suggestion:
                suggestion = {"kind": t.suggestion, "text": t.text}
        exercises.append(
            {
                "id": we.id,
                "order": we.order,
                "exercise_id": we.exercise_id,
                "name_en": ex.name_en if ex else we.exercise_id,
                "measure": ex.measure if ex else "reps",
                "load": ex.load if ex else "external",
                "step_kg": step_for(ctx, ex) if ex else None,
                "sets_planned": we.sets_planned,
                "rep_lo": we.rep_lo,
                "rep_hi": we.rep_hi,
                "rest_s": we.rest_s,
                "note": we.note,
                "swapped_from": we.swapped_from,
                "last": last_text(ex, last) if ex else None,
                "suggestion": suggestion,
                "sets": sets,
            }
        )
    return {
        "id": w.id,
        "date": w.date.isoformat(),
        "kind": w.kind,
        "name": w.name,
        "status": w.status,
        "is_deload": w.is_deload,
        "started_at": iso(w.started_at),
        "finished_at": iso(w.finished_at),
        "rpe": w.rpe,  # how hard it was, 1 to 10; null until answered
        "exercises": exercises,
        # the watch activity next to this session, if the member sent one
        "device": devices.for_workout(ctx, w),
    }


def _equipment(ctx: Ctx, w: Workout) -> list[str]:
    program = ctx.db.get(Program, w.program_id) if w.program_id else None
    return list(program.equipment) if program else ["gym"]


def _require_open(w: Workout, edit: bool) -> None:
    if w.status == "finished" and not edit:
        fail(409, "session_finished", "This session is finished; edit it explicitly")


def _we(ctx: Ctx, w: Workout, we_id: int) -> WorkoutExercise:
    we = ctx.db.get(WorkoutExercise, we_id)
    if we is None or we.workout_id != w.id:
        not_found("workout exercise")
    return we


def _set_in(ctx: Ctx, w: Workout, client_id: str) -> WorkoutSet | None:
    """The set with this client id in this workout (client ids are not global)."""
    return ctx.db.scalar(
        select(WorkoutSet)
        .join(WorkoutExercise, WorkoutExercise.id == WorkoutSet.workout_exercise_id)
        .where(WorkoutExercise.workout_id == w.id, WorkoutSet.client_id == client_id)
    )


def set_by_client(ctx: Ctx, w: Workout, client_id: str) -> WorkoutSet | None:
    return _set_in(ctx, w, client_id)


def drop_if_empty(ctx: Ctx, workout_id: int, exercise_ids: list[int], workout_too: bool) -> None:
    """Undo of a bot log: remove the exercise rows it added that hold no set any more, and the
    session it opened when no set is left in it at all. Rows with sets are never touched."""
    w = ctx.db.get(Workout, workout_id)
    if w is None or w.user_id != ctx.user_id:
        return
    for we_id in exercise_ids:
        we = ctx.db.get(WorkoutExercise, we_id)
        if we is not None and we.workout_id == w.id and not exercise_sets(ctx, we.id):
            ctx.db.delete(we)
    ctx.db.flush()
    if not workout_too:
        return
    rows = workout_exercises(ctx, w)
    if any(exercise_sets(ctx, we.id) for we in rows):
        return
    for we in rows:
        ctx.db.delete(we)
    ctx.db.flush()  # the rows first: no ORM relationship orders these deletes
    devices.detach(ctx, w.id)  # its watch activity waits for the next session
    ctx.db.delete(w)
    ctx.db.flush()


def put_set(ctx: Ctx, workout_id: int, client_id: str, body: SetIn, edit: bool) -> dict[str, Any]:
    w = get_workout(ctx, workout_id)
    _require_open(w, edit)
    we = _we(ctx, w, body.workout_exercise_id)
    row = _set_in(ctx, w, client_id)
    if row is not None and row.workout_exercise_id != we.id:
        fail(409, "conflict", "client_id belongs to another exercise")
    if row is None:
        row = WorkoutSet(workout_exercise_id=we.id, client_id=client_id, client_ts=-1)
        ctx.db.add(row)
    if body.client_ts >= row.client_ts:
        was_done = bool(row.done)
        row.set_index = body.set_index
        row.weight_kg = body.weight_kg  # type: ignore[assignment]
        row.reps = body.reps
        row.seconds = body.seconds
        row.done = body.done
        row.is_warmup = body.is_warmup
        row.client_ts = body.client_ts
        row.updated_at = ctx.now()
        if body.done and not was_done:
            row.done_at = ctx.now()
        elif not body.done:
            row.done_at = None
    ctx.db.commit()
    ex = ctx.catalog.exercises.get(we.exercise_id)
    prs: list[str] = []
    if ex is not None and row.done and not w.is_deload:
        prs = pg.set_prs(history(ctx, ex.id, before=w.date, exclude=w.id), set_rec(row), ex.load)
    done = sum(1 for s in exercise_sets(ctx, we.id) if s.done and not s.is_warmup)
    return {
        "set": {
            "client_id": row.client_id,
            "workout_exercise_id": we.id,
            "set_index": row.set_index,
            "weight_kg": num(row.weight_kg),
            "reps": row.reps,
            "seconds": row.seconds,
            "done": row.done,
            "done_at": iso(row.done_at),
            "is_warmup": row.is_warmup,
            "client_ts": row.client_ts,
        },
        "prs": prs,
        "exercise_done": done >= we.sets_planned,
    }


def delete_set(ctx: Ctx, workout_id: int, client_id: str, edit: bool) -> None:
    w = get_workout(ctx, workout_id)
    _require_open(w, edit)
    row = _set_in(ctx, w, client_id)
    if row is None:
        not_found("set")
    ctx.db.delete(row)
    ctx.db.commit()


def note(ctx: Ctx, workout_id: int, we_id: int, text: str) -> dict[str, Any]:
    w = get_workout(ctx, workout_id)
    we = _we(ctx, w, we_id)
    we.note = text or None
    ctx.db.commit()
    return workout_out(ctx, w)


def add_exercise_row(ctx: Ctx, w: Workout, exercise_id: str, edit: bool = False) -> WorkoutExercise:
    """Add an exercise at the end of the session. ``edit`` allows a finished session (the bot
    logs into the day's session after it was auto-closed; the API keeps the default)."""
    _require_open(w, edit)
    ex = check_exercise(ctx, exercise_id)
    order = max((we.order for we in workout_exercises(ctx, w)), default=-1) + 1
    lo, hi = (30, 60) if ex.measure == "seconds" else (8, 12)
    we = _add_exercise(ctx, w, ex, order, 3, lo, hi, 90, None, _equipment(ctx, w))
    ctx.db.commit()
    return we


def add_exercise(ctx: Ctx, workout_id: int, exercise_id: str, edit: bool = False) -> dict[str, Any]:
    w = get_workout(ctx, workout_id)
    add_exercise_row(ctx, w, exercise_id, edit)
    return workout_out(ctx, w)


def _session_level(ctx: Ctx, w: Workout) -> str:
    program = ctx.db.get(Program, w.program_id) if w.program_id else None
    return program.experience if program else "experienced"


def swap(ctx: Ctx, workout_id: int, we_id: int, body: SwapIn) -> dict[str, Any]:
    """Swap one exercise of a session in progress. "Just today" (``scope="today"``) changes the
    session only and remembers nothing; "From now on" (``"program"``) also changes the active
    program and writes the swap row (:func:`_swap_in_program`)."""
    w = get_workout(ctx, workout_id)
    _require_open(w, False)
    we = _we(ctx, w, we_id)
    ex = check_exercise(ctx, body.exercise_id)
    equipment = _equipment(ctx, w)
    in_session = {x.exercise_id for x in workout_exercises(ctx, w)} - {we.exercise_id}
    allowed = _options(
        ctx.catalog, we.exercise_id, equipment, _session_level(ctx, w), in_session, None,
        offered=False,
    )  # fmt: skip
    if all(x.id != ex.id for x, _ in allowed):
        fail(400, "not_allowed", "Pick the same movement or the same muscle, for your equipment")
    if body.scope == "program":
        # The slot may hold another exercise than the session row (swapped "just today"
        # before): "from now on" is about what the program holds.
        slot = ctx.db.get(ProgramSlot, we.slot_id) if we.slot_id is not None else None
        old_id = slot.exercise_id if slot is not None else we.exercise_id
        if old_id != ex.id:
            _swap_in_program(ctx, active_program(ctx), old_id, ex)
    _fix_range(we, ctx.catalog.exercises.get(we.exercise_id), ex)
    we.swapped_from = we.swapped_from or we.exercise_id
    we.exercise_id = ex.id
    _, t = slot_targets(
        ctx, ex, we.sets_planned, we.rep_lo, we.rep_hi, equipment, w.date, w.is_deload, w.id
    )
    we.target_weight_kg = t.weight_kg  # type: ignore[assignment]
    we.target_reps = list(t.reps)
    ctx.db.commit()
    return workout_out(ctx, w)


def remove_exercise(ctx: Ctx, workout_id: int, we_id: int) -> dict[str, Any]:
    w = get_workout(ctx, workout_id)
    _require_open(w, False)
    we = _we(ctx, w, we_id)
    for s in exercise_sets(ctx, we.id):
        ctx.db.delete(s)
    ctx.db.delete(we)
    ctx.db.commit()
    return workout_out(ctx, w)


def alternatives(ctx: Ctx, workout_id: int, we_id: int) -> dict[str, Any]:
    """What is offered instead of one exercise of a session: same movement, then same muscle,
    never what is in the session or what the member swapped away."""
    w = get_workout(ctx, workout_id)
    we = _we(ctx, w, we_id)
    in_session = {x.exercise_id for x in workout_exercises(ctx, w)}
    options = _options(
        ctx.catalog, we.exercise_id, _equipment(ctx, w), _session_level(ctx, w), in_session,
        load_swaps(ctx),
    )  # fmt: skip
    return {"items": _option_items(ctx, options)}


def _parse_dt(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        value = datetime.fromisoformat(text)
        if value.tzinfo is not None:  # stored datetimes are naive UTC, whatever the server TZ
            value = value.astimezone(UTC).replace(tzinfo=None)
    except (ValueError, OverflowError):
        fail(422, "bad_time", "finished_at must be an ISO date-time")
    return value


def finish(
    ctx: Ctx, workout_id: int, finished_at: str | None, rpe: int | None = None
) -> dict[str, Any]:
    """Finish a session (a second finish changes nothing but ``rpe``). ``rpe``: how hard it
    was, 1 to 10, the finish dialog's one optional tap."""
    w = get_workout(ctx, workout_id)
    when = _parse_dt(finished_at) or ctx.now()
    if when < w.started_at:
        fail(422, "bad_time", "finished_at is before the session started")
    if rpe is not None:
        _put_rpe(w, rpe)
    if w.status != "finished":
        w.status = "finished"
        w.finished_at = when
        if w.kind == "strength":
            ctx.db.flush()
            devices.settle(ctx)  # its window is known now: a waiting watch file may fit it
    ctx.db.commit()
    return {"workout": workout_out(ctx, w), "summary": summary(ctx, w)}


def _put_rpe(w: Workout, rpe: int | None) -> None:
    if w.kind != "strength":
        fail(409, "not_strength", "Only a strength session has an effort")
    if rpe is not None and not RPE_MIN <= rpe <= RPE_MAX:
        fail(422, "bad_rpe", "How hard it was is a number from 1 to 10")
    w.rpe = rpe


def set_rpe(ctx: Ctx, workout_id: int, rpe: int | None) -> Workout:
    """How hard a session was, 1 to 10 (None takes the answer back): ``PATCH /workouts/{id}``
    and the bot's question. Any status: the bot asks 45 minutes after the last log, before the
    session is closed. Logs, sets and weights are not touched. Commits."""
    w = get_workout(ctx, workout_id)
    _put_rpe(w, rpe)
    ctx.db.commit()
    return w


def summary(ctx: Ctx, w: Workout) -> dict[str, Any]:
    sets = 0
    volume = 0.0
    prs = []
    unfinished = []
    for we in workout_exercises(ctx, w):
        rows = [s for s in exercise_sets(ctx, we.id) if s.done and not s.is_warmup]
        sets += len(rows)
        volume += sum(float(s.weight_kg or 0) * (s.reps or 0) for s in rows)
        if len(rows) < we.sets_planned:
            unfinished.append(we.id)
        if w.is_deload:
            continue
        earlier = history(ctx, we.exercise_id, before=w.date, exclude=w.id)
        cat = ctx.catalog.exercises.get(we.exercise_id)
        best: dict[str, tuple[float, WorkoutSet]] = {}
        for s in rows:
            for kind in pg.set_prs(earlier, set_rec(s), cat.load if cat else "external"):
                value = _pr_value(kind, s)
                if kind not in best or value > best[kind][0]:
                    best[kind] = (value, s)
        for kind, (value, s) in sorted(best.items()):
            prs.append(
                {
                    "exercise_id": we.exercise_id,
                    "kind": kind,
                    "value": round(value, 2),
                    "set": {"weight_kg": num(s.weight_kg), "reps": s.reps},
                }
            )
    end = w.finished_at or ctx.now()
    return {
        "duration_min": max(0, round((end - w.started_at).total_seconds() / 60)),
        "sets": sets,
        "volume_kg": round(volume, 1),
        "prs": prs,
        "unfinished": unfinished,
    }


def _pr_value(kind: str, s: WorkoutSet) -> float:
    if kind == "e1rm":
        return pg.e1rm(num(s.weight_kg), s.reps) or 0.0
    if kind == "weight":
        return float(s.weight_kg or 0)
    return float(s.reps or 0)


def list_workouts(ctx: Ctx, start: date | None, end: date | None) -> dict[str, Any]:
    auto_close(ctx)
    q = select(Workout).where(Workout.user_id == ctx.user_id)
    if start is not None:
        q = q.where(Workout.date >= start)
    if end is not None:
        q = q.where(Workout.date <= end)
    items = []
    for w in ctx.db.scalars(q.order_by(Workout.date.desc(), Workout.id.desc())).all():
        s = summary(ctx, w)
        items.append(
            {
                "id": w.id,
                "date": w.date.isoformat(),
                "kind": w.kind,
                "name": w.name,
                "status": w.status,
                "sets": s["sets"],
                "duration_min": s["duration_min"],
                "prs": len(s["prs"]),
            }
        )
    return {"items": items}


# --- exercises (catalog + user) ----------------------------------------------------------------


def exercise_history(ctx: Ctx, exercise_id: str, range_: str) -> dict[str, Any]:
    ex = ctx.catalog.exercises.get(exercise_id)
    if ex is None:
        not_found("exercise")
    start = None
    weeks = {"12w": 12, "6m": 26, "1y": 52}.get(range_)
    if weeks is not None:
        start = ctx.today - timedelta(weeks=weeks)
    hist = [h for h in history(ctx, exercise_id) if h.working]
    shown = [h for h in hist if start is None or h.day >= start]
    rec = pg.records([h for h in hist if not h.is_deload], ex.load)

    def r(x: tuple[float, pg.SetRec, date] | tuple[int, pg.SetRec, date] | None) -> Any:
        if x is None:
            return None
        return {
            "value": round(float(x[0]), 2),
            "set": {"weight_kg": x[1].weight_kg, "reps": x[1].reps, "seconds": x[1].seconds},
            "date": x[2].isoformat(),
        }

    return {
        "sessions": [
            {
                "date": h.day.isoformat(),
                "workout_id": h.workout_id,
                "is_deload": h.is_deload,
                "sets": [
                    {"weight_kg": s.weight_kg, "reps": s.reps, "seconds": s.seconds}
                    for s in h.working
                ],
                "text": pg.sets_text(h.working, ex.measure),
            }
            for h in reversed(shown)
        ],
        "e1rm": [
            {"date": h.day.isoformat(), "kg": round(m, 2)}
            for h in shown
            if not h.is_deload and (m := pg.session_metric(ex, h)) > 0 and ex.load == "external"
        ],
        "records": {
            "best_e1rm": r(rec.best_e1rm),
            "heaviest": r(rec.heaviest),
            "most_reps": r(rec.most_reps),
        },
        "trend": pg.trend_word(ex, hist),
    }


def most_logged(ctx: Ctx, limit: int = 10) -> list[str]:
    """Exercise ids of the most finished sessions with a done working set (ties: catalog name)."""
    rows = ctx.db.execute(
        select(WorkoutExercise.exercise_id, func.count(func.distinct(Workout.id)))
        .join(Workout, Workout.id == WorkoutExercise.workout_id)
        .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .where(
            Workout.user_id == ctx.user_id,
            Workout.status == "finished",
            WorkoutSet.done.is_(True),
            WorkoutSet.is_warmup.is_(False),
        )
        .group_by(WorkoutExercise.exercise_id)
    ).all()
    known = [(xid, int(n)) for xid, n in rows if xid in ctx.catalog.exercises]
    known.sort(key=lambda r: (-r[1], ctx.catalog.exercises[r[0]].name_en))
    return [xid for xid, _ in known[:limit]]


def prefs_out(p: ExercisePrefs | None) -> dict[str, Any]:
    return {
        "step_kg": num(p.step_kg) if p else None,
        "rep_lo": p.rep_lo if p else None,
        "rep_hi": p.rep_hi if p else None,
        "rest_s": p.rest_s if p else None,
    }


def put_prefs(ctx: Ctx, exercise_id: str, body: ExercisePrefsIn) -> dict[str, Any]:
    if exercise_id not in ctx.catalog.exercises:
        not_found("exercise")
    row = prefs_of(ctx, exercise_id)
    if row is None:
        row = ExercisePrefs(user_id=ctx.user_id, exercise_id=exercise_id)
        ctx.db.add(row)
    for name in body.model_fields_set:
        setattr(row, name, getattr(body, name))
    if row.rep_lo is not None and row.rep_hi is not None and row.rep_lo > row.rep_hi:
        fail(422, "bad_reps", "rep_lo must be <= rep_hi")
    ctx.db.commit()
    return {"prefs": prefs_out(row)}
