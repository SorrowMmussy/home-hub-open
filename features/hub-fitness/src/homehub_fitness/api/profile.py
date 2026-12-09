"""Profile, setup and targets."""

from typing import Any

from fastapi import APIRouter, status

from homehub_fitness.api.deps import C
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import profile as svc

router = APIRouter()


@router.get("/profile")
def get_profile(ctx: C) -> dict[str, Any]:
    return svc.get(ctx)


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def setup(ctx: C, body: ProfileIn) -> dict[str, Any]:
    return svc.setup(ctx, body)


@router.put("/profile")
def put_profile(ctx: C, body: ProfileIn) -> dict[str, Any]:
    return svc.update(ctx, body)


@router.post("/profile/preview")
def preview(ctx: C, body: ProfileIn) -> dict[str, Any]:
    return svc.preview(ctx, body)


@router.get("/targets")
def targets(ctx: C) -> dict[str, Any]:
    return svc.targets(ctx)


@router.get("/targets/history")
def target_history(ctx: C) -> dict[str, Any]:
    return svc.target_history(ctx)
