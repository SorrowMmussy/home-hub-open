"""Price resolution: owner price, importer observation, catalog estimate."""

from dataclasses import dataclass
from datetime import date, timedelta

from homehub_fitness.catalog.model import Catalog, Ingredient, Pack

OBSERVED_MAX_AGE_DAYS = 14


@dataclass(frozen=True)
class PriceObs:
    """A ``fitness_prices`` row, as plain data. ``shop_id`` None = any shop."""

    ingredient_id: str
    shop_id: str | None
    source: str  # "owner" | "import:<name>"
    unit_price: float  # EUR per kg / l / pc
    observed_on: date
    valid_to: date | None = None
    is_promo: bool = False


@dataclass(frozen=True)
class ChainStep:
    step: str
    value: float | None
    used: bool


@dataclass(frozen=True)
class Resolved:
    unit_price: float
    source: str  # owner | observed | estimate
    as_of: date
    factor: float  # shop factor x season factor (estimates only; 1 otherwise)
    chain: tuple[ChainStep, ...]


def season_factor(c: Catalog, ing: Ingredient, d: date) -> float:
    months = ing.seasonal_months
    if not months or ing.in_season_price_factor is None:
        return 1.0
    if d.month in months and c.meta.prices_as_of.month not in months:
        return ing.in_season_price_factor
    return 1.0


def resolve(
    c: Catalog, ing: Ingredient, shop_id: str, d: date, rows: list[PriceObs] | tuple[PriceObs, ...]
) -> Resolved:
    """``rows`` are this ingredient's price rows (owner rows already limited to the user)."""
    owner_shop = [r for r in rows if r.source == "owner" and r.shop_id == shop_id]
    owner_any = [r for r in rows if r.source == "owner" and r.shop_id is None]
    observed = [
        r
        for r in rows
        if r.source.startswith("import:")
        and r.shop_id == shop_id
        and r.observed_on >= d - timedelta(days=OBSERVED_MAX_AGE_DAYS)
        and r.observed_on <= d
        and (r.valid_to is None or r.valid_to >= d)
    ]
    factor = c.shops[shop_id].price_factor * season_factor(c, ing, d)
    estimate = ing.price.mid * factor
    candidates: list[tuple[str, PriceObs | None]] = [
        ("owner_shop", _newest(owner_shop)),
        ("owner_any", _newest(owner_any)),
        ("observed", _newest(observed)),
    ]
    chain: list[ChainStep] = []
    chosen: Resolved | None = None
    for step, row in candidates:
        used = chosen is None and row is not None
        chain.append(ChainStep(step, row.unit_price if row else None, used))
        if used and row is not None:
            source = "observed" if step == "observed" else "owner"
            chosen = Resolved(row.unit_price, source, row.observed_on, 1.0, ())
    chain.append(ChainStep("estimate", round(estimate, 4), chosen is None))
    if chosen is None:
        chosen = Resolved(estimate, "estimate", c.meta.prices_as_of, factor, ())
    return Resolved(chosen.unit_price, chosen.source, chosen.as_of, chosen.factor, tuple(chain))


def _newest(rows: list[PriceObs]) -> PriceObs | None:
    if not rows:
        return None
    return max(rows, key=lambda r: (r.observed_on, r.unit_price))


def pack_price(ing: Ingredient, pack: Pack, resolved: Resolved) -> float:
    """Explicit pack prices (catalog sources only) x factors, else unit price x amount.

    In whole cents, as on a shelf label, so the list's rows add up to its total exactly.
    """
    if resolved.source == "estimate" and pack.price_min is not None and pack.price_max is not None:
        return round((pack.price_min + pack.price_max) / 2 * resolved.factor, 2)
    return round(resolved.unit_price * pack.amount / ing.price_divisor, 2)


def unit_price_from_pack(price_eur: float, amount: float, unit: str) -> float:
    """ "EUR 3.99 for 500 g" -> 7.98 a kg; pcs stay per piece."""
    divisor = 1.0 if unit == "pcs" else 1000.0
    return price_eur / amount * divisor
