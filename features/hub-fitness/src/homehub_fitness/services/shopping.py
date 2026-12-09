"""Shopping list, item states, week prefs, owner prices and availability."""

from datetime import date
from typing import Any

from sqlalchemy import delete, select

from homehub_fitness.engine import shopping as eng
from homehub_fitness.engine.prices import resolve, unit_price_from_pack
from homehub_fitness.engine.units import parse_week
from homehub_fitness.models import Availability, PriceRow, Profile, ShoppingState, WeekPrefs
from homehub_fitness.schemas import AvailabilityIn, PriceIn, ShoppingItemIn, WeekPrefsIn
from homehub_fitness.services import plandata as pd
from homehub_fitness.services.common import Ctx, fail, iso, money, not_found


def parse_days(text: str | None) -> list[int] | None:
    """ "1-7" or "4,5,6,7" -> sorted ISO weekdays; None when empty; 422 when malformed."""
    if not text:
        return None
    if len(text) > 32:
        fail(422, "bad_days", "days must look like 1-7 or 4,5,6,7")
    out: set[int] = set()
    try:
        for part in text.split(","):
            if "-" in part:
                a, b = (int(x) for x in part.split("-", 1))
                # Bounds before range(): "1-100000000" must not build a huge set.
                if not 1 <= a <= b <= 7:
                    fail(422, "bad_days", "days must be ISO weekdays 1-7")
                out.update(range(a, b + 1))
            else:
                out.add(int(part))
    except ValueError:
        fail(422, "bad_days", "days must look like 1-7 or 4,5,6,7")
    if not out or any(not 1 <= d <= 7 for d in out):
        fail(422, "bad_days", "days must be ISO weekdays 1-7")
    return sorted(out)


def default_days(ctx: Ctx, week: str) -> list[int]:
    prefs = pd.week_prefs(ctx, week)
    if prefs is not None and prefs.days:
        return sorted(prefs.days)
    monday = parse_week(week)
    if monday <= ctx.today <= pd.week_dates(week)[-1]:
        return list(range(ctx.today.isoweekday(), 8))
    return list(range(1, 8))


def check_shop(ctx: Ctx, shop_id: str | None) -> None:
    if shop_id is not None and shop_id not in ctx.catalog.shops:
        fail(400, "unknown_shop", f"Unknown shop {shop_id}")


def check_ingredient(ctx: Ctx, ingredient_id: str) -> None:
    if ingredient_id not in ctx.catalog.ingredients:
        fail(400, "unknown_ingredient", f"Unknown ingredient {ingredient_id}")


def build_list(
    ctx: Ctx, profile: Profile, week: str, days: list[int], shop_id: str
) -> tuple[eng.ShoppingList, bool]:
    plan = pd.current_plan(ctx, week)
    dates = pd.week_dates(week)
    selected = {dates[d - 1] for d in days}
    vs = pd.views(pd.entries(ctx, plan)) if plan is not None else []
    logs = pd.slot_logs(pd.logs_between(ctx, dates[0], dates[-1]))
    cooks = pd.cook_needs(ctx, vs, selected, logs)
    states = pd.item_states(pd.shopping_states(ctx, week))
    book = pd.price_book(ctx, pd.price_day(ctx, week))
    preferred = [s for s in profile.shops if s in ctx.catalog.shops]
    if shop_id not in preferred:
        preferred = [*preferred, shop_id]
    result = eng.build(ctx.catalog, cooks, states, shop_id, preferred, book, pd.availability(ctx))
    return result, plan is not None


def _item(ctx: Ctx, item: eng.Item, as_of: date) -> dict[str, Any]:
    ing = item.ingredient
    res = item.resolved
    names = item.used_in
    return {
        "ingredient_id": ing.id,
        "name_lt": ing.name_lt,
        "name_en": ing.name_en,
        "section": ing.section,
        "need": round(item.need, 2),
        "unit": ing.unit,
        "piece_g": ing.piece_g,
        "packs": eng.pack_lines(item),
        "bought": round(item.buy.bought, 2),
        "leftover": round(item.buy.leftover, 2),
        "leftover_warn": item.leftover_warn,
        "price_eur": money(item.cost),
        "unit_price_eur": round(res.unit_price, 2) if res else None,
        "price_source": res.source if res else None,
        "price_as_of": iso(res.as_of) if res else iso(as_of),
        "used_in": names[:2],
        "used_in_more": max(0, len(names) - 2),
        "checked": item.checked,
        "checked_amount": item.state.checked_amount,
        "at_home": item.state.at_home,
        "grew_by": round(item.grew_by, 2) if item.grew_by is not None else None,
        "no_longer_needed": item.no_longer_needed,
        "available": item.available,
    }


