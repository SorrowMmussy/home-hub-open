"""Meal plans. Entries are addressed by (date, slot)."""

from typing import Any

from fastapi import APIRouter, Query, status

from homehub_fitness.api.deps import C, P
from homehub_fitness.schemas import Day, EntryPatchIn, GenerateIn, PlanVersionIn, Slot
from homehub_fitness.services import plans

router = APIRouter()


@router.get("/plans/{week}")
def get_plan(ctx: C, profile: P, week: str) -> dict[str, Any]:
    return plans.get_plan(ctx, profile, week)


@router.post("/plans/{week}/generate", status_code=status.HTTP_201_CREATED)
def generate(ctx: C, profile: P, week: str, body: GenerateIn | None = None) -> dict[str, Any]:
    body = body or GenerateIn()
    plan = plans.generate(ctx, profile, week, body.seed, body.allow_repeats)
    return plans.plan_out(ctx, profile, plan)


@router.post("/plans/{week}/undo")
def undo(ctx: C, profile: P, week: str, body: PlanVersionIn) -> dict[str, Any]:
    return plans.undo(ctx, profile, week, body.plan_version)


@router.patch("/plans/{week}/entries/{day}/{slot}")
def patch_entry(
    ctx: C, profile: P, week: str, day: Day, slot: Slot, body: EntryPatchIn
) -> dict[str, Any]:
    return plans.patch_entry(ctx, profile, week, day, slot, body)


@router.get("/plans/{week}/entries/{day}/{slot}/alternatives")
def alternatives(
    ctx: C, profile: P, week: str, day: Day, slot: Slot, limit: int = Query(8, ge=1, le=30)
) -> dict[str, Any]:
    return plans.alternatives(ctx, profile, week, day, slot, limit)
