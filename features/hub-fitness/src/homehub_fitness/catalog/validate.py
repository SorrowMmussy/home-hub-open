"""Catalog validation: every rule of the catalog files. Returns a list of human-readable errors.

``python -m homehub_fitness validate-catalog`` prints the report; ``tests/test_catalog.py``
asserts it is empty; ``load_catalog`` refuses a catalog with errors.
"""

import hashlib
import re
import struct
from collections import Counter
from itertools import combinations
from pathlib import Path
from urllib.parse import urlparse

from homehub_fitness.catalog.loader import raw_counts, raw_ids
from homehub_fitness.catalog.model import (
    BUDGET_EUR,
    CATEGORIES,
    DIETS,
    EQUIPMENT,
    EXERCISE_TYPES,
    EXPERIENCES,
    GROUPS,
    LEVELS,
    LINK_HOSTS,
    LOADS,
    MEAL_TYPES,
    MEASURES,
    MEDIA_LICENCES,
    PATTERNS,
    PRICE_PER,
    RECIPE_TAGS,
    SEA_GROUPS,
    SECTIONS,
    TRACKED_GROUPS,
    UNITS,
    YOUTUBE_WATCH,
    Catalog,
    Ingredient,
    Recipe,
)

ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NAME_LT_MAX = 34
SHORT_EN_MAX = 26
MAX_NON_STAPLE = 10
SHOP_IDS = ("lidl", "maxima", "rimi", "iki", "norfa")

# Equipment profiles checked by the program coverage rule, as profile equipment chips.
EQUIPMENT_PROFILES: tuple[tuple[str, ...], ...] = (
    ("gym",),
    ("dumbbells",),
    ("dumbbells", "bench"),
    ("dumbbells", "bench", "pullup-bar"),
    ("bands",),
    ("bodyweight",),
    ("bodyweight", "pullup-bar"),
)

# Exercise media: pictures, steps, video links.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PICTURE_MAX_BYTES = 90 * 1024
MEDIA_FOLDER_MAX_BYTES = 12 * 1024 * 1024
STEPS_MIN, STEPS_MAX = 3, 6
STEP_CHARS = (20, 160)
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
VIDEO_TITLE_MAX = 120
SHOWS_MAX = 60
ALT_MAX = 160
MIN_PICTURES = 110  # own or borrowed (image_of)
# The target is 140 videos; 77 are confirmed so far. The floor follows what is confirmed (it
# stops a regression) and rises with the next pass.
MIN_VIDEOS = 75
VIDEO_TARGET = 140
MAIN_RANKS = (1, 2)  # every exercise ranked 1 or 2 in a program pattern needs a picture
CHANNEL_HOSTS = ("www.youtube.com",)

# Coverage minimums
COVER = {"breakfast": 6, "main": 14, "snack": 4, "main_protein": 6, "main_keeps": 4}
COVER_ONE_EXCLUSION = {"breakfast": 4, "main": 8}


def diet_allows(diet: str, recipe_diet: str) -> bool:
    """A vegetarian profile eats vegetarian recipes; pescatarian adds fish; omnivore all."""
    return DIETS.index(recipe_diet) <= DIETS.index(diet)


def recipe_cost_per_serving(catalog: Catalog, recipe: Recipe) -> float:
    """Estimate at the catalog midpoint (factor 1), non-staples only. Validation and sorting."""
    cost = 0.0
    for ing_id, amount in recipe.per_serving.items():
        ing = catalog.ingredients[ing_id]
        if not ing.staple:
            cost += amount / ing.price_divisor * ing.price.mid
    return cost


def _ids(errors: list[str], kind: str, ids: list[str], locked: tuple[str, ...]) -> None:
    for item_id, count in Counter(ids).items():
        if count > 1:
            errors.append(f"{kind}: duplicate id {item_id}")
        if not ID_RE.match(item_id):
            errors.append(f"{kind}: id {item_id!r} is not kebab-case")
    for item_id in sorted(set(locked) - set(ids)):
        errors.append(f"{kind}: locked id {item_id} disappeared (retire it instead)")


