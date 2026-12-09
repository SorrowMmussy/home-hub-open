"""Owner prices and shop availability."""

from typing import Any

from fastapi import APIRouter, Response, status

from homehub_fitness.api.deps import C, P
from homehub_fitness.schemas import AvailabilityIn, Day, PriceIn
from homehub_fitness.services import shopping

router = APIRouter()


@router.get("/prices")
def list_prices(ctx: C, profile: P) -> dict[str, Any]:
    return shopping.list_prices(ctx)


@router.put("/prices/{ingredient_id}")
def put_price(ctx: C, profile: P, ingredient_id: str, body: PriceIn) -> dict[str, Any]:
    return shopping.put_price(ctx, ingredient_id, body)


@router.delete("/prices/{ingredient_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_price(ctx: C, profile: P, ingredient_id: str, shop_id: str | None = None) -> Response:
    shopping.delete_price(ctx, ingredient_id, shop_id)
    return Response(status_code=204)


@router.get("/prices/{ingredient_id}/resolved")
def resolved(
    ctx: C, profile: P, ingredient_id: str, shop_id: str, date: Day | None = None
) -> dict[str, Any]:
    return shopping.resolved_price(ctx, ingredient_id, shop_id, date)


@router.put("/availability/{ingredient_id}/{shop_id}")
def put_availability(
    ctx: C, profile: P, ingredient_id: str, shop_id: str, body: AvailabilityIn
) -> dict[str, Any]:
    return shopping.put_availability(ctx, ingredient_id, shop_id, body)


@router.delete("/availability/{ingredient_id}/{shop_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_availability(ctx: C, profile: P, ingredient_id: str, shop_id: str) -> Response:
    shopping.delete_availability(ctx, ingredient_id, shop_id)
    return Response(status_code=204)
