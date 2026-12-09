"""Frozen catalog objects. The JSON files in ``catalog/data`` map 1:1 onto these classes.

Field rules live in :mod:`homehub_fitness.catalog.validate`.
Every amount is in the ingredient's ``unit`` (``g``, ``ml`` or ``pcs``); every price is per
``kg``, ``l`` or ``pc`` (``price.per`` follows the unit: g -> kg, ml -> l, pcs -> pc).
"""

from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Any

SECTIONS = (
    "produce",
    "bakery",
    "meat-fish",
    "dairy-eggs",
    "dry",
    "cans-jars",
    "sauces-oils-spices",
    "frozen",
)
GROUPS = (
    "meat",
    "pork",
    "beef",
    "poultry",
    "offal",
    "fish",
    "shellfish",
    "dairy",
    "egg",
    "gluten",
    "nuts",
    "peanuts",
    "soy",
    "mushroom",
)
MEAT_GROUPS = frozenset({"meat", "pork", "beef", "poultry", "offal"})
SEA_GROUPS = frozenset({"fish", "shellfish"})
CATEGORIES = (
    "protein",
    "dairy",
    "grains",
    "vegetables",
    "fruit",
    "legumes",
    "canned",
    "nuts-oils",
    "spices-condiments",
    "frozen",
    "bakery",
)
UNITS = ("g", "ml", "pcs")
PRICE_PER = {"g": "kg", "ml": "l", "pcs": "pc"}
MEAL_TYPES = ("breakfast", "lunch", "dinner", "snack")
RECIPE_TAGS = ("quick", "budget", "meal-prep", "no-cook", "lt-classic", "high-fiber")
# A recipe is "budget" at this cost a serving or less: the validator checks the curated tag on
# the catalog midpoint, the recipe browser's Budget filter on the live price.
BUDGET_EUR = 1.50
DIETS = ("vegetarian", "pescatarian", "omnivore")
PATTERNS = (
    "squat",
    "hinge",
    "lunge",
    "hip-ext",
    "knee-flex",
    "knee-ext",
    "calf",
    "h-push",
    "v-push",
    "chest-iso",
    "h-pull",
    "v-pull",
    "side-delt",
    "rear-delt",
    "biceps",
    "triceps",
    "core-brace",
    "core-flex",
    "carry",
    "cardio",
    "mobility",
)
EQUIPMENT = (
    "none",
    "dumbbell",
    "barbell",
    "rack",
    "bench",
    "machine",
    "cable",
    "pullup-bar",
    "dip-bars",
    "band",
    "kettlebell",
)
LEVELS = ("beginner", "intermediate", "advanced")
EXERCISE_TYPES = ("compound", "isolation", "mobility", "cardio")
MEASURES = ("reps", "seconds")
LOADS = ("external", "bodyweight", "assisted")
TRACKED_GROUPS = (
    "chest",
    "back",
    "shoulders",
    "biceps",
    "triceps",
    "quads",
    "hamstrings",
    "glutes",
    "calves",
    "core",
)
EXPERIENCES = ("new", "some", "experienced")
LINK_HOSTS = ("barbora.lt", "maxima.lt", "lidl.lt", "rimi.lt", "iki.lt", "norfa.lt")
MEDIA_LICENCES = ("CC-BY-SA-4.0", "CC-BY-SA-3.0", "CC0-1.0", "own")
# The pictures' own folder (with ATTRIBUTION.json and LICENSE); a catalog folder elsewhere may
# bring a sibling "media" folder of its own (catalog/loader.media_dir_for).
MEDIA_DIR = Path(__file__).parent / "media"
YOUTUBE_WATCH = "https://www.youtube.com/watch?v="


@dataclass(frozen=True)
class Section:
    id: str
    name: str


@dataclass(frozen=True)
class ExclusionGroup:
    """A setup chip ("Nuts") and the catalog groups it removes (``nuts`` + ``peanuts``)."""

    id: str
    name: str
    groups: tuple[str, ...]


@dataclass(frozen=True)
class Meta:
    catalog_version: str
    prices_as_of: date
    price_source: str
    sections: tuple[Section, ...]
    exclusion_groups: tuple[ExclusionGroup, ...]
    slot_labels: dict[str, str]
    # name_lt may equal name_en for these ids (brand-like words: "Tofu", "Hummus").
    same_name_ok: tuple[str, ...] = ()
    # (diet, exclusion chip id) pairs exempt from the one-exclusion coverage rule, with reasons.
    coverage_exempt: tuple[tuple[str, str, str], ...] = ()
    # (exercise id, reason): exempt from "every main exercise has a picture".
    media_exempt: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Shop:
    id: str
    name: str
    price_factor: float
    factor_is_estimate: bool
    leaflet_url: str
    loyalty: str