def _ingredient(errors: list[str], c: Catalog, ing: Ingredient) -> None:
    e = f"ingredient {ing.id}"
    if not ing.name_lt.strip() or not ing.name_en.strip():
        errors.append(f"{e}: empty name")
    if ing.name_lt == ing.name_en and ing.id not in c.meta.same_name_ok:
        errors.append(f"{e}: name_lt equals name_en")
    if len(ing.name_lt) > NAME_LT_MAX:
        errors.append(f"{e}: name_lt longer than {NAME_LT_MAX} ({len(ing.name_lt)})")
    if ing.category not in CATEGORIES:
        errors.append(f"{e}: unknown category {ing.category}")
    if ing.section not in SECTIONS:
        errors.append(f"{e}: unknown section {ing.section}")
    if ing.unit not in UNITS:
        errors.append(f"{e}: unknown unit {ing.unit}")
    elif ing.price.per != PRICE_PER[ing.unit]:
        errors.append(f"{e}: price per {ing.price.per} does not match unit {ing.unit}")
    if ing.unit == "pcs" and not (ing.piece_g and ing.piece_g > 0):
        errors.append(f"{e}: pcs needs piece_g > 0")
    if ing.piece_g is not None and ing.piece_g <= 0:
        errors.append(f"{e}: piece_g must be > 0")
    if not 1 <= len(ing.packs) <= 3:
        errors.append(f"{e}: needs 1-3 packs, has {len(ing.packs)}")
    for pack in ing.packs:
        if pack.amount <= 0:
            errors.append(f"{e}: pack amount must be > 0")
        if (pack.price_min is None) != (pack.price_max is None):
            errors.append(f"{e}: pack prices need both min and max")
        elif (
            pack.price_min is not None
            and pack.price_max is not None
            and not 0 < pack.price_min <= pack.price_max
        ):
            errors.append(f"{e}: pack price range invalid")
    if len({p.amount for p in ing.packs}) != len(ing.packs):
        errors.append(f"{e}: duplicate pack sizes")
    if ing.sold_loose and not (ing.loose_step and ing.loose_step > 0):
        errors.append(f"{e}: sold_loose needs loose_step > 0")
    pr = ing.price
    if not 0 < pr.min <= pr.max:
        errors.append(f"{e}: price needs 0 < min <= max")
    elif pr.max > 3 * pr.min and not pr.note:
        errors.append(f"{e}: price max > 3 x min without a note")
    p = ing.per100
    values = (p.kcal, p.protein, p.fat, p.carbs, p.fiber)
    if min(values) < 0:
        errors.append(f"{e}: negative per100 value")
    if ing.unit != "ml" and p.protein + p.fat + p.carbs + p.fiber > 100.5:
        errors.append(f"{e}: macros exceed 100 g per 100 g")
    atwater = 4 * p.protein + 9 * p.fat + 4 * p.carbs + 2 * p.fiber
    if abs(p.kcal - atwater) > max(0.15 * p.kcal, 10) and not ing.atwater_exempt:
        errors.append(f"{e}: kcal {p.kcal} vs Atwater {atwater:.0f} (mark atwater_exempt?)")
    for g in ing.groups:
        if g not in GROUPS:
            errors.append(f"{e}: unknown group {g}")
    if {"pork", "beef", "offal"} & ing.groups and "meat" not in ing.groups:
        errors.append(f"{e}: pork/beef/offal items also need the meat group")
    for s in ing.shops:
        if s not in c.shops:
            errors.append(f"{e}: unknown shop {s}")
    if ing.staple and ing.keeps_days < 30:
        errors.append(f"{e}: staple needs keeps_days >= 30")
    if ing.keeps_days <= 0:
        errors.append(f"{e}: keeps_days must be > 0")
    if ing.seasonal_months is not None:
        months = ing.seasonal_months
        if len(set(months)) != len(months) or not all(1 <= m <= 12 for m in months):
            errors.append(f"{e}: seasonal months must be unique values 1-12")
    if ing.in_season_price_factor is not None:
        if ing.seasonal_months is None:
            errors.append(f"{e}: in_season_price_factor without seasonal_months")
        if not 0.2 <= ing.in_season_price_factor <= 1.0:
            errors.append(f"{e}: in_season_price_factor must be 0.2-1.0")
    for link in ing.links:
        host = urlparse(link.url).hostname or ""
        if urlparse(link.url).scheme != "https" or not any(
            host == h or host.endswith("." + h) for h in LINK_HOSTS
        ):
            errors.append(f"{e}: link host not allowed: {link.url}")
        if link.shop not in c.shops:
            errors.append(f"{e}: link shop unknown: {link.shop}")


