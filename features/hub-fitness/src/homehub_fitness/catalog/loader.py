"""Parse the catalog JSON files into frozen objects, derive cached values, validate.

``load_catalog(folder)`` raises :class:`CatalogError` on any parse or validation failure, so a
broken catalog never reaches a request (``register`` fails and the core skips the module).
"""

import json
from dataclasses import replace
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from homehub_fitness.catalog.model import (
    MEAT_GROUPS,
    MEDIA_DIR,
    SEA_GROUPS,
    Catalog,
    Channel,
    Credit,
    DayTemplate,
    ExclusionGroup,
    Exercise,
    ExerciseMedia,
    Ingredient,
    Link,
    Media,
    Meta,
    Muscles,
    Nutrition,
    Pack,
    Per100,
    Picture,
    Price,
    Programs,
    ProgramTemplate,
    Recipe,
    RecipeIngredient,
    Section,
    Shop,
    SlotTemplate,
    Video,
)

DATA_DIR = Path(__file__).parent / "data"
FILES = (
    "meta",
    "shops",
    "ingredients",
    "recipes",
    "exercises",
    "programs",
    "muscles",
    "ids.lock",
)
MEDIA_FILE = "exercise_media.json"  # optional: without it the catalog has no media (validator)
ATTRIBUTION_FILE = "ATTRIBUTION.json"