def shopping_out(
    ctx: Ctx, profile: Profile, week: str, days_q: str | None, shop_q: str | None
) -> dict[str, Any]:
    pd.valid_week(week)
    check_shop(ctx, shop_q)
    days = parse_days(days_q) or default_days(ctx, week)
    shop_id = shop_q or pd.week_shop(ctx, profile, week)
    result, has_plan = build_list(ctx, profile, week, days, shop_id)
    as_of = ctx.catalog.meta.prices_as_of
    to_buy = [i for i in result.items if i.need > 0]
    names = ctx.catalog.section_names()
    return {
        "week": week,
        "days": days,
        "shop_id": shop_id,
        "as_of": as_of.isoformat(),
        "has_plan": has_plan,
        "totals": {
            "to_buy_eur": money(result.total),
            "items": len(to_buy),
            "checked": sum(i.checked for i in to_buy),
            "at_home": len(result.at_home),
            "estimate_share": result.estimate_share,
            **price_mix(to_buy, [i for i in result.cupboard if i.state.buy_staple]),
        },
        "shops": [
            {
                "shop_id": t.shop_id,
                "name": ctx.catalog.shops[t.shop_id].name,
                "total_eur": money(t.total),
                "elsewhere": t.elsewhere,
                "cheapest": t.cheapest,
                "about_same": t.about_same,
                "leaflet_url": ctx.catalog.shops[t.shop_id].leaflet_url,
            }
            for t in result.shops
        ],
        "sections": [
            {"id": sec, "name": names[sec], "items": [_item(ctx, i, as_of) for i in rows]}
            for sec, rows in result.sections([s.id for s in ctx.catalog.meta.sections])
        ],
        "cupboard": [
            {
                "ingredient_id": i.ingredient.id,
                "name_lt": i.ingredient.name_lt,
                "name_en": i.ingredient.name_en,
                "buy_staple": i.state.buy_staple,
                "checked": i.state.checked,
                "price_eur": money(i.cost) if i.state.buy_staple else None,
            }
            for i in result.cupboard
        ],
        "at_home": [_item(ctx, i, as_of) for i in result.at_home],
    }


def price_mix(to_buy: list[eng.Item], staples: list[eng.Item]) -> dict[str, Any]:
    """Where the prices of a total come from: ``estimate`` (any catalog estimate in it: the total
    keeps "≈"), the items priced by the member (``own_prices``) and by a shop's fetched price
    (``observed_prices``, the oldest of those days in ``observed_on``)."""
    sources = [i.resolved for i in [*to_buy, *staples] if i.resolved is not None]
    observed = [i.resolved.as_of for i in to_buy if i.resolved and i.resolved.source == "observed"]
    return {
        "estimate": any(r.source == "estimate" for r in sources),
        "own_prices": sum(1 for i in to_buy if i.resolved and i.resolved.source == "owner"),
        "observed_prices": len(observed),
        "observed_on": min(observed).isoformat() if observed else None,
    }


def week_cost(
    ctx: Ctx, profile: Profile, week: str, shop_id: str
) -> tuple[float, int, dict[str, Any]]:
    """Whole week (Mon-Sun) at the plan's shop: (cost, items to buy, :func:`price_mix`)."""
    result, _ = build_list(ctx, profile, week, list(range(1, 8)), shop_id)
    to_buy = [i for i in result.items if i.need > 0]
    staples = [i for i in result.cupboard if i.state.buy_staple]
    return result.total, len(to_buy), price_mix(to_buy, staples)


def state_out(row: ShoppingState) -> dict[str, Any]:
    return {
        "ingredient_id": row.ingredient_id,
        "checked": row.checked,
        "at_home": row.at_home,
        "buy_staple": row.buy_staple,
        "checked_amount": float(row.checked_amount) if row.checked_amount is not None else None,
        "client_ts": row.client_ts,
    }


def put_item(ctx: Ctx, week: str, ingredient_id: str, body: ShoppingItemIn) -> dict[str, Any]:
    """Idempotent: the newer ``client_ts`` wins; an older replay returns the stored state."""
    pd.valid_week(week)
    check_ingredient(ctx, ingredient_id)
    row = ctx.db.scalar(
        select(ShoppingState).where(
            ShoppingState.user_id == ctx.user_id,
            ShoppingState.week == week,
            ShoppingState.ingredient_id == ingredient_id,
        )
    )
    if row is None:
        row = ShoppingState(
            user_id=ctx.user_id,
            week=week,
            ingredient_id=ingredient_id,
            checked=False,
            at_home=False,
            buy_staple=False,
            client_ts=-1,
        )
        ctx.db.add(row)
    if body.client_ts >= row.client_ts:
        if body.checked is not None:
            row.checked = body.checked
            if not body.checked:
                row.checked_amount = None
        if body.checked_amount is not None:
            row.checked_amount = body.checked_amount  # type: ignore[assignment]
        if body.at_home is not None:
            row.at_home = body.at_home
        if body.buy_staple is not None:
            row.buy_staple = body.buy_staple
        row.client_ts = body.client_ts
        row.updated_at = ctx.now()
    ctx.db.commit()
    return state_out(row)


def clear_ticks(ctx: Ctx, week: str) -> None:
    pd.valid_week(week)
    for row in pd.shopping_states(ctx, week).values():
        row.checked = False
        row.checked_amount = None
    ctx.db.commit()