@dataclass(frozen=True)
class Pack:
    amount: float  # in the ingredient's unit
    label: str | None = None
    price_min: float | None = None
    price_max: float | None = None


@dataclass(frozen=True)
class Price:
    per: str  # kg | l | pc
    min: float
    max: float
    is_estimate: bool
    checked_at: date
    note: str = ""

    @property
    def mid(self) -> float:
        return (self.min + self.max) / 2


@dataclass(frozen=True)
class Link:
    shop: str
    title: str
    url: str
    price: float | None = None
    unit_price: float | None = None
    unit: str | None = None
    promo: bool = False
    seen_at: date | None = None


@dataclass(frozen=True)
class Per100:
    kcal: float
    protein: float
    fat: float
    carbs: float
    fiber: float


@dataclass(frozen=True)
class Ingredient:
    id: str
    name_lt: str
    name_en: str
    category: str
    section: str
    unit: str
    piece_g: float | None
    packs: tuple[Pack, ...]
    sold_loose: bool
    loose_step: float | None
    price: Price
    per100: Per100
    groups: frozenset[str]
    staple: bool
    keeps_days: int
    seasonal_months: tuple[int, ...] | None
    in_season_price_factor: float | None
    shops: tuple[str, ...]
    links: tuple[Link, ...] = ()
    retired: bool = False
    atwater_exempt: str | None = None

    @property
    def grams_per_unit(self) -> float:
        """Grams (or ml) per 1 unit of ``amount``: 1 for g/ml, ``piece_g`` for pcs."""
        return float(self.piece_g or 0) if self.unit == "pcs" else 1.0

    @property
    def perishable(self) -> bool:
        return self.keeps_days < 10

    @property
    def price_divisor(self) -> float:
        """Amount units per priced unit: 1000 g per kg, 1000 ml per l, 1 pc per pc."""
        return 1.0 if self.unit == "pcs" else 1000.0


@dataclass(frozen=True)
class RecipeIngredient:
    id: str
    amount: float  # whole batch, in the ingredient's unit


@dataclass(frozen=True)
class Nutrition:
    kcal: float = 0.0
    protein: float = 0.0
    fat: float = 0.0
    carbs: float = 0.0
    fibre: float = 0.0

    def __add__(self, other: "Nutrition") -> "Nutrition":
        return Nutrition(
            self.kcal + other.kcal,
            self.protein + other.protein,
            self.fat + other.fat,
            self.carbs + other.carbs,
            self.fibre + other.fibre,
        )

    def scale(self, k: float) -> "Nutrition":
        return Nutrition(
            self.kcal * k, self.protein * k, self.fat * k, self.carbs * k, self.fibre * k
        )


@dataclass(frozen=True)
class Recipe:
    id: str
    name_en: str
    short_en: str
    name_lt: str
    meal_types: tuple[str, ...]
    active_min: int
    total_min: int
    servings: int
    ingredients: tuple[RecipeIngredient, ...]
    steps: tuple[str, ...]
    tags: tuple[str, ...]
    fridge_days: int
    easy: bool
    side: bool = False
    retired: bool = False
    note: str = ""
    # Derived at load (catalog/loader.py); never written in the JSON.
    per_serving: dict[str, float] = field(default_factory=dict, compare=False)
    nutrition: Nutrition = field(default_factory=Nutrition, compare=False)
    groups: frozenset[str] = field(default_factory=frozenset, compare=False)
    diet: str = field(default="omnivore", compare=False)
    season_share: tuple[float, ...] = field(default=(0.0,) * 12, compare=False)
    perishables: frozenset[str] = field(default_factory=frozenset, compare=False)

    @property
    def is_main(self) -> bool:
        return "lunch" in self.meal_types or "dinner" in self.meal_types


@dataclass(frozen=True)
class Exercise:
    id: str
    name_en: str
    name_lt: str
    pattern: str
    primary_muscles: tuple[str, ...]
    secondary_muscles: tuple[str, ...]
    equipment: tuple[str, ...]
    level: str
    type: str
    measure: str
    load: str
    unilateral: bool
    step_kg: float | None
    rank: int
    cues: tuple[str, ...]
    alternatives: tuple[str, ...]
    next: str | None = None
    prev: str | None = None
    retired: bool = False
    lt_review: bool = True  # the LT name is a working translation
    # Derived at load: tracked groups of the primary / secondary muscles.
    primary_groups: frozenset[str] = field(default_factory=frozenset, compare=False)
    secondary_groups: frozenset[str] = field(default_factory=frozenset, compare=False)


@dataclass(frozen=True)
class SlotTemplate:
    pattern: str
    priority: int
    reps: tuple[int, int]
    rest_s: int
    measure: str = "reps"  # "seconds" for timed slots (plank 30-60 s)


