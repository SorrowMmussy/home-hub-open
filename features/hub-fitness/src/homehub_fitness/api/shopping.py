"""Shopping list, item states and week prefs."""

from typing import Any

from fastapi import APIRouter, Response, status

from homehub_fitness.api.deps import C, P
from homehub_fitness.schemas import ShoppingItemIn, WeekPrefsIn
from homehub_fitness.services import shopping

router = APIRouter()


@router.get("/shopping/{week}")
def get_list(
    ctx: C, profile: P, week: str, days: str | None = None, shop: str | None = None
) -> dict[str, Any]:
    return shopping.shopping_out(ctx, profile, week, days, shop)


@router.put("/shopping/{week}/items/{ingredient_id}")
def put_item(
    ctx: C, profile: P, week: str, ingredient_id: str, body: ShoppingItemIn
) -> dict[str, Any]:
    return shopping.put_item(ctx, week, ingredient_id, body)


@router.delete("/shopping/{week}/items", status_code=status.HTTP_204_NO_CONTENT)
def clear(ctx: C, profile: P, week: str) -> Response:
    shopping.clear_ticks(ctx, week)
    return Response(status_code=204)


@router.put("/shopping/{week}/prefs")
def put_prefs(ctx: C, profile: P, week: str, body: WeekPrefsIn) -> dict[str, Any]:
    return shopping.put_prefs(ctx, week, body)
