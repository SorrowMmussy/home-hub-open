"""Meal-plan generator and swap alternatives.

Deterministic: every loop runs in sorted order and the only randomness is ``SplitMix64(seed)``.
The objective is lexicographic: (days that miss macros, cents over budget, soft score S).

State is kept incrementally (day totals, ingredient needs, memoised pack costs, cook dates per
recipe), so evaluating a move touches at most two days and a few ingredients.
"""

import itertools
import math
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from homehub_fitness.catalog.model import Catalog, Nutrition, Recipe
from homehub_fitness.catalog.validate import diet_allows
from homehub_fitness.engine.packs import buy
from homehub_fitness.engine.rng import SplitMix64
from homehub_fitness.engine.units import display_amount

GENERATOR_VERSION = "mealplan-2"
PORTIONS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
SLOTS_BY_MEALS: dict[int, tuple[tuple[str, float], ...]] = {
    2: (("lunch", 0.45), ("dinner", 0.55)),
    3: (("breakfast", 0.25), ("lunch", 0.35), ("dinner", 0.40)),
    4: (("breakfast", 0.25), ("lunch", 0.30), ("snack", 0.15), ("dinner", 0.30)),
    5: (("breakfast", 0.20), ("snack1", 0.10), ("lunch", 0.30), ("snack", 0.10), ("dinner", 0.30)),
}
SLOT_POOL = {
    "breakfast": "breakfast",
    "snack1": "snack",
    "lunch": "main",
    "snack": "snack",
    "dinner": "main",
}
CONSTRUCT_ORDER = ("dinner", "lunch", "breakfast", "snack1", "snack")
MAX_LEFTOVERS = 4
TOP_CANDIDATES = 25
MOVE_CANDIDATES = 12
STALL_LIMIT = 150
PORTION_WINDOW = 0.5  # construction prices portions within this of the day-best one
KCAL_MISS = 0.10
PROTEIN_MISS = -0.10
FIBRE_GOAL = 25.0
# Pack costs across requests (buy() is pure): key = everything buy() reads, plus the need.
# A running Hub regenerates with the same prices, so most lookups hit. Cleared when full.
_PACK_COSTS: dict[tuple[object, ...], tuple[float, float]] = {}
_PACK_COSTS_MAX = 200_000


@dataclass(frozen=True)
class Weights:
    kcal: float = 400
    kcal_out: float = 4000
    prot_short: float = 600
    prot_over: float = 50
    fat: float = 100
    fibre: float = 0.2
    cost: float = 15
    waste: float = 2
    repeat_near: float = 6
    repeat_many: float = 10
    season: float = 1.5
    prep: float = 0.15
    noise: float = 0.5


DEFAULT_WEIGHTS = Weights()


@dataclass(frozen=True)
class FixedEntry:
    """An entry the generator must keep: locked, logged, or on a day that is not planned.

    ``nutrition`` overrides the recipe's numbers for logged slots (eaten = the snapshot,
    other = what was logged, skipped = zero). ``buys`` = its recipe still needs shopping.
    """

    kind: str  # cook | leftover
    recipe_id: str | None
    portion: float
    leftover_of: str | None = None  # slot key "YYYY-MM-DD.slot" of the cook entry
    locked: bool = False
    nutrition: Nutrition | None = None
    buys: bool = True


@dataclass(frozen=True)
class PlanEntry:
    day: date
    slot: str
    kind: str
    recipe_id: str | None
    portion: float
    leftover_of: tuple[date, str] | None
    locked: bool
    fixed: bool


@dataclass
class PlanInput:
    catalog: Catalog
    kcal: float
    protein: float
    fat: float
    meals_per_day: int
    week_dates: list[date]
    plan_dates: list[date]
    diet: str
    weekly_budget: float
    # (unit price per kg/l/pc, {pack amount: price}) per ingredient at the reference shop
    prices: dict[str, tuple[float, dict[float, float]]]
    month: int
    seed: int
    fixed: dict[tuple[date, str], FixedEntry] = field(default_factory=dict)
    extras: dict[date, Nutrition] = field(default_factory=dict)
    exclude_groups: frozenset[str] = frozenset()
    exclude_ingredients: frozenset[str] = frozenset()
    max_cook_min: int = 30
    meal_prep: bool = True
    allow_repeats: bool = False
    at_home: frozenset[str] = frozenset()
    iterations: int = 600
    weights: Weights = DEFAULT_WEIGHTS


@dataclass
class PlanResult:
    entries: list[PlanEntry]
    key: tuple[int, int, float]
    cost: float
    waste: float
    warnings: list[dict[str, object]]
    seed: int
    generator_version: str = GENERATOR_VERSION
    used_baseline: bool = False
    baseline_key: tuple[int, int, float] | None = None


Key = tuple[int, int, float]
# An entry inside the search: (recipe index, portion, kind, link position or -1)
Ent = tuple[int, float, str, int]


def slot_key(d: date, slot: str) -> str:
    return f"{d.isoformat()}.{slot}"


def recipe_pool(
    c: Catalog,
    pool: str,
    diet: str,
    exclude_groups: frozenset[str],
    exclude_ingredients: frozenset[str],
    max_cook_min: int,
) -> list[Recipe]:
    """Recipes allowed in a slot pool (hard filters), sorted by id."""
    out = []
    for r in sorted(c.recipes.values(), key=lambda x: x.id):
        if r.retired or not r.easy or r.side or r.active_min > max_cook_min:
            continue
        if not diet_allows(diet, r.diet) or r.groups & exclude_groups:
            continue
        if any(i.id in exclude_ingredients for i in r.ingredients):
            continue
        if pool == "main" and not r.is_main:
            continue
        if pool in ("breakfast", "snack") and pool not in r.meal_types:
            continue
        out.append(r)
    return out


