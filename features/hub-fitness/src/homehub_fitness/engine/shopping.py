"""Shopping list and shop totals. Pure: plan rows and states in, list out."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from homehub_fitness.catalog.model import Catalog, Ingredient
from homehub_fitness.engine.nutrition import batch_amounts
from homehub_fitness.engine.packs import NOTHING, Buy, buy
from homehub_fitness.engine.prices import PriceObs, Resolved, pack_price, resolve
from homehub_fitness.engine.units import lt_key, pack_label, q

LEFTOVER_WARN_SHARE = 0.25


@dataclass(frozen=True)
class CookNeed:
    """One cook entry in the selected days: its batch feeds ``cook_portions`` servings."""

    recipe_id: str
    cook_portions: float
    day: date


@dataclass(frozen=True)
class ItemState:
    checked: bool = False
    checked_amount: float | None = None
    at_home: bool = False
    buy_staple: bool = False
    client_ts: int = 0


@dataclass
class PriceBook:
    """Resolves prices per (ingredient, shop) once per request."""

    catalog: Catalog
    day: date
    rows: Mapping[str, Sequence[PriceObs]]
    cache: dict[tuple[str, str], Resolved] = field(default_factory=dict)

    def resolved(self, ing: Ingredient, shop_id: str) -> Resolved:
        key = (ing.id, shop_id)
        hit = self.cache.get(key)
        if hit is None:
            hit = resolve(self.catalog, ing, shop_id, self.day, list(self.rows.get(ing.id, ())))
            self.cache[key] = hit
        return hit

    def table(self, ing: Ingredient, shop_id: str) -> tuple[float, dict[float, float]]:
        r = self.resolved(ing, shop_id)
        return r.unit_price, {p.amount: pack_price(ing, p, r) for p in ing.packs}

    def buy(self, ing: Ingredient, need: float, shop_id: str) -> Buy:
        unit_price, packs = self.table(ing, shop_id)
        return buy(ing, need, unit_price, packs)


@dataclass
class Item:
    ingredient: Ingredient
    need: float
    buy: Buy
    resolved: Resolved | None
    used_in: list[str]
    state: ItemState
    checked: bool
    grew_by: float | None
    no_longer_needed: bool
    available: bool

    @property
    def cost(self) -> float:
        return self.buy.cost

    @property
    def leftover_warn(self) -> bool:
        if not self.ingredient.perishable or self.buy.leftover <= 0:
            return False
        unit = max((a for a, _ in self.buy.packs), default=self.ingredient.loose_step or 0)
        return bool(unit) and self.buy.leftover >= LEFTOVER_WARN_SHARE * unit


@dataclass
class ShopTotal:
    shop_id: str
    total: float
    elsewhere: int
    cheapest: bool = False
    about_same: bool = False


@dataclass
class ShoppingList:
    shop_id: str
    items: list[Item]  # to buy (including checked and no-longer-needed), section/LT order
    cupboard: list[Item]
    at_home: list[Item]
    total: float
    estimate_share: float
    shops: list[ShopTotal]

    def sections(self, order: Sequence[str]) -> list[tuple[str, list[Item]]]:
        out = []
        for sec in order:
            rows = [i for i in self.items if i.ingredient.section == sec]
            if rows:
                out.append((sec, rows))
        return out


def needs_by_ingredient(c: Catalog, cooks: Sequence[CookNeed]) -> dict[str, float]:
    """Rounded batch amounts (what the recipe page shows), summed per ingredient."""
    need: dict[str, float] = {}
    for ck in sorted(cooks, key=lambda x: (x.day, x.recipe_id)):
        recipe = c.recipes[ck.recipe_id]
        for ing_id, amount in batch_amounts(c, recipe, ck.cook_portions):
            need[ing_id] = need.get(ing_id, 0.0) + amount
    return need


def used_in(c: Catalog, cooks: Sequence[CookNeed]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for ck in sorted(cooks, key=lambda x: (x.day, x.recipe_id)):
        recipe = c.recipes[ck.recipe_id]
        for ing_id in recipe.per_serving:
            names = out.setdefault(ing_id, [])
            if recipe.short_en not in names:
                names.append(recipe.short_en)
    return out


def is_available(ing: Ingredient, shop_id: str, overrides: Mapping[tuple[str, str], bool]) -> bool:
    return overrides.get((ing.id, shop_id), shop_id in ing.shops)


def build(
    c: Catalog,
    cooks: Sequence[CookNeed],
    states: Mapping[str, ItemState],
    shop_id: str,
    preferred: Sequence[str],
    book: PriceBook,
    availability: Mapping[tuple[str, str], bool],
) -> ShoppingList:
    need = needs_by_ingredient(c, cooks)
    uses = used_in(c, cooks)
    ids = set(need) | {i for i, s in states.items() if s.checked or s.at_home or s.buy_staple}
    items: list[Item] = []
    cupboard: list[Item] = []
    at_home: list[Item] = []
    for ing_id in ids:
        ing = c.ingredients.get(ing_id)
        if ing is None:
            continue
        n = q(need.get(ing_id, 0.0))
        st = states.get(ing_id, ItemState())
        if n <= 0 and not st.checked:
            continue  # only state, nothing needed: nothing to show
        if ing.staple:
            b = book.buy(ing, n, shop_id) if st.buy_staple and n > 0 else NOTHING
            res = book.resolved(ing, shop_id) if st.buy_staple else None
            row = Item(ing, n, b, res, uses.get(ing_id, []), st, st.checked, None, False, True)
            if n > 0:
                cupboard.append(row)
            continue
        if st.at_home:
            if n > 0:
                at_home.append(Item(ing, n, NOTHING, None, uses.get(ing_id, []), st, False, None,
                                    False, True))  # fmt: skip
            continue
        b = book.buy(ing, n, shop_id) if n > 0 else NOTHING
        checked = st.checked
        grew = None
        if checked and st.checked_amount is not None and n > st.checked_amount + 1e-9:
            checked = False
            grew = q(n - st.checked_amount)
        items.append(
            Item(
                ingredient=ing,
                need=n,
                buy=b,
                resolved=book.resolved(ing, shop_id) if n > 0 else None,
                used_in=uses.get(ing_id, []),
                state=st,
                checked=checked,
                grew_by=grew,
                no_longer_needed=n <= 0,
                available=is_available(ing, shop_id, availability),
            )
        )
    order = {s.id: n for n, s in enumerate(c.meta.sections)}
    items.sort(key=lambda i: (order[i.ingredient.section], lt_key(i.ingredient.name_lt)))
    cupboard.sort(key=lambda i: lt_key(i.ingredient.name_lt))
    at_home.sort(key=lambda i: (order[i.ingredient.section], lt_key(i.ingredient.name_lt)))
    priced = [i for i in items if i.need > 0] + [i for i in cupboard if i.state.buy_staple]
    total = q(sum(i.cost for i in priced))
    est = sum(i.cost for i in priced if i.resolved is not None and i.resolved.source == "estimate")
    shops = shop_totals(c, priced, preferred, book, availability)
    return ShoppingList(
        shop_id=shop_id,
        items=items,
        cupboard=cupboard,
        at_home=at_home,
        total=round(total, 2),
        estimate_share=round(est / total, 2) if total > 0 else 0.0,
        shops=shops,
    )


def shop_totals(
    c: Catalog,
    priced: Sequence[Item],
    preferred: Sequence[str],
    book: PriceBook,
    availability: Mapping[tuple[str, str], bool],
) -> list[ShopTotal]:
    out: list[ShopTotal] = []
    for shop in preferred:
        total = 0.0
        elsewhere = 0
        for item in priced:
            ing = item.ingredient
            if is_available(ing, shop, availability):
                total += book.buy(ing, item.need, shop).cost
                continue
            others = [s for s in preferred if s != shop and is_available(ing, s, availability)]
            if others:
                total += min(book.buy(ing, item.need, s).cost for s in others)
                elsewhere += 1
            else:
                total += book.buy(ing, item.need, shop).cost
        out.append(ShopTotal(shop, round(total, 2), elsewhere))
    rank = {s: n for n, s in enumerate(preferred)}
    out.sort(key=lambda t: (t.total, rank[t.shop_id]))
    if len(out) >= 2:
        first, second = out[0], out[1]
        if second.total - first.total >= max(1.00, 0.03 * first.total) - 1e-9:
            first.cheapest = True
        else:
            first.about_same = True
    return out


def pack_lines(item: Item) -> list[dict[str, object]]:
    unit = item.ingredient.unit
    return [
        {"amount": amount, "count": count, "label": pack_label(amount, unit)}
        for amount, count in item.buy.packs
    ]
