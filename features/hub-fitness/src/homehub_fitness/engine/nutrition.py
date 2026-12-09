"""Nutrition of plan entries: one rule for everything the API returns.

``entry_vector``: take the cook batch (``cook_portions``), round each ingredient amount for
display, sum the nutrition of those rounded amounts, divide by ``cook_portions``
and multiply by the entry's portion. Day totals, Today, the recipe page and the log snapshot
all use it, so they agree.
"""

from homehub_fitness.catalog.model import Catalog, Nutrition, Recipe
from homehub_fitness.engine.units import display_amount

PORTIONS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)


def batch_amounts(c: Catalog, recipe: Recipe, portions: float) -> list[tuple[str, float]]:
    """Rounded amounts (ingredient unit) for ``portions`` servings, in recipe order."""
    return [
        (ing_id, display_amount(amount * portions, c.ingredients[ing_id].unit))
        for ing_id, amount in recipe.per_serving.items()
    ]


def batch_nutrition(c: Catalog, recipe: Recipe, portions: float) -> Nutrition:
    key = ("batch", recipe.id, round(portions, 4))
    hit = c.cache.get(key)
    if hit is not None:
        return hit  # type: ignore[no-any-return]
    total = Nutrition()
    for ing_id, amount in batch_amounts(c, recipe, portions):
        ing = c.ingredients[ing_id]
        p = ing.per100
        k = amount * ing.grams_per_unit / 100
        total = total + Nutrition(p.kcal * k, p.protein * k, p.fat * k, p.carbs * k, p.fiber * k)
    c.cache[key] = total
    return total


def entry_vector(c: Catalog, recipe_id: str, portion: float, cook_portions: float) -> Nutrition:
    recipe = c.recipes[recipe_id]
    if cook_portions <= 0:
        return Nutrition()
    return batch_nutrition(c, recipe, cook_portions).scale(portion / cook_portions)


def rounded(n: Nutrition) -> dict[str, int]:
    """API numbers: kcal and grams as integers (kcal rounding to 10 is the UI's job)."""
    return {
        "kcal": round(n.kcal),
        "protein_g": round(n.protein),
        "fat_g": round(n.fat),
        "carbs_g": round(n.carbs),
        "fibre_g": round(n.fibre),
    }