def _recipe(errors: list[str], c: Catalog, r: Recipe) -> None:
    e = f"recipe {r.id}"
    non_staple = 0
    for item in r.ingredients:
        ing = c.ingredients.get(item.id)
        if ing is None:
            errors.append(f"{e}: unknown ingredient {item.id}")
            continue
        if ing.retired and not r.retired:
            errors.append(f"{e}: uses retired ingredient {item.id}")
        if item.amount <= 0:
            errors.append(f"{e}: amount for {item.id} must be > 0")
        if not ing.staple:
            non_staple += 1
    if len({i.id for i in r.ingredients}) != len(r.ingredients):
        errors.append(f"{e}: an ingredient is listed twice")
    if non_staple > MAX_NON_STAPLE:
        errors.append(f"{e}: {non_staple} non-staple ingredients (max {MAX_NON_STAPLE})")
    if not 1 <= r.servings <= 6:
        errors.append(f"{e}: servings must be 1-6")
    if not r.meal_types or any(m not in MEAL_TYPES for m in r.meal_types):
        errors.append(f"{e}: meal_types must be a non-empty subset of {MEAL_TYPES}")
    if r.active_min <= 0 or r.active_min > r.total_min:
        errors.append(f"{e}: needs 0 < active_min <= total_min")
    if r.easy and r.active_min > 30:
        errors.append(f"{e}: easy recipes need active_min <= 30")
    if not r.short_en or len(r.short_en) > SHORT_EN_MAX:
        errors.append(f"{e}: short_en must be 1-{SHORT_EN_MAX} chars")
    if not r.name_lt.strip() or not r.name_en.strip():
        errors.append(f"{e}: name_lt and name_en required")
    if not 2 <= len(r.steps) <= 8:
        errors.append(f"{e}: needs 2-8 steps")
    if not 0 <= r.fridge_days <= 4:
        errors.append(f"{e}: fridge_days must be 0-4")
    if r.groups & SEA_GROUPS and r.fridge_days > 1:
        errors.append(f"{e}: fish/shellfish recipes keep at most 1 day")
    for tag in r.tags:
        if tag not in RECIPE_TAGS:
            errors.append(f"{e}: tag {tag!r} not allowed (diet tags are derived)")
    kcal = r.nutrition.kcal
    if not r.side and not 150 <= kcal <= 950:
        errors.append(f"{e}: {kcal:.0f} kcal per serving (150-950)")
    if r.is_main and not r.side and r.nutrition.protein < 10:
        errors.append(f"{e}: lunch/dinner needs >= 10 g protein ({r.nutrition.protein:.1f})")
    cost = recipe_cost_per_serving(c, r)
    if cost <= 0:
        errors.append(f"{e}: cost per serving must be > 0")
    if "budget" in r.tags and cost > BUDGET_EUR:
        errors.append(f"{e}: budget tag needs <= {BUDGET_EUR:.2f} EUR a serving ({cost:.2f})")


def eligible_recipes(
    c: Catalog, diet: str, exclude_groups: frozenset[str] = frozenset()
) -> list[Recipe]:
    return [
        r
        for r in c.recipes.values()
        if r.easy
        and not r.side
        and not r.retired
        and diet_allows(diet, r.diet)
        and not r.groups & exclude_groups
    ]


def coverage(c: Catalog, diet: str, exclude: frozenset[str] = frozenset()) -> dict[str, int]:
    pool = eligible_recipes(c, diet, exclude)
    mains = [r for r in pool if r.is_main]
    return {
        "breakfast": sum("breakfast" in r.meal_types for r in pool),
        "main": len(mains),
        "snack": sum("snack" in r.meal_types for r in pool),
        "main_protein": sum(r.nutrition.protein >= 30 for r in mains),
        "main_keeps": sum(r.fridge_days >= 1 for r in mains),
    }