@dataclass(frozen=True)
class DayTemplate:
    name: str
    slots: tuple[SlotTemplate, ...]


@dataclass(frozen=True)
class ProgramTemplate:
    id: str
    name: str
    days: tuple[DayTemplate, ...]


@dataclass(frozen=True)
class Programs:
    templates: dict[str, ProgramTemplate]
    # days a week -> template id
    by_days: dict[int, str]
    # pattern -> substitute pattern, and the info text shown when it is used
    substitutes: dict[str, str]
    substitute_texts: dict[str, str]
    # experience -> {priority: sets}
    sets: dict[str, dict[int, int]]
    max_lifting_days_new: int = 4


@dataclass(frozen=True)
class Muscles:
    # fine muscle name -> tracked group (None = untracked, e.g. mobility regions)
    map: dict[str, str | None]
    bands: dict[str, tuple[int, int]]


@dataclass(frozen=True)
class Channel:
    """A YouTube channel the video links may come from (the allowlist)."""

    id: str
    name: str
    url: str


@dataclass(frozen=True)
class Picture:
    """One side-by-side picture (start | end) in ``media/exercises``; never decoded at run time."""

    file: str
    w: int
    h: int
    alt: str
    shows: str | None = None  # how the drawing differs a little: "on a treadmill"


@dataclass(frozen=True)
class Video:
    id: str  # the 11-character YouTube id; the address is built from it, never stored
    channel: str  # a key of Media.channels
    title: str
    seconds: int | None = None
    checked_on: date | None = None

    @property
    def url(self) -> str:
        return YOUTUBE_WATCH + self.id


@dataclass(frozen=True)
class ExerciseMedia:
    image: Picture | None = None
    image_of: str | None = None  # another exercise whose picture fits (the same movement)
    steps: tuple[str, ...] = ()
    steps_review: bool = True  # written by a machine, not yet read by a person
    video: Video | None = None
    video_review: bool = True


@dataclass(frozen=True)
class Credit:
    """A row of ``media/ATTRIBUTION.json``: who made a picture, where from, which licence."""

    file: str
    exercise_id: str
    title: str
    author: str
    source_url: str
    licence: str
    licence_url: str
    changes: str
    upstream_ref: str
    fetched_on: date
    after_url: str | None = None  # the work this one was traced from (Workout Guide frames)


@dataclass(frozen=True)
class Media:
    """``exercise_media.json`` and the credits; ``folder`` holds ``exercises/*.png``."""

    folder: Path = MEDIA_DIR
    channels: dict[str, Channel] = field(default_factory=dict)
    items: dict[str, ExerciseMedia] = field(default_factory=dict)
    credits: tuple[Credit, ...] = ()
    licence_url: str = "https://creativecommons.org/licenses/by-sa/4.0/"

    def picture(self, exercise_id: str) -> tuple[Picture, str | None] | None:
        """The exercise's picture and, when it is borrowed (``image_of``), whose it is."""
        item = self.items.get(exercise_id)
        if item is None:
            return None
        if item.image is not None:
            return item.image, None
        if item.image_of is not None:
            other = self.items.get(item.image_of)
            if other is not None and other.image is not None:
                return other.image, item.image_of
        return None

    @cached_property
    def paths(self) -> dict[str, Path]:
        """Picture file name -> its path: the only names the media route and the bot serve.
        Built from the catalog's own names, never from a name someone sends."""
        return {
            item.image.file: self.folder / "exercises" / item.image.file
            for item in self.items.values()
            if item.image is not None
        }

    def credit_for(self, file: str) -> Credit | None:
        return next((c for c in self.credits if c.file == file), None)


@dataclass(frozen=True)
class Catalog:
    meta: Meta
    shops: dict[str, Shop]
    ingredients: dict[str, Ingredient]
    recipes: dict[str, Recipe]
    exercises: dict[str, Exercise]
    programs: Programs
    muscles: Muscles
    ids_lock: dict[str, tuple[str, ...]]
    # Pictures, steps and video links (exercise_media.json). Additive:
    # exercises.json and ids.lock.json do not change for it.
    media: Media = field(default_factory=Media, compare=False)
    # Per-process memo for derived values (nutrition per batch size, pack costs).
    cache: dict[Any, Any] = field(default_factory=dict, compare=False, repr=False)

    def shop_order(self) -> list[str]:
        return list(self.shops)

    def section_names(self) -> dict[str, str]:
        return {s.id: s.name for s in self.meta.sections}

    def exclusion_map(self) -> dict[str, tuple[str, ...]]:
        return {g.id: g.groups for g in self.meta.exclusion_groups}
