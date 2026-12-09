"""Shared service helpers: the request context, domain errors, profile and target lookups."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, NoReturn

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_fitness import crypto
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.config import FitnessConfig
from homehub_fitness.engine.mealplan import SLOTS_BY_MEALS
from homehub_fitness.engine.trend import ewma
from homehub_fitness.models import Profile, Target, Weight


@dataclass
class Ctx:
    """What every service function gets. ``user_id`` is the member id (``fitness_members.id``)."""

    db: Session
    user_id: int
    catalog: Catalog
    today: date
    config: FitnessConfig
    now: Callable[[], datetime]


class FitnessError(Exception):
    """A domain error with an HTTP status and a stable code.

    Services raise it without knowing about the web: the API answers it as
    ``{"detail": {"code": ..., "message": ...}}`` with ``status`` (``register`` adds the
    handler), the bot and the command line read ``code`` and ``message``.
    """

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message


def fail(status: int, code: str, message: str) -> NoReturn:
    """Raise a :class:`FitnessError`."""
    raise FitnessError(status, code, message)


def not_found(what: str) -> NoReturn:
    fail(404, "not_found", f"{what} not found")


def keyring(ctx: Ctx) -> crypto.Keyring:
    """The data key that seals journal notes and photos; 503 ``locked`` when it is missing.

    Only what needs the key asks for it, so every other route works without it.
    """
    try:
        return crypto.keyring_for(ctx.config)
    except crypto.MasterKeyError:
        fail(503, "locked", "The data key is missing: journal notes and photos are locked")


def num(x: Decimal | float | int | None) -> float | None:
    return None if x is None else float(x)


def money(x: float | Decimal) -> float:
    return round(float(x), 2)


def get_profile(ctx: Ctx) -> Profile | None:
    return ctx.db.scalar(select(Profile).where(Profile.user_id == ctx.user_id))


def require_profile(ctx: Ctx) -> Profile:
    profile = get_profile(ctx)
    if profile is None:
        fail(409, "no_profile", "Set up Fitness first")
    return profile


def current_target(ctx: Ctx, on: date | None = None) -> Target | None:
    """Latest ``effective_from <= on`` (ties: newest row); else the earliest row."""
    day = on or ctx.today
    row = ctx.db.scalar(
        select(Target)
        .where(Target.user_id == ctx.user_id, Target.effective_from <= day)
        .order_by(Target.effective_from.desc(), Target.id.desc())
        .limit(1)
    )
    if row is None:
        row = ctx.db.scalar(
            select(Target)
            .where(Target.user_id == ctx.user_id)
            .order_by(Target.effective_from, Target.id)
            .limit(1)
        )
    return row


def require_target(ctx: Ctx) -> Target:
    t = current_target(ctx)
    if t is None:
        fail(409, "no_profile", "Set up Fitness first")
    return t


def weights_series(ctx: Ctx) -> list[tuple[date, float, float]]:
    rows = ctx.db.scalars(
        select(Weight).where(Weight.user_id == ctx.user_id).order_by(Weight.date)
    ).all()
    return ewma([(w.date, float(w.kg)) for w in rows])


def current_weight(ctx: Ctx, profile: Profile) -> float:
    """The latest trend weight with >= 3 weigh-ins, else the setup weight."""
    series = [s for s in weights_series(ctx) if s[0] <= ctx.today]
    if len(series) >= 3:
        return round(series[-1][2], 2)
    return float(profile.weight_kg)


def slots_for(meals: int) -> list[str]:
    return [s for s, _ in SLOTS_BY_MEALS[meals]]


def slot_label(c: Catalog, slot: str, slots: list[str]) -> str:
    labels = c.meta.slot_labels
    if slot == "snack" and "snack1" in slots:
        return labels.get("snack_after_snack1", "Afternoon snack")
    return labels.get(slot, slot.title())


def iso(d: date | datetime | None) -> str | None:
    return None if d is None else d.isoformat()


def target_dict(t: Target) -> dict[str, Any]:
    from homehub_fitness.engine.targets import fibre_goal

    return {
        "kcal": t.kcal,
        "protein_g": t.protein_g,
        "fat_g": t.fat_g,
        "carbs_g": t.carbs_g,
        "fibre_g": fibre_goal(t.kcal),
        "effective_from": t.effective_from.isoformat(),
    }


WEEKDAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# The training level in words. The stored values stay ``new``, ``some``
# and ``experienced``; the bot, mail and the API field ``experience_label`` say these words and
# no screen writes its own (the Hub's copy is ``ui/units.ts: levelWord``; a test keeps the two
# the same). The level is the member's own statement: no app tests it.
LEVEL_WORDS: dict[str, str] = {
    "new": "Beginner",
    "some": "Intermediate",
    "experienced": "Advanced",
}
LEVEL_HELP: dict[str, str] = {
    "new": "under 6 months of steady lifting",
    "some": "6 months to 2 years",
    "experienced": "2 years or more",
}


def level_word(experience: str | None) -> str:
    return LEVEL_WORDS.get(str(experience), str(experience or ""))