def _coverage(errors: list[str], c: Catalog) -> None:
    exempt = {(d, x) for d, x, _ in c.meta.coverage_exempt}
    for diet in DIETS:
        have = coverage(c, diet)
        for key, need in COVER.items():
            if have[key] < need:
                errors.append(f"coverage {diet}: {key} {have[key]} < {need}")
        for chip in c.meta.exclusion_groups:
            if (diet, chip.id) in exempt:
                continue
            have = coverage(c, diet, frozenset(chip.groups))
            for key, need in COVER_ONE_EXCLUSION.items():
                if have[key] < need:
                    errors.append(f"coverage {diet} without {chip.id}: {key} {have[key]} < {need}")


def _exercises(errors: list[str], c: Catalog) -> None:
    ranks: Counter[tuple[str, int]] = Counter()
    for x in c.exercises.values():
        e = f"exercise {x.id}"
        ranks[(x.pattern, x.rank)] += 1
        for name, value, allowed in (
            ("pattern", x.pattern, PATTERNS),
            ("level", x.level, LEVELS),
            ("type", x.type, EXERCISE_TYPES),
            ("measure", x.measure, MEASURES),
            ("load", x.load, LOADS),
        ):
            if value not in allowed:
                errors.append(f"{e}: unknown {name} {value}")
        if not x.equipment or any(q not in EQUIPMENT for q in x.equipment):
            errors.append(f"{e}: equipment must be a non-empty subset of {EQUIPMENT}")
        if "none" in x.equipment and len(x.equipment) > 1:
            errors.append(f"{e}: 'none' cannot be combined with other equipment")
        for m in (*x.primary_muscles, *x.secondary_muscles):
            if m not in c.muscles.map:
                errors.append(f"{e}: muscle {m} not in muscles.json")
        if not x.primary_muscles:
            errors.append(f"{e}: needs primary muscles")
        if not x.name_lt.strip() or not x.name_en.strip():
            errors.append(f"{e}: name_lt and name_en required")
        if x.load == "external" and not (x.step_kg and x.step_kg > 0):
            errors.append(f"{e}: external load needs step_kg > 0")
        for alt in x.alternatives:
            other = c.exercises.get(alt)
            if other is None:
                errors.append(f"{e}: unknown alternative {alt}")
            elif alt == x.id:
                errors.append(f"{e}: alternative to itself")
            elif other.pattern != x.pattern and not other.primary_groups & x.primary_groups:
                errors.append(f"{e}: alternative {alt} shares neither pattern nor primary group")
            elif other.retired and not x.retired:
                errors.append(f"{e}: alternative {alt} is retired")
        for name, ref in (("next", x.next), ("prev", x.prev)):
            if ref is None:
                continue
            other = c.exercises.get(ref)
            if other is None:
                errors.append(f"{e}: unknown {name} {ref}")
            elif other.pattern != x.pattern:
                errors.append(f"{e}: {name} {ref} has another pattern")
            elif ref == x.id:
                errors.append(f"{e}: {name} is itself")
    for (pattern, rank), count in ranks.items():
        if count > 1:
            errors.append(f"exercises: rank {rank} used {count} times in pattern {pattern}")