def recipe_allowed(
    r: Recipe,
    diet: str,
    exclude_groups: frozenset[str],
    exclude_ingredients: frozenset[str],
) -> bool:
    return (
        diet_allows(diet, r.diet)
        and not r.groups & exclude_groups
        and not any(i.id in exclude_ingredients for i in r.ingredients)
    )


class _Search:
    """The incremental state of one plan under one set of weights.

    Nutrition is per entry (exact per-serving vectors x portion). Shopping need is per cook
    batch: a cook entry buys the rounded batch amounts for ``cook_portions`` = its own portion +
    its leftover's, exactly as the shopping list counts them, so the generator's cost equals
    the list's total for the same days.
    """

    def __init__(
        self,
        inp: PlanInput,
        weights: Weights,
        construction: bool,
        cost_memo: dict[tuple[int, int], tuple[float, float]] | None = None,
    ) -> None:
        c = inp.catalog
        self.inp = inp
        self.w = weights
        self.slots = [s for s, _ in SLOTS_BY_MEALS[inp.meals_per_day]]
        self.share = dict(SLOTS_BY_MEALS[inp.meals_per_day])
        self.ns = len(self.slots)
        self.slot_bs = [SLOT_POOL[s] != "main" for s in self.slots]
        self.slot_share = [self.share[s] for s in self.slots]
        self.dates = inp.week_dates
        self.day_index = {d: i for i, d in enumerate(self.dates)}
        plan_set = set(inp.plan_dates)
        self.planned = [d in plan_set for d in self.dates]
        self.recipes = sorted(c.recipes.values(), key=lambda r: r.id)
        self.rindex = {r.id: i for i, r in enumerate(self.recipes)}
        rng = SplitMix64(inp.seed)
        noise = [rng.random() for _ in self.recipes]  # once per recipe, catalog order
        self.rng = rng
        ing_ids = sorted(c.ingredients)
        self.iindex = {i: n for n, i in enumerate(ing_ids)}
        self.ing_objs = [c.ingredients[i] for i in ing_ids]
        self.nut: list[tuple[float, float, float, float]] = []
        self.per_serving: list[list[tuple[int, float, str]]] = []
        self.cook_const: list[float] = []
        self.fridge: list[int] = []
        for n, r in enumerate(self.recipes):
            v = r.nutrition
            self.nut.append((v.kcal, v.protein, v.fat, v.fibre))
            self.per_serving.append(
                [
                    (self.iindex[i], a, c.ingredients[i].unit)
                    for i, a in r.per_serving.items()
                    if not c.ingredients[i].staple and i not in inp.at_home
                ]
            )
            self.cook_const.append(
                weights.prep * max(0, r.active_min - 15)
                - weights.season * r.season_share[inp.month - 1]
                + weights.noise * noise[n]
            )
            self.fridge.append(r.fridge_days)
        self.batch_memo: dict[tuple[int, float], list[tuple[int, float]]] = {}
        # pack costs depend only on prices: one memo is shared by every search of a request
        self.cost_memo = cost_memo if cost_memo is not None else {}
        nplanned = sum(self.planned)
        budget_days = inp.weekly_budget * nplanned / 7 if nplanned else 0.0
        self.budget_days = budget_days if budget_days > 0 else 1.0
        self.k_t = inp.kcal
        self.p_t = inp.protein
        self.f_t = 0.75 * inp.fat
        npos = 7 * self.ns
        self.entries: list[Ent | None] = [None] * npos
        self.fixed = [False] * npos
        self.override: list[tuple[float, float, float, float] | None] = [None] * npos
        self.buys = [True] * npos
        self.leftover_at: list[int] = [-1] * npos
        self.day_tot = [[0.0, 0.0, 0.0, 0.0] for _ in range(7)]
        self.frac = [0.0 if construction else 1.0] * 7
        self.need: dict[int, float] = {}
        self.cost_i: dict[int, float] = {}
        self.waste_i: dict[int, float] = {}
        self.cook_days: dict[int, list[tuple[int, bool]]] = {}
        self.rep_term: dict[int, float] = {}
        self.cook_sum = 0.0
        self.leftovers = 0
        self.construction = construction
        self.cost = 0.0
        self.waste = 0.0
        self.day_term = [0.0] * 7
        self.day_miss = [0] * 7
        self.term_sum = 0.0
        self.miss_sum = 0
        self.rep_sum = 0.0
        for xd, extra in inp.extras.items():
            if xd in self.day_index:
                t = self.day_tot[self.day_index[xd]]
                t[0] += extra.kcal
                t[1] += extra.protein
                t[2] += extra.fat
                t[3] += extra.fibre
        self._load_fixed()
        for d in range(7):
            self.day_term[d], self.day_miss[d] = self._day(d, self.day_tot[d], self.frac[d])
        self.term_sum = sum(self.day_term)
        self.miss_sum = sum(self.day_miss)

    # --- positions -------------------------------------------------------------------------
    def pos(self, d: int, slot: str) -> int:
        return d * self.ns + self.slots.index(slot)

    def pos_day(self, p: int) -> int:
        return p // self.ns

    def pos_slot(self, p: int) -> str:
        return self.slots[p % self.ns]

    def is_bs(self, p: int) -> bool:
        return self.slot_bs[p % self.ns]

    # --- loading ---------------------------------------------------------------------------
    def _load_fixed(self) -> None:
        fixed = self.inp.fixed
        for (d, slot), fe in fixed.items():
            if fe.kind == "leftover" and fe.leftover_of:
                cd, cs = fe.leftover_of.split(".")
                if (date.fromisoformat(cd), cs) not in fixed:
                    raise ValueError(f"leftover {d} {slot} without its fixed cook entry")
        later: list[tuple[int, Ent]] = []
        construction, self.construction = self.construction, False  # frac is set here
        for key, fe in sorted(fixed.items()):
            d, slot = key
            if d not in self.day_index or slot not in self.slots:
                continue
            di = self.day_index[d]
            p = self.pos(di, slot)
            self.fixed[p] = True
            if self.planned[di]:
                self.frac[di] = min(1.0, self.frac[di] + self.share[slot])
            if fe.nutrition is not None:
                n = fe.nutrition
                self.override[p] = (n.kcal, n.protein, n.fat, n.fibre)
            self.buys[p] = fe.buys
            if fe.recipe_id is None or fe.recipe_id not in self.rindex:
                ov = self.override[p]
                if ov is not None:
                    t = self.day_tot[di]
                    for j in range(4):
                        t[j] += ov[j]
                continue
            link = -1
            if fe.kind == "leftover" and fe.leftover_of:
                cd, cs = fe.leftover_of.split(".")
                link = self.pos(self.day_index[date.fromisoformat(cd)], cs)
            e: Ent = (self.rindex[fe.recipe_id], fe.portion, fe.kind, link)
            if fe.kind == "leftover":
                later.append((p, e))
            else:
                self._run([(p, e)], True, None)
        for p, e in later:
            self._run([(p, e)], True, None)
        self.construction = construction

    # --- scoring ---------------------------------------------------------------------------
    def _day(self, d: int, t: list[float], frac: float) -> tuple[float, int]:
        if not self.planned[d] or frac <= 0:
            return 0.0, 0
        w = self.w
        k_t = self.k_t * frac
        p_t = self.p_t * frac
        f_t = self.f_t * frac
        e_k = (t[0] - k_t) / k_t
        e_p = (t[1] - p_t) / p_t
        term = w.kcal * e_k * e_k
        a = e_k if e_k >= 0 else -e_k
        if a > KCAL_MISS:
            term += w.kcal_out * (a - KCAL_MISS)
        if e_p < 0:
            term += w.prot_short * e_p * e_p
        elif e_p > 0.25:
            term += w.prot_over * (e_p - 0.25) ** 2
        if t[2] < f_t:
            x = (f_t - t[2]) / f_t
            term += w.fat * x * x
        fib = FIBRE_GOAL * frac - t[3]
        if fib > 0:
            term += w.fibre * fib
        miss = 1 if (a > KCAL_MISS + 1e-9 or e_p < PROTEIN_MISS - 1e-9) else 0
        return term, miss

    def batch(self, r: int, cp: float) -> list[tuple[int, float]]:
        """Rounded amounts of a cook batch, cost-relevant ingredients only."""
        key = (r, cp)
        hit = self.batch_memo.get(key)
        if hit is None:
            hit = [(i, display_amount(a * cp, unit)) for i, a, unit in self.per_serving[r]]
            self.batch_memo[key] = hit
        return hit

    def _ing_cost(self, i: int, need: float) -> tuple[float, float]:
        if need <= 1e-9:
            return 0.0, 0.0
        n = math.ceil(need - 1e-9)
        hit = self.cost_memo.get((i, n))
        if hit is not None:
            return hit
        ing = self.ing_objs[i]
        unit_price, packs = self.inp.prices[ing.id]
        gkey = (
            ing.id, ing.unit, ing.sold_loose, ing.loose_step, ing.perishable,
            unit_price, tuple(packs.items()), n,
        )  # fmt: skip
        out = _PACK_COSTS.get(gkey)
        if out is None:
            b = buy(ing, float(n), unit_price, packs)
            waste = b.cost * b.waste_share if ing.perishable else 0.0
            out = (b.cost, waste)
            if len(_PACK_COSTS) >= _PACK_COSTS_MAX:
                _PACK_COSTS.clear()
            _PACK_COSTS[gkey] = out
        self.cost_memo[(i, n)] = out
        return out

    def _rep(self, events: list[tuple[int, bool]]) -> float:
        if len(events) < 2:
            return 0.0
        ev = sorted(events)
        near = 0.0
        for (d0, _), (d1, bs) in itertools.pairwise(ev):
            if d1 - d0 <= 2:
                near += 1 / 3 if bs else 1.0
        cap = 3 if all(bs for _, bs in ev) else 2
        many = max(0, len(ev) - cap)
        return self.w.repeat_near * near + self.w.repeat_many * many

    def key_of(self, miss: int, cost: float, s: float) -> Key:
        over = cost - self.budget_days
        return (miss, round(over * 100) if over > 0 else 0, round(s, 6))

    def current_key(self) -> Key:
        s = (
            self.term_sum
            + self.cook_sum
            + self.w.cost * self.cost / self.budget_days
            + self.w.waste * self.waste
            + self.rep_sum
        )
        return self.key_of(self.miss_sum, self.cost, s)

    def batch_counts(self, p: int) -> bool:
        return self.buys[p] and self.planned[p // self.ns]

    def cook_portions(self, p: int) -> float:
        e = self.entries[p]
        if e is None:
            return 0.0
        lo = self.leftover_at[p]
        le = self.entries[lo] if lo >= 0 else None
        return e[1] + (le[1] if le is not None else 0.0)

    # --- evaluation of a change set --------------------------------------------------------
    def evaluate(
        self, changes: list[tuple[int, Ent | None]], bound: Key | None = None
    ) -> Key | None:
        """The key after ``changes``, or None when it cannot beat ``bound``."""
        return self._run(changes, False, bound)

    def eval_add(self, p: int, r: int, portion: float, bound: Key | None) -> Key | None:
        """Fast path of ``evaluate`` for a cook entry placed in an empty slot (construction)."""
        ns = self.ns
        d = p // ns
        t = self.day_tot[d]
        v = self.nut[r]
        nt = [t[0] + v[0] * portion, t[1] + v[1] * portion, t[2] + v[2] * portion,
              t[3] + v[3] * portion]  # fmt: skip
        frac = self.frac[d] + (self.slot_share[p % ns] if self.construction else 0.0)
        term, miss = self._day(d, nt, frac if frac < 1.0 else 1.0)
        miss_total = self.miss_sum + miss - self.day_miss[d]
        if bound is not None and miss_total > bound[0]:
            return None
        dcost = 0.0
        dwaste = 0.0
        if self.buys[p] and self.planned[d]:
            need, cost_i, waste_i = self.need, self.cost_i, self.waste_i
            for i, a in self.batch(r, portion):
                cost, waste = self._ing_cost(i, need.get(i, 0.0) + a)
                dcost += cost - cost_i.get(i, 0.0)
                dwaste += waste - waste_i.get(i, 0.0)
        cost_total = self.cost + dcost
        if bound is not None and miss_total == bound[0]:
            over = cost_total - self.budget_days
            if (round(over * 100) if over > 0 else 0) > bound[1]:
                return None
        ev = self.cook_days.get(r)
        drep = 0.0
        if ev:
            drep = self._rep([*ev, (d, self.slot_bs[p % ns])]) - self.rep_term.get(r, 0.0)
        s = (
            self.term_sum
            + term
            - self.day_term[d]
            + self.cook_sum
            + self.cook_const[r]
            + self.w.cost * cost_total / self.budget_days
            + self.w.waste * (self.waste + dwaste)
            + self.rep_sum
            + drep
        )
        return self.key_of(miss_total, cost_total, s)

    def apply(self, changes: list[tuple[int, Ent | None]]) -> Key:
        key = self._run(changes, True, None)
        if key is None:  # pragma: no cover
            raise RuntimeError("inconsistent plan state")
        return key

    def _run(
        self, changes: list[tuple[int, Ent | None]], commit: bool, bound: Key | None
    ) -> Key | None:
        ns = self.ns
        entries = self.entries
        newmap = dict(changes)
        dday: dict[int, list[float]] = {}
        dfrac: dict[int, float] = {}
        cooks: set[int] = set()
        ev_changes: dict[int, list[tuple[int, int, bool]]] = {}
        dcook = 0.0
        for p, new in changes:
            old = entries[p]
            d = p // ns
            if self.construction and old is None and new is not None:
                dfrac[d] = dfrac.get(d, 0.0) + self.slot_share[p % ns]
            ov = self.override[p]
            for e, sign in ((old, -1.0), (new, 1.0)):
                if e is None:
                    continue
                r, portion, kind, link = e
                t = dday.get(d)
                if t is None:
                    t = dday[d] = [0.0, 0.0, 0.0, 0.0]
                if ov is not None:
                    v, k = ov, sign
                else:
                    v, k = self.nut[r], sign * portion
                t[0] += v[0] * k
                t[1] += v[1] * k
                t[2] += v[2] * k
                t[3] += v[3] * k
                if kind == "cook":
                    cooks.add(p)
                    ev_changes.setdefault(r, []).append((int(sign), d, self.slot_bs[p % ns]))
                    dcook += sign * self.cook_const[r]
                elif link >= 0:
                    cooks.add(link)
        # days first: a bound on the miss count prunes before any cost work
        dterm = 0.0
        dmiss = 0
        new_days: list[tuple[int, list[float], float, float, int]] = []
        for d, delta in dday.items():
            t = self.day_tot[d]
            nt = [t[0] + delta[0], t[1] + delta[1], t[2] + delta[2], t[3] + delta[3]]
            frac = self.frac[d] + dfrac.get(d, 0.0)
            if frac > 1.0:
                frac = 1.0
            term, miss = self._day(d, nt, frac)
            dterm += term - self.day_term[d]
            dmiss += miss - self.day_miss[d]
            new_days.append((d, nt, frac, term, miss))
        miss_total = self.miss_sum + dmiss
        if bound is not None and miss_total > bound[0]:
            return None
        # batches of the affected cook entries
        dneed: dict[int, float] = {}
        for c in cooks:
            old = entries[c]
            if old is not None and old[2] == "cook" and self.batch_counts(c):
                for i, a in self.batch(old[0], self.cook_portions(c)):
                    dneed[i] = dneed.get(i, 0.0) - a
            new = newmap.get(c, old)
            if new is not None and new[2] == "cook" and self.batch_counts(c):
                lo_p = 0.0
                lo = self.leftover_at[c]
                if lo >= 0:
                    le = newmap[lo] if lo in newmap else entries[lo]
                    if le is not None and le[2] == "leftover" and le[3] == c:
                        lo_p = le[1]
                for q, qe in changes:
                    if qe is not None and qe[2] == "leftover" and qe[3] == c and q != lo:
                        lo_p = qe[1]
                for i, a in self.batch(new[0], new[1] + lo_p):
                    dneed[i] = dneed.get(i, 0.0) + a
        dcost = 0.0
        dwaste = 0.0
        new_costs: list[tuple[int, float, float, float]] = []
        for i, dn in dneed.items():
            if -1e-9 < dn < 1e-9:
                continue
            n = self.need.get(i, 0.0) + dn
            cost, waste = self._ing_cost(i, n)
            dcost += cost - self.cost_i.get(i, 0.0)
            dwaste += waste - self.waste_i.get(i, 0.0)
            new_costs.append((i, n, cost, waste))
        cost_total = self.cost + dcost
        if bound is not None and miss_total == bound[0]:
            over = cost_total - self.budget_days
            if (round(over * 100) if over > 0 else 0) > bound[1]:
                return None
        drep = 0.0
        new_reps: list[tuple[int, list[tuple[int, bool]], float]] = []
        for r, chg in ev_changes.items():
            ev = list(self.cook_days.get(r, ()))
            for sign, d, bs in chg:
                if sign > 0:
                    ev.append((d, bs))
                else:
                    ev.remove((d, bs))
            term = self._rep(ev)
            drep += term - self.rep_term.get(r, 0.0)
            new_reps.append((r, ev, term))
        if not commit:
            s = (
                self.term_sum
                + dterm
                + self.cook_sum
                + dcook
                + self.w.cost * cost_total / self.budget_days
                + self.w.waste * (self.waste + dwaste)
                + self.rep_sum
                + drep
            )
            return self.key_of(miss_total, cost_total, s)
        for d, nt, frac, term, miss in new_days:
            self.day_tot[d] = nt
            self.frac[d] = frac
            self.day_term[d], self.day_miss[d] = term, miss
        for i, n, cost, waste in new_costs:
            self.need[i] = n
            self.cost_i[i] = cost
            self.waste_i[i] = waste
        for r, ev, term in new_reps:
            self.cook_days[r] = ev
            self.rep_term[r] = term
        for p, new in changes:
            old = entries[p]
            if old is not None and old[2] == "leftover":
                self.leftovers -= 1
                if old[3] >= 0 and self.leftover_at[old[3]] == p:
                    self.leftover_at[old[3]] = -1
            if old is not None and old[2] == "cook" and (new is None or new[2] != "cook"):
                self.leftover_at[p] = -1
        for p, new in changes:
            entries[p] = new
            if new is not None and new[2] == "leftover":
                self.leftovers += 1
                self.leftover_at[new[3]] = p
        self.cook_sum += dcook
        self.term_sum += dterm
        self.miss_sum = miss_total
        self.rep_sum += drep
        self.cost = cost_total
        self.waste += dwaste
        return self.current_key()

    # --- constraints -----------------------------------------------------------------------
    def cap_ok(self, r: int, p: int, replacing: Ent | None) -> bool:
        if self.inp.allow_repeats:
            return True
        ev = list(self.cook_days.get(r, ()))
        if replacing is not None and replacing[0] == r and replacing[2] == "cook":
            ev.remove((self.pos_day(p), self.is_bs(p)))
        # 3 cooks only when every one of them is a breakfast/snack (as _rep counts them)
        bs = self.is_bs(p) and all(b for _, b in ev)
        return len(ev) + 1 <= (3 if bs else 2)

    def leftover_source(self, p: int) -> int:
        """Cook position that could feed a leftover at lunch ``p`` (-1 if none)."""
        if not self.inp.meal_prep or self.pos_slot(p) != "lunch" or "dinner" not in self.slots:
            return -1
        d = self.pos_day(p)
        if d == 0 or not self.planned[d - 1]:
            return -1
        dp = self.pos(d - 1, "dinner")
        e = self.entries[dp]
        if e is None or e[2] != "cook" or self.fixed[dp] or self.fridge[e[0]] < 1:
            return -1
        if self.leftover_at[dp] >= 0 and self.leftover_at[dp] != p:
            return -1
        return dp

    def leftover_room(self, p: int) -> bool:
        cur = self.entries[p]
        held = 1 if cur is not None and cur[2] == "leftover" else 0
        return self.leftovers - held < MAX_LEFTOVERS

    def best_portion(self, p: int, r: int, frac: float = 1.0) -> float:
        """Portion that best fits the day's kcal and protein (day terms only; cheap)."""
        d = self.pos_day(p)
        t = list(self.day_tot[d])
        cur = self.entries[p]
        if cur is not None:
            v = self.nut[cur[0]]
            for j in range(4):
                t[j] -= v[j] * cur[1]
        v = self.nut[r]
        best, best_score = PORTIONS[0], math.inf
        for portion in PORTIONS:
            nt = [
                t[0] + v[0] * portion,
                t[1] + v[1] * portion,
                t[2] + v[2] * portion,
                t[3] + v[3] * portion,
            ]
            term, miss = self._day(d, nt, frac)
            score = miss * 1e6 + term
            if score < best_score - 1e-12:
                best, best_score = portion, score
        return best


@dataclass
class _Pools:
    by_slot: dict[str, list[int]]  # slot -> candidate recipe indexes (pre-ranked)
    by_id: dict[str, list[int]]  # the same candidates in recipe-id order (tie-breaks)
    warnings: list[dict[str, object]]
    allow_repeats: bool


def _pools(inp: PlanInput, s: _Search) -> _Pools:
    c = inp.catalog
    warnings: list[dict[str, object]] = []
    allow = inp.allow_repeats
    by_pool: dict[str, list[Recipe]] = {}
    for slot in s.slots:
        pool = SLOT_POOL[slot]
        if pool not in by_pool:
            by_pool[pool] = recipe_pool(
                c,
                pool,
                inp.diet,
                inp.exclude_groups,
                inp.exclude_ingredients,
                inp.max_cook_min,
            )
        recipes = by_pool[pool]
        if not recipes:
            warnings.append({"code": "no_recipes", "slot": slot})
        elif len(recipes) < 3:
            warnings.append({"code": "few_recipes", "slot": slot})
            allow = True
    by_slot: dict[str, list[int]] = {}
    for slot in s.slots:
        share = s.share[slot]
        k_t, p_t = inp.kcal * share, inp.protein * share
        ranked = []
        for r in by_pool[SLOT_POOL[slot]]:
            best = math.inf
            for portion in PORTIONS:
                e_k = (r.nutrition.kcal * portion - k_t) / k_t
                e_p = (r.nutrition.protein * portion - p_t) / p_t
                score = 400 * e_k * e_k + 600 * min(0.0, e_p) ** 2
                score += 50 * max(0.0, e_p - 0.25) ** 2
                best = min(best, score)
            ranked.append((round(best, 9), r.id))
        ranked.sort()
        by_slot[slot] = [s.rindex[rid] for _, rid in ranked[:TOP_CANDIDATES]]
    by_id = {k: sorted(v, key=lambda i: s.recipes[i].id) for k, v in by_slot.items()}
    return _Pools(by_slot, by_id, warnings, allow)


def _construct(s: _Search, pools: _Pools) -> None:
    order = sorted(
        (
            (CONSTRUCT_ORDER.index(slot), d, slot)
            for d in range(7)
            for slot in s.slots
            if s.planned[d]
        ),
    )
    for _, d, slot in order:
        p = s.pos(d, slot)
        if s.fixed[p] or s.entries[p] is not None:
            continue
        best: tuple[Key, str, int, float] | None = None
        best_changes: list[tuple[int, Ent | None]] = []
        for r in pools.by_id[slot]:
            if not s.cap_ok(r, p, None):
                continue
            rid = s.recipes[r].id
            for portion in _window(s, p, r, slot):
                k = s.eval_add(p, r, portion, best[0] if best else None)
                if k is None:
                    continue
                cand = (k, rid, 0, portion)
                if best is None or cand < best:
                    best, best_changes = cand, [(p, (r, portion, "cook", -1))]
        src = s.leftover_source(p)
        if src >= 0 and s.leftover_room(p):
            e = s.entries[src]
            if e is None:  # pragma: no cover
                raise RuntimeError("inconsistent plan state")
            rid = s.recipes[e[0]].id
            for portion in PORTIONS:
                ch: list[tuple[int, Ent | None]] = [(p, (e[0], portion, "leftover", src))]
                k = s.evaluate(ch, best[0] if best else None)
                if k is None:
                    continue
                cand = (k, rid, 1, portion)
                if best is None or cand < best:
                    best, best_changes = cand, ch
        if best_changes:
            s.apply(best_changes)


def _window(s: _Search, p: int, r: int, slot: str) -> tuple[float, ...]:
    """Portions worth pricing in construction: the day-best portion +/- 0.5 (5 of 7).

    Portions further away miss the (partial) day target by more than a step of 0.25 can buy
    back, so pricing them only costs time (about a third of construction).
    """
    frac = min(1.0, s.frac[s.pos_day(p)] + s.share[slot])
    best = s.best_portion(p, r, frac)
    return tuple(x for x in PORTIONS if abs(x - best) <= PORTION_WINDOW + 1e-9)


def _moves(s: _Search, p: int, pools: _Pools) -> list[list[tuple[int, Ent | None]]]:
    cur = s.entries[p]
    if cur is None:
        return []
    slot = s.pos_slot(p)
    moves: list[list[tuple[int, Ent | None]]] = []
    lo = s.leftover_at[p] if cur[2] == "cook" else -1
    for r in pools.by_slot[slot][:MOVE_CANDIDATES]:
        if r == cur[0] and cur[2] == "cook":
            continue
        if not s.cap_ok(r, p, cur):
            continue
        portion = s.best_portion(p, r)
        ch: list[tuple[int, Ent | None]] = [(p, (r, portion, "cook", -1))]
        if lo >= 0:
            if s.fridge[r] < 1:
                continue
            le = s.entries[lo]
            if le is None:  # pragma: no cover
                raise RuntimeError("inconsistent plan state")
            ch.append((lo, (r, le[1], "leftover", p)))
        moves.append(ch)
    for dp in (-0.25, 0.25):
        portion = round(cur[1] + dp, 2)
        if PORTIONS[0] <= portion <= PORTIONS[-1]:
            moves.append([(p, (cur[0], portion, cur[2], cur[3]))])
    if cur[2] == "cook":
        src = s.leftover_source(p)
        if src >= 0 and s.leftover_room(p):
            e = s.entries[src]
            if e is None:  # pragma: no cover
                raise RuntimeError("inconsistent plan state")
            portion = s.best_portion(p, e[0])
            moves.append([(p, (e[0], portion, "leftover", src))])
    return moves


def _improve(s: _Search, pools: _Pools, iterations: int) -> None:
    unfixed = [
        p
        for p in range(len(s.entries))
        if s.planned[s.pos_day(p)] and not s.fixed[p] and s.entries[p] is not None
    ]
    if not unfixed:
        return
    key = s.current_key()
    stall = 0
    for _ in range(iterations):
        p = unfixed[s.rng.randrange(len(unfixed))]
        best: Key | None = None
        best_move: list[tuple[int, Ent | None]] = []
        for move in _moves(s, p, pools):
            k = s.evaluate(move, best or key)
            if k is not None and (best is None or k < best):
                best, best_move = k, move
        if best is not None and best < key:
            key = s.apply(best_move)
            stall = 0
        else:
            stall += 1
            if stall >= STALL_LIMIT:
                break


def _polish(s: _Search) -> None:
    key = s.current_key()
    for d in range(7):
        if not s.planned[d]:
            continue
        for _ in range(3):
            changed = False
            for slot in s.slots:
                p = s.pos(d, slot)
                cur = s.entries[p]
                if cur is None or s.fixed[p]:
                    continue
                for dp in (-0.25, 0.25):
                    portion = round(cur[1] + dp, 2)
                    if not PORTIONS[0] <= portion <= PORTIONS[-1]:
                        continue
                    move: list[tuple[int, Ent | None]] = [(p, (cur[0], portion, cur[2], cur[3]))]
                    k = s.evaluate(move, key)
                    if k is not None and k < key:
                        key = s.apply(move)
                        cur = s.entries[p]
                        if cur is None:  # pragma: no cover
                            raise RuntimeError("inconsistent plan state")
                        changed = True
            if not changed:
                break


def _rescore(
    inp: PlanInput, entries: list[Ent | None], weights: Weights, memo: dict[Any, Any]
) -> Key:
    s = _Search(inp, weights, construction=False, cost_memo=memo)
    changes = [(p, e) for p, e in enumerate(entries) if not s.fixed[p] and e is not None]
    # leftovers after their cook entries
    changes.sort(key=lambda pe: 1 if pe[1] is not None and pe[1][2] == "leftover" else 0)
    for p, e in changes:
        s.apply([(p, e)])
    return s.current_key()


def generate(inp: PlanInput) -> PlanResult:
    memo: dict[tuple[int, int], tuple[float, float]] = {}
    plan = _Search(inp, inp.weights, construction=True, cost_memo=memo)
    pools = _pools(inp, plan)
    if pools.allow_repeats != inp.allow_repeats:
        inp = replace(inp, allow_repeats=True)
        plan = _Search(inp, inp.weights, construction=True, cost_memo=memo)
    _construct(plan, pools)
    plan.construction = False
    plan_final = _finish(inp, plan, inp.weights, memo)
    _improve(plan_final, pools, inp.iterations)
    _polish(plan_final)
    key = plan_final.current_key()
    base_w = replace(inp.weights, cost=inp.weights.cost * 10, noise=0.0)
    base = _Search(inp, base_w, construction=True, cost_memo=memo)
    _construct(base, pools)
    base_key = _rescore(inp, base.entries, inp.weights, memo)
    chosen = plan_final
    used_baseline = False
    if base_key < key:
        chosen = _finish(inp, base, inp.weights, memo)
        key = chosen.current_key()
        used_baseline = True
    warnings = list(pools.warnings)
    miss_days = [chosen.dates[d].isoformat() for d in range(7) if chosen.day_miss[d]]
    if miss_days:
        warnings.append({"code": "miss_days", "value": len(miss_days), "days": miss_days})
    over = max(0.0, chosen.cost - chosen.budget_days)
    if key[1] > 0:
        warnings.append({"code": "over_budget_eur", "value": round(over, 2)})
    return PlanResult(
        entries=_entries(chosen),
        key=key,
        cost=round(chosen.cost, 2),
        waste=round(chosen.waste, 2),
        warnings=warnings,
        seed=inp.seed,
        used_baseline=used_baseline,
        baseline_key=base_key,
    )


def _finish(
    inp: PlanInput, s: _Search, weights: Weights, memo: dict[Any, Any] | None = None
) -> _Search:
    """Re-create a search in normal (full-day) mode holding the same entries."""
    out = _Search(inp, weights, construction=False, cost_memo=memo)
    changes = [(p, e) for p, e in enumerate(s.entries) if not out.fixed[p] and e is not None]
    changes.sort(key=lambda pe: 1 if pe[1] is not None and pe[1][2] == "leftover" else 0)
    for p, e in changes:
        out.apply([(p, e)])
    return out


def _entries(s: _Search) -> list[PlanEntry]:
    out: list[PlanEntry] = []
    for p, e in enumerate(s.entries):
        d = s.pos_day(p)
        slot = s.pos_slot(p)
        fe = s.inp.fixed.get((s.dates[d], slot))
        if e is None:
            if fe is not None:
                out.append(
                    PlanEntry(
                        s.dates[d], slot, fe.kind, fe.recipe_id, fe.portion, None, fe.locked, True
                    )
                )
            continue
        r, portion, kind, link = e
        lo = (s.dates[s.pos_day(link)], s.pos_slot(link)) if kind == "leftover" else None
        out.append(
            PlanEntry(
                day=s.dates[d],
                slot=slot,
                kind=kind,
                recipe_id=s.recipes[r].id,
                portion=portion,
                leftover_of=lo,
                locked=fe.locked if fe else False,
                fixed=s.fixed[p],
            )
        )
    return out


# --- alternatives ---------------------------------------------------------------------


@dataclass(frozen=True)
class Alternative:
    recipe_id: str
    portion: float
    kcal: float
    protein: float
    active_min: int
    delta_cost: float
    reason_code: str
    reason: str
    key: Key


def plan_state(inp: PlanInput, entries: Iterable[PlanEntry]) -> _Search:
    """A search state holding an existing plan, every entry free unless ``inp.fixed`` says so."""
    s = _Search(inp, inp.weights, construction=False)
    rows = sorted(entries, key=lambda e: 1 if e.kind == "leftover" else 0)
    for e in rows:
        if e.recipe_id is None or e.day not in s.day_index or e.slot not in s.slots:
            continue
        p = s.pos(s.day_index[e.day], e.slot)
        if s.fixed[p]:
            continue
        link = -1
        if e.kind == "leftover" and e.leftover_of:
            link = s.pos(s.day_index[e.leftover_of[0]], e.leftover_of[1])
        s.apply([(p, (s.rindex[e.recipe_id], e.portion, e.kind, link))])
    return s


def alternatives(
    inp: PlanInput, entries: list[PlanEntry], day: date, slot: str, limit: int = 8
) -> list[Alternative]:
    c = inp.catalog
    s = plan_state(inp, entries)
    p = s.pos(s.day_index[day], slot)
    cur = s.entries[p]
    base_key = s.current_key()
    base_cost = s.cost
    lo = s.leftover_at[p] if cur is not None and cur[2] == "cook" else -1
    cook_pos = cur[3] if cur is not None and cur[2] == "leftover" else -1
    pool = recipe_pool(
        c,
        SLOT_POOL[slot],
        inp.diet,
        inp.exclude_groups,
        inp.exclude_ingredients,
        inp.max_cook_min,
    )
    d = s.pos_day(p)
    t = s.day_tot[d]
    cur_v = s.nut[cur[0]] if cur is not None else (0.0, 0.0, 0.0, 0.0)
    cur_portion = cur[1] if cur is not None else 0.0
    gap_now = abs(t[1] - inp.protein)
    out: list[Alternative] = []
    already = {i for i, n in s.need.items() if n > 0}
    for r in pool:
        ri = s.rindex[r.id]
        if cur is not None and ri == cur[0] and cur[2] == "cook":
            continue
        if not s.cap_ok(ri, p, cur):
            continue
        portion = s.best_portion(p, ri)
        ch: list[tuple[int, Ent | None]] = [(p, (ri, portion, "cook", -1))]
        if lo >= 0:
            le = s.entries[lo]
            if le is None:  # pragma: no cover
                raise RuntimeError("inconsistent plan state")
            if r.fridge_days >= 1:
                ch.append((lo, (ri, le[1], "leftover", p)))
            else:
                ch.append((lo, (le[0], le[1], "cook", -1)))
        k = s.evaluate(ch)
        if k is None:  # pragma: no cover
            continue
        new_cost = _cost_after(s, ch)
        delta = new_cost - base_cost
        v = s.nut[ri]
        protein_after = t[1] - cur_v[1] * cur_portion + v[1] * portion
        code, reason = _reason(
            c, s, r, ri, portion, delta, gap_now - abs(protein_after - inp.protein), already,
            slot, inp.month, cook_pos,
        )  # fmt: skip
        out.append(
            Alternative(
                recipe_id=r.id,
                portion=portion,
                kcal=v[0] * portion,
                protein=v[1] * portion,
                active_min=r.active_min,
                delta_cost=round(delta, 2),
                reason_code=code,
                reason=reason,
                key=k,
            )
        )
    out.sort(key=lambda a: (_key_delta(a.key, base_key), a.recipe_id))
    return out[:limit]


def _key_delta(k: Key, base: Key) -> tuple[int, int, float]:
    return (k[0] - base[0], k[1] - base[1], round(k[2] - base[2], 6))


def _cost_after(s: _Search, changes: list[tuple[int, Ent | None]]) -> float:
    """Week cost after the changes (apply, read, undo on a copy-free basis)."""
    undo = [(p, s.entries[p]) for p, _ in changes]
    # leftovers first on undo so links resolve
    s.apply(changes)
    cost = s.cost
    s.apply(sorted(undo, key=lambda pe: 0 if pe[1] is None or pe[1][2] == "cook" else 1))
    return cost


def _reason(
    c: Catalog,
    s: _Search,
    r: Recipe,
    ri: int,
    portion: float,
    delta_cost: float,
    protein_gain: float,
    already: set[int],
    slot: str,
    month: int,
    cook_pos: int,
) -> tuple[str, str]:
    costs: list[tuple[float, int]] = []
    for i, a, _unit in s.per_serving[ri]:
        ing = s.ing_objs[i]
        unit_price = s.inp.prices[ing.id][0]
        costs.append((a * portion / ing.price_divisor * unit_price, i))
    total = sum(x for x, _ in costs)
    covered = [(x, i) for x, i in costs if i in already]
    if total > 0 and sum(x for x, _ in covered) >= 0.5 * total:
        top = max(covered)[1]
        name = s.ing_objs[top].name_en.lower()
        return "uses", f"Uses {name} you're already buying"
    if delta_cost <= -0.30:
        return "cheaper", f"≈ €{-delta_cost:.2f} less"
    if protein_gain >= 5:
        return "protein", "Closer to your protein"
    if r.season_share[month - 1] >= 0.5:
        return "season", "In season"
    if slot == "dinner" and r.fridge_days >= 1 and cook_pos < 0:
        return "leftover", "Cook once, eat twice"
    return "fit", "Good fit"
