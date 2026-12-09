"""Plan rows as plain data: current version, entries, cook portions, logs, prices, shop."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select

from homehub_fitness.catalog.model import Nutrition
from homehub_fitness.engine.nutrition import entry_vector
from homehub_fitness.engine.prices import OBSERVED_MAX_AGE_DAYS, PriceObs
from homehub_fitness.engine.shopping import CookNeed, ItemState, PriceBook
from homehub_fitness.engine.units import iso_week, parse_week
from homehub_fitness.models import (
    Availability,
    MealEntry,
    MealLog,
    MealPlan,
    PriceRow,
    Profile,
    ShoppingState,
    WeekPrefs,
)
from homehub_fitness.services.common import Ctx, fail


@dataclass(frozen=True)
class EntryView:
    """A plan entry with its derived link data."""

    row: MealEntry
    cook_portions: float
    leftover_of: tuple[date, str] | None
    feeds: tuple[date, str] | None

    @property
    def key(self) -> tuple[date, str]:
        return (self.row.date, self.row.slot)

    @property
    def portion(self) -> float:
        return float(self.row.portion)


def valid_week(week: str) -> str:
    try:
        parse_week(week)
    except ValueError:
        fail(422, "bad_week", "week must look like 2026-W48")
    return week


def current_plan(ctx: Ctx, week: str) -> MealPlan | None:
    return ctx.db.scalar(
        select(MealPlan).where(
            MealPlan.user_id == ctx.user_id, MealPlan.week == week, MealPlan.is_current
        )
    )


def plan_version(ctx: Ctx, week: str, version: int) -> MealPlan | None:
    return ctx.db.scalar(
        select(MealPlan).where(
            MealPlan.user_id == ctx.user_id, MealPlan.week == week, MealPlan.version == version
        )
    )


def entries(ctx: Ctx, plan: MealPlan) -> list[MealEntry]:
    return list(
        ctx.db.scalars(
            select(MealEntry)
            .where(MealEntry.plan_id == plan.id)
            .order_by(MealEntry.date, MealEntry.slot_order)
        ).all()
    )


def views(rows: Sequence[MealEntry]) -> list[EntryView]:
    by_id = {r.id: r for r in rows}
    fed: dict[int, MealEntry] = {}
    for r in rows:
        if r.kind == "leftover" and r.cook_entry_id in by_id:
            fed[r.cook_entry_id] = r
    out = []
    for r in rows:
        if r.kind == "leftover" and r.cook_entry_id in by_id:
            cook = by_id[r.cook_entry_id]
            lo = fed.get(cook.id)
            cp = float(cook.portion) + (float(lo.portion) if lo else 0.0)
            out.append(EntryView(r, cp, (cook.date, cook.slot), None))
        else:
            lo = fed.get(r.id)
            cp = float(r.portion) + (float(lo.portion) if lo else 0.0)
            out.append(EntryView(r, cp, None, (lo.date, lo.slot) if lo else None))
    return out


def entry_nutrition(ctx: Ctx, v: EntryView) -> Nutrition:
    if v.row.recipe_id not in ctx.catalog.recipes:
        return Nutrition()
    return entry_vector(ctx.catalog, v.row.recipe_id, v.portion, v.cook_portions)


def logs_between(ctx: Ctx, start: date, end: date) -> list[MealLog]:
    return list(
        ctx.db.scalars(
            select(MealLog)
            .where(MealLog.user_id == ctx.user_id, MealLog.date >= start, MealLog.date <= end)
            .order_by(MealLog.date, MealLog.id)
        ).all()
    )


def slot_logs(logs: Sequence[MealLog]) -> dict[tuple[date, str], MealLog]:
    return {(lg.date, lg.slot): lg for lg in logs if lg.slot is not None}


def log_nutrition(lg: MealLog, planned: Nutrition | None = None) -> Nutrition:
    if lg.status == "skipped":
        return Nutrition()
    fibre = planned.fibre if planned is not None and lg.status == "eaten" else 0.0
    return Nutrition(lg.kcal, lg.protein_g, lg.fat_g or 0, lg.carbs_g or 0, fibre)


def week_prefs(ctx: Ctx, week: str) -> WeekPrefs | None:
    return ctx.db.get(WeekPrefs, (ctx.user_id, week))


def week_shop(ctx: Ctx, profile: Profile, week: str) -> str:
    prefs = week_prefs(ctx, week)
    if prefs is not None and prefs.shop_id in ctx.catalog.shops:
        return prefs.shop_id
    for s in profile.shops:
        if s in ctx.catalog.shops:
            return str(s)
    return next(iter(ctx.catalog.shops))


def price_rows(ctx: Ctx, day: date | None = None) -> dict[str, list[PriceObs]]:
    """The member's own prices and the importers' rows. With ``day``, only the import rows that
    ``resolve`` can use on that day (observed in the 14 days up to it): a year of weekly imports
    is not read on every request, and nothing ``resolve`` would choose is left out."""
    imported = PriceRow.user_id.is_(None) & (PriceRow.source != "owner")
    if day is not None:
        since = day - timedelta(days=OBSERVED_MAX_AGE_DAYS)
        imported = imported & (PriceRow.observed_on >= since) & (PriceRow.observed_on <= day)
    mine = PriceRow.user_id == ctx.user_id
    rows = ctx.db.scalars(select(PriceRow).where(mine | imported)).all()
    out: dict[str, list[PriceObs]] = {}
    for r in rows:
        out.setdefault(r.ingredient_id, []).append(
            PriceObs(
                ingredient_id=r.ingredient_id,
                shop_id=r.shop_id,
                source=r.source,
                unit_price=float(r.unit_price_eur),
                observed_on=r.observed_on,
                valid_to=r.valid_to,
                is_promo=r.is_promo,
            )
        )
    return out


def price_day(ctx: Ctx, week: str) -> date:
    return max(ctx.today, parse_week(week))


def price_book(ctx: Ctx, day: date) -> PriceBook:
    return PriceBook(ctx.catalog, day, price_rows(ctx, day))


def availability(ctx: Ctx) -> dict[tuple[str, str], bool]:
    rows = ctx.db.scalars(select(Availability).where(Availability.user_id == ctx.user_id)).all()
    return {(r.ingredient_id, r.shop_id): r.available for r in rows}


def shopping_states(ctx: Ctx, week: str) -> dict[str, ShoppingState]:
    rows = ctx.db.scalars(
        select(ShoppingState).where(
            ShoppingState.user_id == ctx.user_id, ShoppingState.week == week
        )
    ).all()
    return {r.ingredient_id: r for r in rows}


def item_states(rows: dict[str, ShoppingState]) -> dict[str, ItemState]:
    return {
        k: ItemState(
            checked=r.checked,
            checked_amount=float(r.checked_amount) if r.checked_amount is not None else None,
            at_home=r.at_home,
            buy_staple=r.buy_staple,
            client_ts=r.client_ts,
        )
        for k, r in rows.items()
    }


def cook_needs(
    ctx: Ctx, vs: Sequence[EntryView], days: set[date], logs: dict[tuple[date, str], MealLog]
) -> list[CookNeed]:
    """Cook entries in the selected days; slots logged skipped/other on past days are skipped."""
    out = []
    for v in vs:
        r = v.row
        if r.kind != "cook" or r.date not in days or r.recipe_id not in ctx.catalog.recipes:
            continue
        lg = logs.get(v.key)
        if r.date < ctx.today and lg is not None and lg.status in ("skipped", "other"):
            continue
        out.append(CookNeed(r.recipe_id, v.cook_portions, r.date))
    return out


def week_dates(week: str) -> list[date]:
    monday = parse_week(week)
    return [monday + timedelta(days=i) for i in range(7)]


def this_week(ctx: Ctx) -> str:
    return iso_week(ctx.today)