class CatalogError(ValueError):
    """The catalog failed to parse or validate. ``errors`` lists every problem found."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__(f"{len(errors)} catalog error(s): " + "; ".join(errors[:10]))
        self.errors = errors


def _read(folder: Path, name: str) -> Any:
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _tuple(value: Any) -> tuple[Any, ...]:
    return tuple(value or ())


def parse_meta(raw: dict[str, Any]) -> Meta:
    return Meta(
        catalog_version=raw["catalog_version"],
        prices_as_of=date.fromisoformat(raw["prices_as_of"]),
        price_source=raw["price_source"],
        sections=tuple(Section(s["id"], s["name"]) for s in raw["sections"]),
        exclusion_groups=tuple(
            ExclusionGroup(g["id"], g["name"], tuple(g["groups"])) for g in raw["exclusion_groups"]
        ),
        slot_labels=dict(raw["slot_labels"]),
        same_name_ok=_tuple(raw.get("same_name_ok")),
        coverage_exempt=tuple(
            (e["diet"], e["exclude"], e["reason"]) for e in raw.get("coverage_exempt", [])
        ),
        media_exempt=tuple((e["id"], e["reason"]) for e in raw.get("media_exempt", [])),
    )


def parse_shop(raw: dict[str, Any]) -> Shop:
    return Shop(
        id=raw["id"],
        name=raw["name"],
        price_factor=float(raw["price_factor"]),
        factor_is_estimate=bool(raw["factor_is_estimate"]),
        leaflet_url=raw["leaflet_url"],
        loyalty=raw.get("loyalty", ""),
    )


def parse_ingredient(raw: dict[str, Any]) -> Ingredient:
    price = raw["price"]
    months = raw.get("seasonal_months")
    return Ingredient(
        id=raw["id"],
        name_lt=raw["name_lt"],
        name_en=raw["name_en"],
        category=raw["category"],
        section=raw["section"],
        unit=raw["unit"],
        piece_g=raw.get("piece_g"),
        packs=tuple(
            Pack(
                amount=float(p["amount"]),
                label=p.get("label"),
                price_min=p.get("price_min"),
                price_max=p.get("price_max"),
            )
            for p in raw["packs"]
        ),
        sold_loose=bool(raw.get("sold_loose", False)),
        loose_step=raw.get("loose_step"),
        price=Price(
            per=price["per"],
            min=float(price["min"]),
            max=float(price["max"]),
            is_estimate=bool(price["is_estimate"]),
            checked_at=date.fromisoformat(price["checked_at"]),
            note=price.get("note", ""),
        ),
        per100=Per100(**{k: float(raw["per100"][k]) for k in Per100.__dataclass_fields__}),
        groups=frozenset(raw.get("groups", [])),
        staple=bool(raw.get("staple", False)),
        keeps_days=int(raw["keeps_days"]),
        seasonal_months=tuple(months) if months else None,
        in_season_price_factor=raw.get("in_season_price_factor"),
        shops=_tuple(raw.get("shops")),
        links=tuple(
            Link(
                shop=link["shop"],
                title=link["title"],
                url=link["url"],
                price=link.get("price"),
                unit_price=link.get("unit_price"),
                unit=link.get("unit"),
                promo=bool(link.get("promo", False)),
                seen_at=_date(link.get("seen_at")),
            )
            for link in raw.get("links", [])
        ),
        retired=bool(raw.get("retired", False)),
        atwater_exempt=raw.get("atwater_exempt"),
    )


def parse_recipe(raw: dict[str, Any]) -> Recipe:
    return Recipe(
        id=raw["id"],
        name_en=raw["name_en"],
        short_en=raw["short_en"],
        name_lt=raw["name_lt"],
        meal_types=tuple(raw["meal_types"]),
        active_min=int(raw["active_min"]),
        total_min=int(raw["total_min"]),
        servings=int(raw["servings"]),
        ingredients=tuple(
            RecipeIngredient(i["id"], float(i["amount"])) for i in raw["ingredients"]
        ),
        steps=tuple(raw["steps"]),
        tags=_tuple(raw.get("tags")),
        fridge_days=int(raw["fridge_days"]),
        easy=bool(raw["easy"]),
        side=bool(raw.get("side", False)),
        retired=bool(raw.get("retired", False)),
        note=raw.get("note", ""),
    )


def parse_exercise(raw: dict[str, Any]) -> Exercise:
    return Exercise(
        id=raw["id"],
        name_en=raw["name_en"],
        name_lt=raw["name_lt"],
        pattern=raw["pattern"],
        primary_muscles=tuple(raw["primary_muscles"]),
        secondary_muscles=_tuple(raw.get("secondary_muscles")),
        equipment=tuple(raw["equipment"]),
        level=raw["level"],
        type=raw["type"],
        measure=raw["measure"],
        load=raw["load"],
        unilateral=bool(raw["unilateral"]),
        step_kg=raw.get("step_kg"),
        rank=int(raw["rank"]),
        cues=_tuple(raw.get("cues")),
        alternatives=_tuple(raw.get("alternatives")),
        next=raw.get("next"),
        prev=raw.get("prev"),
        retired=bool(raw.get("retired", False)),
        lt_review=bool(raw.get("lt_review", True)),
    )


def parse_programs(raw: dict[str, Any]) -> Programs:
    templates = {
        t["id"]: ProgramTemplate(
            id=t["id"],
            name=t["name"],
            days=tuple(
                DayTemplate(
                    name=d["name"],
                    slots=tuple(
                        SlotTemplate(
                            pattern=s["pattern"],
                            priority=int(s["priority"]),
                            reps=(int(s["reps"][0]), int(s["reps"][1])),
                            rest_s=int(s["rest_s"]),
                            measure=s.get("measure", "reps"),
                        )
                        for s in d["slots"]
                    ),
                )
                for d in t["days"]
            ),
        )
        for t in raw["templates"]
    }
    return Programs(
        templates=templates,
        by_days={int(k): v for k, v in raw["by_days"].items()},
        substitutes=dict(raw["substitutes"]),
        substitute_texts=dict(raw["substitute_texts"]),
        sets={exp: {int(p): int(n) for p, n in v.items()} for exp, v in raw["sets"].items()},
        max_lifting_days_new=int(raw.get("max_lifting_days_new", 4)),
    )


def parse_muscles(raw: dict[str, Any]) -> Muscles:
    return Muscles(
        map=dict(raw["map"]),
        bands={k: (int(v[0]), int(v[1])) for k, v in raw["bands"].items()},
    )


def media_dir_for(folder: Path) -> Path:
    """The pictures of a catalog folder: its sibling ``media`` folder when there is one (the
    packaged ``catalog/data`` has ``catalog/media``), else the packaged pictures."""
    sibling = folder.parent / "media"
    return sibling if (sibling / ATTRIBUTION_FILE).is_file() else MEDIA_DIR


def _picture(raw: dict[str, Any] | None) -> Picture | None:
    if raw is None:
        return None
    return Picture(
        file=raw["file"],
        w=int(raw["w"]),
        h=int(raw["h"]),
        alt=raw["alt"],
        shows=raw.get("shows"),
    )


def _video(raw: dict[str, Any] | None) -> Video | None:
    if raw is None:
        return None
    seconds = raw.get("seconds")
    return Video(
        id=raw["id"],
        channel=raw["channel"],
        title=raw["title"],
        seconds=int(seconds) if seconds is not None else None,
        checked_on=_date(raw.get("checked_on")),
    )


def parse_media(raw: dict[str, Any], credits: dict[str, Any], folder: Path) -> Media:
    return Media(
        folder=folder,
        channels={
            k: Channel(id=k, name=v["name"], url=v["url"]) for k, v in raw["channels"].items()
        },
        items={
            k: ExerciseMedia(
                image=_picture(v.get("image")),
                image_of=v.get("image_of"),
                steps=_tuple(v.get("steps")),
                steps_review=bool(v.get("steps_review", True)),
                video=_video(v.get("video")),
                video_review=bool(v.get("video_review", True)),
            )
            for k, v in raw["items"].items()
        },
        credits=tuple(
            Credit(
                file=r["file"],
                exercise_id=r["exercise_id"],
                title=r["title"],
                author=r["author"],
                source_url=r["source_url"],
                licence=r["licence"],
                licence_url=r["licence_url"],
                changes=r["changes"],
                upstream_ref=r["upstream_ref"],
                fetched_on=date.fromisoformat(r["fetched_on"]),
                after_url=r.get("after_url"),
            )
            for r in credits.get("items", [])
        ),
    )


def read_media(folder: Path) -> Media:
    """``exercise_media.json`` of the catalog folder with the credits of its pictures."""
    path = folder / MEDIA_FILE
    pictures = media_dir_for(folder)
    if not path.is_file():
        return Media(folder=pictures)
    raw = json.loads(path.read_text(encoding="utf-8"))
    credits_path = pictures / ATTRIBUTION_FILE
    credits = json.loads(credits_path.read_text(encoding="utf-8")) if credits_path.is_file() else {}
    return parse_media(raw, credits, pictures)


def derive_recipe(recipe: Recipe, ingredients: dict[str, Ingredient]) -> Recipe:
    """Per-serving amounts, exact nutrition per serving, groups, diet, season share."""
    per_serving: dict[str, float] = {}
    total = Nutrition()
    groups: set[str] = set()
    perishables: set[str] = set()
    produce: list[tuple[float, Ingredient]] = []
    for item in recipe.ingredients:
        ing = ingredients.get(item.id)
        if ing is None:
            continue
        amount = item.amount / recipe.servings
        per_serving[item.id] = per_serving.get(item.id, 0.0) + amount
        grams = amount * ing.grams_per_unit
        p = ing.per100
        total = total + Nutrition(p.kcal, p.protein, p.fat, p.carbs, p.fiber).scale(grams / 100)
        groups |= ing.groups
        if ing.perishable and not ing.staple:
            perishables.add(ing.id)
        if ing.section == "produce":
            produce.append((grams, ing))
    weight = sum(g for g, _ in produce)
    season = tuple(
        (
            sum(g for g, ing in produce if ing.seasonal_months and month in ing.seasonal_months)
            / weight
            if weight
            else 0.0
        )
        for month in range(1, 13)
    )
    if groups & MEAT_GROUPS:
        diet = "omnivore"
    elif groups & SEA_GROUPS:
        diet = "pescatarian"
    else:
        diet = "vegetarian"
    return replace(
        recipe,
        per_serving=per_serving,
        nutrition=total,
        groups=frozenset(groups),
        diet=diet,
        season_share=season,
        perishables=frozenset(perishables),
    )


def derive_exercise(exercise: Exercise, muscles: Muscles) -> Exercise:
    primary = {g for m in exercise.primary_muscles if (g := muscles.map.get(m))}
    secondary = {g for m in exercise.secondary_muscles if (g := muscles.map.get(m))} - primary
    return replace(
        exercise, primary_groups=frozenset(primary), secondary_groups=frozenset(secondary)
    )


def parse_catalog(folder: Path) -> Catalog:
    """Parse without validating (the validator reports rule failures with context)."""
    raw = {name: _read(folder, name) for name in FILES}
    try:
        ingredients = {i["id"]: parse_ingredient(i) for i in raw["ingredients"]}
        recipes_raw = [parse_recipe(r) for r in raw["recipes"]]
        muscles = parse_muscles(raw["muscles"])
        return Catalog(
            meta=parse_meta(raw["meta"]),
            shops={s["id"]: parse_shop(s) for s in raw["shops"]},
            ingredients=ingredients,
            recipes={r.id: derive_recipe(r, ingredients) for r in recipes_raw},
            exercises={
                e["id"]: derive_exercise(parse_exercise(e), muscles) for e in raw["exercises"]
            },
            programs=parse_programs(raw["programs"]),
            muscles=muscles,
            ids_lock={k: tuple(v) for k, v in raw["ids.lock"].items()},
            media=read_media(folder),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise CatalogError([f"parse error: {type(exc).__name__}: {exc}"]) from exc


def raw_counts(folder: Path) -> dict[str, int]:
    """How many items each list file holds (duplicate ids would collapse in the dicts)."""
    return {n: len(_read(folder, n)) for n in ("shops", "ingredients", "recipes", "exercises")}


def raw_ids(folder: Path, name: str) -> list[str]:
    return [item["id"] for item in _read(folder, name)]


def load_catalog(folder: Path | None = None) -> Catalog:
    """Parse and validate; raise :class:`CatalogError` listing every failure."""
    from homehub_fitness.catalog.validate import validate

    path = folder or DATA_DIR
    catalog = parse_catalog(path)
    errors = validate(catalog, path)
    if errors:
        raise CatalogError(errors)
    return catalog


@lru_cache(maxsize=4)
def default_catalog() -> Catalog:
    """The packaged catalog, loaded once per process (tests and the CLI)."""
    return load_catalog(DATA_DIR)