def _programs(errors: list[str], c: Catalog) -> None:
    from homehub_fitness.engine.program import LEVEL_OF, available_equipment, generate_program

    p = c.programs
    for days, template in p.by_days.items():
        if template not in p.templates:
            errors.append(f"programs: by_days {days} -> unknown template {template}")
    for t in p.templates.values():
        for d in t.days:
            for s in d.slots:
                if s.pattern not in PATTERNS:
                    errors.append(f"programs {t.id}/{d.name}: unknown pattern {s.pattern}")
                if not (0 < s.reps[0] <= s.reps[1]) or s.priority not in (1, 2, 3):
                    errors.append(f"programs {t.id}/{d.name}: bad slot {s}")
    for src, dst in p.substitutes.items():
        if src not in PATTERNS or dst not in PATTERNS:
            errors.append(f"programs: bad substitute {src} -> {dst}")
        if src not in p.substitute_texts:
            errors.append(f"programs: substitute {src} has no info text")
    for exp in EXPERIENCES:
        if exp not in p.sets or set(p.sets[exp]) != {1, 2, 3}:
            errors.append(f"programs: sets for {exp} must cover priorities 1-3")
    if errors:
        return
    weekdays = {2: [1, 4], 3: [1, 3, 5], 4: [1, 2, 4, 5], 5: [1, 2, 3, 5, 6], 6: [1, 2, 3, 4, 5, 6]}
    for profile in EQUIPMENT_PROFILES:
        have = available_equipment(profile)
        for exp in EXPERIENCES:
            for days, wds in weekdays.items():
                plan = generate_program(c, days, wds, profile, exp, session_min=240)
                where = f"program {'+'.join(profile)}/{exp}/{days}d"
                for w in plan.warnings:
                    if w.code == "dropped":
                        errors.append(f"{where}: slot dropped: {w.text}")
                for day in plan.days:
                    for slot in day.slots:
                        ex = c.exercises[slot.exercise_id]
                        if not set(ex.equipment) <= have:
                            errors.append(f"{where}: {ex.id} needs {ex.equipment}")
                        if slot.priority != 1 or slot.used_pattern == slot.pattern:
                            continue
                        max_level = min(LEVEL_OF[exp] + 1, len(LEVELS) - 1)
                        own = [
                            x
                            for x in c.exercises.values()
                            if x.pattern == slot.pattern
                            and not x.retired
                            and set(x.equipment) <= have
                            and LEVELS.index(x.level) <= max_level
                        ]
                        if own:
                            errors.append(
                                f"{where}: P1 {slot.pattern} substituted although {own[0].id} fits"
                            )


def _muscles(errors: list[str], c: Catalog) -> None:
    for m, g in c.muscles.map.items():
        if g is not None and g not in TRACKED_GROUPS:
            errors.append(f"muscles: {m} maps to unknown group {g}")
    for exp in EXPERIENCES:
        lo, hi = c.muscles.bands.get(exp, (0, 0))
        if not 0 < lo <= hi:
            errors.append(f"muscles: band for {exp} missing or invalid")


def _shops(errors: list[str], c: Catalog) -> None:
    if sorted(c.shops) != sorted(SHOP_IDS):
        errors.append(f"shops: ids must be {SHOP_IDS}")
    for s in c.shops.values():
        if not 0.8 <= s.price_factor <= 1.2:
            errors.append(f"shop {s.id}: price_factor outside 0.8-1.2")
        if not s.leaflet_url.startswith("https://"):
            errors.append(f"shop {s.id}: leaflet_url must be https")


def _meta(errors: list[str], c: Catalog) -> None:
    if tuple(s.id for s in c.meta.sections) != SECTIONS:
        errors.append(f"meta: sections must be {SECTIONS} in walking order")
    for g in c.meta.exclusion_groups:
        if not g.groups or any(x not in GROUPS for x in g.groups):
            errors.append(f"meta: exclusion group {g.id} maps to unknown groups")
    for slot in ("breakfast", "snack1", "lunch", "snack", "dinner"):
        if slot not in c.meta.slot_labels:
            errors.append(f"meta: slot label for {slot} missing")
    for diet, chip, reason in c.meta.coverage_exempt:
        if diet not in DIETS or not reason:
            errors.append(f"meta: bad coverage exemption {diet}/{chip}")
    for a, b in combinations(c.meta.same_name_ok, 2):
        if a == b:
            errors.append(f"meta: duplicate same_name_ok {a}")


def png_size(data: bytes) -> tuple[int, int] | None:
    """Width and height from a PNG's header (IHDR); nothing is decoded. None: not a PNG."""
    if len(data) < 24 or not data.startswith(PNG_SIGNATURE) or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return int(w), int(h)


