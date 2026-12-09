"""Catalog reads and exercise prefs/history."""

from typing import Annotated, Any

from fastapi import APIRouter, Query

from homehub_fitness.api.deps import C
from homehub_fitness.schemas import ExercisePrefsIn
from homehub_fitness.services import catalog, workouts

router = APIRouter()


@router.get("/catalog/meta")
def meta(ctx: C) -> dict[str, Any]:
    return catalog.meta(ctx)


@router.get("/catalog/ingredients")
def ingredients(ctx: C, q: Annotated[str | None, Query(max_length=60)] = None) -> dict[str, Any]:
    return catalog.ingredients(ctx, q)


@router.get("/catalog/credits")
def credits(ctx: C) -> dict[str, Any]:
    return catalog.credits(ctx)


@router.get("/recipes")
def recipes(
    ctx: C,
    q: Annotated[str | None, Query(max_length=60)] = None,
    type: str | None = None,
    f: str | None = None,
    max: int | None = None,
    sort: str = "fit",
    slot: str | None = None,
    week: str | None = None,
) -> dict[str, Any]:
    return catalog.recipes(ctx, q, type, f, max, sort, slot, week)


@router.get("/recipes/{recipe_id}")
def recipe(
    ctx: C, recipe_id: str, portions: float | None = None, entry: str | None = None
) -> dict[str, Any]:
    return catalog.recipe_page(ctx, recipe_id, portions, entry)


@router.get("/exercises")
def exercises(ctx: C, pattern: str | None = None, equipment: str | None = None) -> dict[str, Any]:
    return catalog.exercises(ctx, pattern, equipment)


@router.get("/exercises/{exercise_id}")
def exercise(ctx: C, exercise_id: str) -> dict[str, Any]:
    return catalog.exercise(ctx, exercise_id)


@router.put("/exercises/{exercise_id}/prefs")
def put_prefs(ctx: C, exercise_id: str, body: ExercisePrefsIn) -> dict[str, Any]:
    return workouts.put_prefs(ctx, exercise_id, body)


@router.get("/exercises/{exercise_id}/history")
def history(ctx: C, exercise_id: str, range: str = "12w") -> dict[str, Any]:
    return workouts.exercise_history(ctx, exercise_id, range)
