"""Program and workouts. Fixed paths come before ``/workouts/{id}``."""

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Response, status

from homehub_fitness.api.deps import C, P
from homehub_fitness.engine.units import iso_week
from homehub_fitness.schemas import (
    AddExerciseIn,
    Day,
    ExerciseId,
    FinishIn,
    Id,
    NoteIn,
    ProgramGenerateIn,
    SetId,
    SetIn,
    SlotPatchIn,
    SlotSwapIn,
    SwapIn,
    WorkoutIn,
    WorkoutPatchIn,
)
from homehub_fitness.services import plandata as pd
from homehub_fitness.services import preview as preview_svc
from homehub_fitness.services import workouts as wk

router = APIRouter()


@router.get("/program")
def get_program(ctx: C, profile: P) -> dict[str, Any]:
    return wk.get_program(ctx)


@router.post("/program/generate", status_code=status.HTTP_201_CREATED)
def generate_program(ctx: C, profile: P, body: ProgramGenerateIn | None = None) -> dict[str, Any]:
    return wk.regenerate_program(ctx, profile, body.starts_on if body else None)


@router.patch("/program/slots/{slot_id}")
def patch_slot(ctx: C, profile: P, slot_id: Id, body: SlotPatchIn) -> dict[str, Any]:
    return wk.patch_slot(ctx, profile, slot_id, body)


@router.get("/program/slots/{slot_id}/alternatives")
def slot_alternatives(ctx: C, profile: P, slot_id: Id) -> dict[str, Any]:
    return wk.slot_alternatives(ctx, slot_id)


@router.post("/program/slots/{slot_id}/swap")
def swap_slot(ctx: C, profile: P, slot_id: Id, body: SlotSwapIn) -> dict[str, Any]:
    """Swap "from now on": every slot with that exercise, and a new program keeps it."""
    out = wk.swap_slot(ctx, profile, slot_id, body.exercise_id)
    swapped = {k: out[k] for k in ("from", "to", "slots_changed", "slots_kept")}
    return {"program": out["program"], "swapped": swapped}


@router.get("/exercise-swaps")
def exercise_swaps(ctx: C, profile: P) -> dict[str, Any]:
    return wk.swaps_out(ctx)


@router.delete("/exercise-swaps/{exercise_id}", status_code=204)
def forget_swap(ctx: C, profile: P, exercise_id: ExerciseId) -> Response:
    wk.forget_swap(ctx, exercise_id)
    return Response(status_code=204)


@router.get("/workouts/plan")
def day_plan(ctx: C, profile: P, date: Day | None = None) -> dict[str, Any]:
    return wk.plan_for_date(ctx, profile, date or ctx.today)


@router.get("/workouts/preview")
def day_preview(ctx: C, profile: P, date: Day | None = None) -> dict[str, Any]:
    """The session of ``date`` (default: tomorrow) as the bot's preview shows it: the numbers
    of ``/workouts/plan`` plus ``known`` and the media of each exercise."""
    day = date or ctx.today + timedelta(days=1)
    return preview_svc.to_json(preview_svc.build(ctx, profile, day), day)


@router.get("/workouts/week")
def week(ctx: C, profile: P, week: str | None = None) -> dict[str, Any]:
    return wk.week_out(ctx, pd.valid_week(week) if week else iso_week(ctx.today))


@router.get("/workouts")
def list_workouts(
    ctx: C, profile: P, start: Day | None = None, end: Day | None = None
) -> dict[str, Any]:
    return wk.list_workouts(ctx, start, end)


@router.post("/workouts", status_code=status.HTTP_201_CREATED)
def create(ctx: C, profile: P, body: WorkoutIn, response: Response) -> dict[str, Any]:
    w, created = wk.create_workout(ctx, profile, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return wk.workout_out(ctx, w)


@router.get("/workouts/{workout_id}")
def get_workout(ctx: C, profile: P, workout_id: Id) -> dict[str, Any]:
    wk.auto_close(ctx)
    return wk.workout_out(ctx, wk.get_workout(ctx, workout_id))


@router.patch("/workouts/{workout_id}")
def patch_workout(ctx: C, profile: P, workout_id: Id, body: WorkoutPatchIn) -> dict[str, Any]:
    """How hard it was (``rpe``, 1 to 10; null takes it back). Any status."""
    return wk.workout_out(ctx, wk.set_rpe(ctx, workout_id, body.rpe))


@router.patch("/workouts/{workout_id}/exercises/{we_id}")
def note(ctx: C, profile: P, workout_id: Id, we_id: Id, body: NoteIn) -> dict[str, Any]:
    return wk.note(ctx, workout_id, we_id, body.note)


@router.put("/workouts/{workout_id}/sets/{client_id}")
def put_set(
    ctx: C, profile: P, workout_id: Id, client_id: SetId, body: SetIn, edit: bool = False
) -> dict[str, Any]:
    return wk.put_set(ctx, workout_id, client_id, body, edit)


@router.delete("/workouts/{workout_id}/sets/{client_id}", status_code=204)
def delete_set(
    ctx: C, profile: P, workout_id: Id, client_id: SetId, edit: bool = False
) -> Response:
    wk.delete_set(ctx, workout_id, client_id, edit)
    return Response(status_code=204)


@router.post("/workouts/{workout_id}/exercises")
def add_exercise(ctx: C, profile: P, workout_id: Id, body: AddExerciseIn) -> dict[str, Any]:
    return wk.add_exercise(ctx, workout_id, body.exercise_id)


@router.post("/workouts/{workout_id}/exercises/{we_id}/swap")
def swap(ctx: C, profile: P, workout_id: Id, we_id: Id, body: SwapIn) -> dict[str, Any]:
    return wk.swap(ctx, workout_id, we_id, body)


@router.get("/workouts/{workout_id}/exercises/{we_id}/alternatives")
def alternatives(ctx: C, profile: P, workout_id: Id, we_id: Id) -> dict[str, Any]:
    return wk.alternatives(ctx, workout_id, we_id)


@router.delete("/workouts/{workout_id}/exercises/{we_id}")
def remove_exercise(ctx: C, profile: P, workout_id: Id, we_id: Id) -> dict[str, Any]:
    return wk.remove_exercise(ctx, workout_id, we_id)


@router.post("/workouts/{workout_id}/finish")
def finish(ctx: C, profile: P, workout_id: Id, body: FinishIn | None = None) -> dict[str, Any]:
    return wk.finish(
        ctx, workout_id, body.finished_at if body else None, body.rpe if body else None
    )
