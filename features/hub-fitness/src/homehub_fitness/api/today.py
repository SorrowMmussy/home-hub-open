"""Today, meal logs and weigh-ins."""

from typing import Any

from fastapi import APIRouter, Response, status

from homehub_fitness.api.deps import C
from homehub_fitness.schemas import Day, ExtraIn, Id, LogIn, Slot, WeightIn
from homehub_fitness.services import progress, today

router = APIRouter()


@router.get("/today")
def get_today(ctx: C, date: Day | None = None) -> dict[str, Any]:
    return today.today(ctx, date)


@router.put("/logs/{day}/{slot}")
def put_log(ctx: C, day: Day, slot: Slot, body: LogIn) -> dict[str, Any]:
    return today.put_log(ctx, day, slot, body)


@router.delete("/logs/{day}/{slot}", status_code=status.HTTP_204_NO_CONTENT)
def delete_log(ctx: C, day: Day, slot: Slot) -> Response:
    today.delete_log(ctx, day, slot)
    return Response(status_code=204)


@router.post("/logs/{day}/extras", status_code=status.HTTP_201_CREATED)
def add_extra(ctx: C, day: Day, body: ExtraIn) -> dict[str, Any]:
    return today.add_extra(ctx, day, body)


@router.delete("/logs/{day}/extras/{log_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_extra(ctx: C, day: Day, log_id: Id) -> Response:
    today.delete_extra(ctx, day, log_id)
    return Response(status_code=204)


@router.get("/weights")
def weights(ctx: C, start: Day | None = None, end: Day | None = None) -> dict[str, Any]:
    return progress.list_weights(ctx, start, end)


@router.put("/weights/{day}")
def put_weight(ctx: C, day: Day, body: WeightIn) -> dict[str, Any]:
    return progress.put_weight(ctx, day, body.kg)


@router.delete("/weights/{day}", status_code=status.HTTP_204_NO_CONTENT)
def delete_weight(ctx: C, day: Day) -> Response:
    progress.delete_weight(ctx, day)
    return Response(status_code=204)
