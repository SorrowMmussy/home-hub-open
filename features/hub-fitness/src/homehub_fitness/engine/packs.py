"""Package rounding: the cheapest whole packs that cover a need."""

import math
from dataclasses import dataclass

from homehub_fitness.catalog.model import Ingredient
from homehub_fitness.engine.units import q

EPS = 1e-9


@dataclass(frozen=True)
class Buy:
    packs: tuple[tuple[float, int], ...]  # (pack amount, count), largest first
    bought: float
    cost: float
    leftover: float

    @property
    def waste_share(self) -> float:
        return self.leftover / self.bought if self.bought > 0 else 0.0


NOTHING = Buy((), 0.0, 0.0, 0.0)


def buy(ing: Ingredient, need: float, unit_price: float, pack_prices: dict[float, float]) -> Buy:
    """``pack_prices``: pack amount -> price at this shop (ignored for loose items).

    Minimise cost; ties: smaller leftover, fewer packs, larger pack. Exact by enumeration over
    the larger sizes, the smallest size fills the rest.
    """
    if need <= EPS:
        return NOTHING
    if ing.sold_loose and ing.loose_step:
        step = float(ing.loose_step)
        bought = math.ceil(need / step - EPS) * step
        # whole cents, as the shop's scale prints them
        return Buy((), bought, round(bought / ing.price_divisor * unit_price, 2), bought - need)
    sizes = sorted(pack_prices, reverse=True)
    prices = [pack_prices[x] for x in sizes]
    smallest = sizes[-1]
    best_key: tuple[float, float, int, tuple[int, ...]] | None = None
    best_full: tuple[int, ...] = ()

    def consider(full: tuple[int, ...]) -> None:
        nonlocal best_key, best_full
        cost = q(sum(n * p for n, p in zip(full, prices, strict=True)))
        bought = sum(n * x for n, x in zip(full, sizes, strict=True))
        # ties: smaller leftover, fewer packs, then more of the larger sizes
        key = (cost, q(bought - need), sum(full), tuple(-n for n in full))
        if best_key is None or key < best_key:
            best_key, best_full = key, full

    def fill(rest: float) -> int:
        return max(0, math.ceil(rest / smallest - EPS))

    if len(sizes) == 1:
        consider((fill(need),))
    elif len(sizes) == 2:
        for a in range(max(0, math.ceil(need / sizes[0] - EPS)) + 1):
            consider((a, fill(need - a * sizes[0])))
    else:
        for a in range(max(0, math.ceil(need / sizes[0] - EPS)) + 1):
            rest = need - a * sizes[0]
            for b in range(max(0, math.ceil(rest / sizes[1] - EPS)) + 1):
                consider((a, b, fill(rest - b * sizes[1])))
    if best_key is None:  # pragma: no cover
        raise RuntimeError("no pack combination")
    bought = sum(n * x for n, x in zip(best_full, sizes, strict=True))
    packs = tuple((x, n) for x, n in zip(sizes, best_full, strict=True) if n > 0)
    return Buy(packs, bought, best_key[0], bought - need)