def _pictures(errors: list[str], c: Catalog) -> None:
    """Rule 2: every picture file is there, a small PNG, named by its hash, credited once."""
    m = c.media
    folder = m.folder / "exercises"
    credited = Counter(r.file for r in m.credits)
    named: set[str] = set()
    for ex_id, item in sorted(m.items.items()):
        pic = item.image
        if pic is None:
            continue
        e = f"media {ex_id}"
        named.add(pic.file)
        if not re.fullmatch(re.escape(ex_id) + r"-[0-9a-f]{8}\.png", pic.file):
            errors.append(f"{e}: picture name {pic.file!r} is not <id>-<8 hex>.png")
            continue
        path = folder / pic.file
        if not path.is_file():
            errors.append(f"{e}: picture {pic.file} is missing")
            continue
        data = path.read_bytes()
        if len(data) > PICTURE_MAX_BYTES:
            errors.append(f"{e}: picture {pic.file} is {len(data)} bytes (max {PICTURE_MAX_BYTES})")
        size = png_size(data)
        if size is None:
            errors.append(f"{e}: picture {pic.file} is not a PNG")
        elif size != (pic.w, pic.h):
            errors.append(f"{e}: picture {pic.file} is {size[0]}x{size[1]}, not {pic.w}x{pic.h}")
        if hashlib.sha256(data).hexdigest()[:8] != pic.file[-12:-4]:
            errors.append(f"{e}: picture {pic.file} does not match the hash in its name")
        if credited[pic.file] != 1:
            errors.append(f"{e}: picture {pic.file} has {credited[pic.file]} credit rows (needs 1)")
        if not pic.alt.strip() or len(pic.alt) > ALT_MAX:
            errors.append(f"{e}: alt text must be 1-{ALT_MAX} characters")
        if pic.shows is not None and not 0 < len(pic.shows) <= SHOWS_MAX:
            errors.append(f"{e}: shows must be 1-{SHOWS_MAX} characters")
    for row in m.credits:
        if row.file not in named:
            errors.append(f"media credits: row for {row.file} has no picture")
        elif not row.file.startswith(row.exercise_id + "-"):
            errors.append(f"media credits: {row.file} names exercise {row.exercise_id}")
        if row.licence not in MEDIA_LICENCES:
            errors.append(f"media credits: {row.file} licence {row.licence!r} not allowed")
        for name in ("title", "author", "source_url", "licence_url", "changes", "upstream_ref"):
            if not str(getattr(row, name)).strip():
                errors.append(f"media credits: {row.file} has no {name}")
        for url in (row.source_url, row.licence_url, row.after_url):
            if url is not None and urlparse(url).scheme != "https":
                errors.append(f"media credits: {row.file} link is not https")
    total = 0
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            total += path.stat().st_size
            if path.name not in named:
                errors.append(f"media: file {path.name} is not a catalog picture")
    if total > MEDIA_FOLDER_MAX_BYTES:
        errors.append(f"media: pictures take {total} bytes (max {MEDIA_FOLDER_MAX_BYTES})")


def media_errors(c: Catalog) -> list[str]:
    """Only the media rules: quick, for tests and the vendor tools."""
    errors: list[str] = []
    _media(errors, c)
    return errors


def _media(errors: list[str], c: Catalog) -> None:
    """The media rules 1, 3, 4 and 5 (rule 2 is :func:`_pictures`)."""
    m = c.media
    for key, ch in m.channels.items():
        if not ID_RE.match(key) or not ch.name.strip():
            errors.append(f"media channel {key!r}: needs a kebab-case key and a name")
        url = urlparse(ch.url)
        if url.scheme != "https" or url.hostname not in CHANNEL_HOSTS:
            errors.append(f"media channel {key}: url must be https://www.youtube.com/...")
    for ex_id, item in sorted(m.items.items()):
        e = f"media {ex_id}"
        if ex_id not in c.exercises:
            errors.append(f"{e}: not a catalog exercise")
            continue
        if item.image_of is not None:
            other = m.items.get(item.image_of)
            if item.image is not None:
                errors.append(f"{e}: has a picture and image_of")
            elif item.image_of == ex_id or item.image_of not in c.exercises:
                errors.append(f"{e}: image_of {item.image_of} is not another exercise")
            elif other is None or other.image is None:
                errors.append(f"{e}: image_of {item.image_of} has no picture of its own")
        if item.steps and not STEPS_MIN <= len(item.steps) <= STEPS_MAX:
            errors.append(f"{e}: needs {STEPS_MIN}-{STEPS_MAX} steps, has {len(item.steps)}")
        for n, step in enumerate(item.steps, 1):
            if not STEP_CHARS[0] <= len(step) <= STEP_CHARS[1] or not step.endswith("."):
                errors.append(
                    f"{e}: step {n} must be {STEP_CHARS[0]}-{STEP_CHARS[1]} characters "
                    "and end with a full stop"
                )
        v = item.video
        if v is not None:
            if not VIDEO_ID_RE.match(v.id):
                errors.append(f"{e}: video id {v.id!r} is not 11 YouTube characters")
            if v.channel not in m.channels:
                errors.append(f"{e}: video channel {v.channel!r} is not in channels")
            if not v.title.strip() or len(v.title) > VIDEO_TITLE_MAX:
                errors.append(f"{e}: video title must be 1-{VIDEO_TITLE_MAX} characters")
            if v.seconds is not None and v.seconds <= 0:
                errors.append(f"{e}: video seconds must be > 0")
            if not v.url.startswith(YOUTUBE_WATCH):  # pragma: no cover - built from the id
                errors.append(f"{e}: video url")
    _pictures(errors, c)
    _media_coverage(errors, c)