def put_prefs(ctx: Ctx, week: str, body: WeekPrefsIn) -> dict[str, Any]:
    pd.valid_week(week)
    check_shop(ctx, body.shop_id)
    row = ctx.db.get(WeekPrefs, (ctx.user_id, week))
    if row is None:
        row = WeekPrefs(user_id=ctx.user_id, week=week)
        ctx.db.add(row)
    fields = body.model_fields_set
    if "shop_id" in fields:
        row.shop_id = body.shop_id
    if "days" in fields:
        row.days = sorted(body.days) if body.days else None
    ctx.db.commit()
    return {"week": week, "shop_id": row.shop_id, "days": row.days}


def price_out(ctx: Ctx, r: PriceRow) -> dict[str, Any]:
    ing = ctx.catalog.ingredients.get(r.ingredient_id)
    return {
        "ingredient_id": r.ingredient_id,
        "name_lt": ing.name_lt if ing else r.ingredient_id,
        "name_en": ing.name_en if ing else r.ingredient_id,
        "shop_id": r.shop_id,
        "price_eur": money(r.price_eur),
        "amount": float(r.amount),
        "unit": r.unit,
        "unit_price_eur": round(float(r.unit_price_eur), 4),
        "observed_on": r.observed_on.isoformat(),
    }


def list_prices(ctx: Ctx) -> dict[str, Any]:
    rows = ctx.db.scalars(
        select(PriceRow)
        .where(PriceRow.user_id == ctx.user_id, PriceRow.source == "owner")
        .order_by(PriceRow.ingredient_id, PriceRow.shop_id)
    ).all()
    return {"items": [price_out(ctx, r) for r in rows]}


def put_price(ctx: Ctx, ingredient_id: str, body: PriceIn) -> dict[str, Any]:
    check_ingredient(ctx, ingredient_id)
    check_shop(ctx, body.shop_id)
    ing = ctx.catalog.ingredients[ingredient_id]
    if body.unit != ing.unit:
        fail(422, "bad_unit", f"{ing.name_en} is measured in {ing.unit}")
    _delete_owner(ctx, ingredient_id, body.shop_id)
    row = PriceRow(
        user_id=ctx.user_id,
        ingredient_id=ingredient_id,
        shop_id=body.shop_id,
        source="owner",
        price_eur=round(body.price_eur, 2),
        amount=body.amount,
        unit=body.unit,
        unit_price_eur=round(unit_price_from_pack(body.price_eur, body.amount, body.unit), 4),
        is_promo=False,
        observed_on=body.observed_on or ctx.today,
        created_at=ctx.now(),
    )
    ctx.db.add(row)
    ctx.db.commit()
    return price_out(ctx, row)


def _delete_owner(ctx: Ctx, ingredient_id: str, shop_id: str | None) -> int:
    shop_clause = PriceRow.shop_id.is_(None) if shop_id is None else PriceRow.shop_id == shop_id
    result = ctx.db.execute(
        delete(PriceRow).where(
            PriceRow.user_id == ctx.user_id,
            PriceRow.ingredient_id == ingredient_id,
            PriceRow.source == "owner",
            shop_clause,
        )
    )
    return int(getattr(result, "rowcount", 0) or 0)


def delete_price(ctx: Ctx, ingredient_id: str, shop_id: str | None) -> None:
    check_ingredient(ctx, ingredient_id)
    if _delete_owner(ctx, ingredient_id, shop_id) == 0:
        not_found("price")
    ctx.db.commit()


def resolved_price(ctx: Ctx, ingredient_id: str, shop_id: str, day: date | None) -> dict[str, Any]:
    check_ingredient(ctx, ingredient_id)
    check_shop(ctx, shop_id)
    ing = ctx.catalog.ingredients[ingredient_id]
    on = day or ctx.today
    rows = pd.price_rows(ctx, on).get(ingredient_id, [])
    r = resolve(ctx.catalog, ing, shop_id, on, rows)
    return {
        "unit_price_eur": round(r.unit_price, 4),
        "source": r.source,
        "as_of": r.as_of.isoformat(),
        "chain": [{"step": s.step, "value": s.value, "used": s.used} for s in r.chain],
    }


def put_availability(
    ctx: Ctx, ingredient_id: str, shop_id: str, body: AvailabilityIn
) -> dict[str, Any]:
    check_ingredient(ctx, ingredient_id)
    if shop_id not in ctx.catalog.shops:
        fail(400, "unknown_shop", f"Unknown shop {shop_id}")
    row = ctx.db.get(Availability, (ctx.user_id, ingredient_id, shop_id))
    if row is None:
        row = Availability(user_id=ctx.user_id, ingredient_id=ingredient_id, shop_id=shop_id)
        ctx.db.add(row)
    row.available = body.available
    row.updated_at = ctx.now()
    ctx.db.commit()
    return {"ingredient_id": ingredient_id, "shop_id": shop_id, "available": row.available}


def delete_availability(ctx: Ctx, ingredient_id: str, shop_id: str) -> None:
    check_ingredient(ctx, ingredient_id)
    row = ctx.db.get(Availability, (ctx.user_id, ingredient_id, shop_id))
    if row is None:
        not_found("availability")
    ctx.db.delete(row)
    ctx.db.commit()
