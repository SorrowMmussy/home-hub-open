"""Progress, insights and suggestions."""

from typing import Any

from fastapi import APIRouter, Response, status

from homehub_fitness.api.deps import C, P
from homehub_fitness.schemas import EmptyIn, Id
from homehub_fitness.services import insights, progress
from homehub_fitness.services.common import fail

router = APIRouter()


@router.get("/progress")
def get_progress(ctx: C, range: str = "12w") -> dict[str, Any]:
    return progress.progress(ctx, range)


@router.get("/progress/insights")
def get_insights(ctx: C, profile: P, weeks: int = 8) -> dict[str, Any]:
    """Strength of the main lifts, sets per muscle for the last 8 or 12 weeks, weeks as
    planned, effort per week. The bot's /progress shows the
    same numbers. 422 ``bad_weeks`` for anything but 8 or 12."""
    if weeks not in insights.WEEKS:
        fail(422, "bad_weeks", "weeks is 8 or 12")
    return insights.insights(ctx, profile, weeks)


@router.get("/suggestions")
def suggestions(ctx: C) -> dict[str, Any]:
    return progress.list_suggestions(ctx)


@router.post("/suggestions/{sid}/apply")
def apply(ctx: C, sid: Id, body: EmptyIn | None = None) -> dict[str, Any]:
    return progress.apply(ctx, sid)


@router.post("/suggestions/{sid}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss(ctx: C, sid: Id) -> Response:
    progress.dismiss(ctx, sid)
    return Response(status_code=204)