def _media_coverage(errors: list[str], c: Catalog) -> None:
    """Rule 5: steps for every exercise in use, pictures for the main ones, floors overall."""
    m = c.media
    exempt = dict(c.meta.media_exempt)
    for ex_id, reason in exempt.items():
        if ex_id not in c.exercises or not reason.strip():
            errors.append(f"meta: media_exempt {ex_id} needs a catalog exercise and a reason")
    live = [x for x in c.exercises.values() if not x.retired]
    for x in sorted(live, key=lambda x: x.id):
        item = m.items.get(x.id)
        if item is None or not item.steps:
            errors.append(f"media {x.id}: no steps")
        if x.rank in MAIN_RANKS and m.picture(x.id) is None and x.id not in exempt:
            errors.append(f"media {x.id}: ranked {x.rank} in {x.pattern} and has no picture")
        elif x.id in exempt and m.picture(x.id) is not None:
            errors.append(f"meta: media_exempt {x.id} has a picture now (drop the exemption)")
    pictures = sum(m.picture(x.id) is not None for x in live)
    videos = sum(item.video is not None for k, item in m.items.items() if k in c.exercises)
    if pictures < MIN_PICTURES:
        errors.append(f"media: {pictures} exercises have a picture (at least {MIN_PICTURES})")
    if videos < MIN_VIDEOS:
        errors.append(f"media: {videos} exercises have a video (at least {MIN_VIDEOS})")


def _references(errors: list[str], c: Catalog) -> None:
    for ing in c.ingredients.values():
        if not ing.retired and not ing.staple and not ing.shops:
            errors.append(f"ingredient {ing.id}: no shop sells it")


def validate(c: Catalog, folder: Path) -> list[str]:
    """Every catalog rule. An empty list means the catalog is good."""
    errors: list[str] = []
    counts = raw_counts(folder)
    for kind in ("ingredients", "recipes", "exercises", "shops"):
        if counts[kind] != len(getattr(c, kind)):
            errors.append(f"{kind}: duplicate ids collapse ({counts[kind]} rows)")
    for kind in ("ingredients", "recipes", "exercises", "shops"):
        _ids(errors, kind, raw_ids(folder, kind), c.ids_lock.get(kind, ()))
    _meta(errors, c)
    _shops(errors, c)
    _muscles(errors, c)
    for ing in c.ingredients.values():
        _ingredient(errors, c, ing)
    for r in c.recipes.values():
        _recipe(errors, c, r)
    _references(errors, c)
    _coverage(errors, c)
    before = len(errors)
    _exercises(errors, c)
    if len(errors) == before:
        _programs(errors, c)
    _media(errors, c)
    return errors


def counts(c: Catalog) -> dict[str, int]:
    """Headline numbers for the report and the acceptance list."""
    return {
        "ingredients": sum(not i.retired for i in c.ingredients.values()),
        "recipes_easy": sum(r.easy and not r.side and not r.retired for r in c.recipes.values()),
        "recipes": len(c.recipes),
        "exercises": sum(not x.retired for x in c.exercises.values()),
        "exercise_pictures": sum(
            c.media.picture(x.id) is not None for x in c.exercises.values() if not x.retired
        ),
        "exercise_videos": sum(i.video is not None for i in c.media.items.values()),
    }
