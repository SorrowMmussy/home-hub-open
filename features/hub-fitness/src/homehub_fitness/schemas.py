"""Pydantic request bodies (validation errors answer 422). Responses are plain JSON
dicts."""

from datetime import date
from typing import Annotated, Literal

from fastapi import Path
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from homehub_fitness.engine.units import YEARS

Sex = Literal["m", "f"]
Activity = Literal["sedentary", "light", "moderate", "very", "extra"]
Goal = Literal["lose", "maintain", "gain"]
Pace = Literal["slow", "steady", "faster"]
Experience = Literal["new", "some", "experienced"]
EquipmentChip = Literal["gym", "dumbbells", "bench", "pullup-bar", "bands", "bodyweight"]
Diet = Literal["omnivore", "pescatarian", "vegetarian"]
Slot = Literal["breakfast", "snack1", "lunch", "snack", "dinner"]
PORTION_STEPS = {0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0}
MAX_ID = 2**31 - 1


def _in_years(d: date) -> date:
    if d.year not in YEARS:
        raise ValueError(f"dates must be in {YEARS.start}-{YEARS.stop - 1}")
    return d


# Bounded types: out-of-range ids overflowed SQLite and far dates overflowed date maths (500s).
Day = Annotated[date, AfterValidator(_in_years)]
Ts = Annotated[int, Field(ge=0, le=2**63 - 1)]
BodyId = Annotated[int, Field(ge=1, le=MAX_ID)]
Id = Annotated[int, Path(ge=1, le=MAX_ID)]
SetId = Annotated[str, Path(min_length=1, max_length=80)]
ExerciseId = Annotated[str, Path(min_length=1, max_length=60)]


class Strict(BaseModel):
    # No NaN/Infinity: one Infinity in checked_amount made the export invalid JSON.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ProfileIn(Strict):
    sex: Sex
    birth_year: int = Field(ge=1900, le=2100)
    height_cm: float = Field(ge=120, le=230)
    weight_kg: float = Field(ge=35, le=300)
    activity: Activity
    goal: Goal
    pace: Pace = "steady"
    training_days: int = Field(ge=2, le=6)
    training_weekdays: list[int] = Field(min_length=2, max_length=6)
    session_min: int = Field(ge=20, le=180)
    experience: Experience
    equipment: list[EquipmentChip] = Field(min_length=1, max_length=6)
    diet: Diet
    exclude_groups: list[str] = Field(default_factory=list, max_length=50)
    exclude_ingredients: list[str] = Field(default_factory=list, max_length=200)
    max_cook_min: int = Field(ge=10, le=120)
    meals_per_day: int = Field(ge=2, le=5)
    weekly_budget_eur: float = Field(ge=10, le=300)
    shops: list[str] = Field(min_length=1, max_length=10)
    protein_g_per_kg: float | None = Field(default=None, ge=1.6, le=2.2)
    meal_prep: bool = True
    wake_lock: bool = True
    vibrate: bool = True

    @model_validator(mode="after")
    def _check(self) -> "ProfileIn":
        days = self.training_weekdays
        if len(set(days)) != len(days) or any(not 1 <= d <= 7 for d in days):
            raise ValueError("training_weekdays must be distinct ISO weekdays 1-7")
        if len(days) != self.training_days:
            raise ValueError("training_weekdays must have training_days entries")
        if self.goal == "gain" and self.pace == "faster":
            raise ValueError("gain pace is slow or steady")
        for name in ("shops", "equipment", "exclude_groups", "exclude_ingredients"):
            items = getattr(self, name)
            if len(set(items)) != len(items):
                raise ValueError(f"{name} must be distinct")
        return self


class GenerateIn(Strict):
    seed: int | None = Field(default=None, ge=0, le=2**63 - 1)
    allow_repeats: bool = False


class PlanVersionIn(Strict):
    plan_version: BodyId


class EntryPatchIn(Strict):
    plan_version: BodyId
    recipe_id: str | None = None
    portion: float | None = None
    locked: bool | None = None
    cook_fresh: bool | None = None

    @model_validator(mode="after")
    def _check(self) -> "EntryPatchIn":
        if self.portion is not None and self.portion not in PORTION_STEPS:
            raise ValueError("portion must be 0.5-2.0 in 0.25 steps")
        if self.cook_fresh is False:
            raise ValueError("cook_fresh can only be true")
        return self


class LogIn(Strict):
    status: Literal["eaten", "skipped", "other"]
    kcal: int | None = Field(default=None, ge=0, le=5000)
    protein_g: int | None = Field(default=None, ge=0, le=300)
    label: str | None = Field(default=None, max_length=100)
    client_id: str = Field(min_length=1, max_length=36)
    client_ts: Ts

    @model_validator(mode="after")
    def _check(self) -> "LogIn":
        if self.status == "other" and self.kcal is None:
            raise ValueError("kcal is required for 'other'")
        return self


class ExtraIn(Strict):
    kcal: int = Field(ge=0, le=5000)
    protein_g: int | None = Field(default=None, ge=0, le=300)
    label: str | None = Field(default=None, max_length=100)
    client_id: str = Field(min_length=1, max_length=36)
    client_ts: Ts


class WeightIn(Strict):
    kg: float = Field(ge=35, le=300)


class ShoppingItemIn(Strict):
    checked: bool | None = None
    at_home: bool | None = None
    buy_staple: bool | None = None
    checked_amount: float | None = Field(default=None, ge=0, le=100000)
    client_ts: Ts


class WeekPrefsIn(Strict):
    shop_id: str | None = None
    days: list[int] | None = Field(default=None, max_length=7)

    @model_validator(mode="after")
    def _check(self) -> "WeekPrefsIn":
        days = self.days
        if days is not None and (
            not days or len(set(days)) != len(days) or any(not 1 <= d <= 7 for d in days)
        ):
            raise ValueError("days must be distinct ISO weekdays 1-7")
        return self


class PriceIn(Strict):
    shop_id: str | None = None
    price_eur: float = Field(gt=0, le=1000)
    amount: float = Field(gt=0, le=100000)
    unit: Literal["g", "ml", "pcs"]
    observed_on: Day | None = None


class AvailabilityIn(Strict):
    available: bool


class ExercisePrefsIn(Strict):
    step_kg: float | None = Field(default=None, gt=0, le=50)
    rep_lo: int | None = Field(default=None, ge=1, le=100)
    rep_hi: int | None = Field(default=None, ge=1, le=100)
    rest_s: int | None = Field(default=None, ge=0, le=900)

    @model_validator(mode="after")
    def _check(self) -> "ExercisePrefsIn":
        if self.rep_lo is not None and self.rep_hi is not None and self.rep_lo > self.rep_hi:
            raise ValueError("rep_lo must be <= rep_hi")
        return self


class ProgramGenerateIn(Strict):
    starts_on: Day | None = None


class SlotPatchIn(Strict):
    exercise_id: str | None = None
    sets: int | None = Field(default=None, ge=1, le=10)
    rep_lo: int | None = Field(default=None, ge=1, le=100)
    rep_hi: int | None = Field(default=None, ge=1, le=100)
    rest_s: int | None = Field(default=None, ge=0, le=900)


class WorkoutIn(Strict):
    date: Day
    kind: Literal["strength", "cardio"] = "strength"
    program_day_id: BodyId | None = None
    client_id: str = Field(min_length=1, max_length=36)


class NoteIn(Strict):
    note: str = Field(max_length=200)


class SetIn(Strict):
    workout_exercise_id: BodyId
    set_index: int = Field(ge=0, le=50)
    weight_kg: float | None = Field(default=None, ge=0, le=1000)
    reps: int | None = Field(default=None, ge=0, le=500)
    seconds: int | None = Field(default=None, ge=0, le=7200)
    done: bool
    is_warmup: bool = False
    client_ts: Ts


class AddExerciseIn(Strict):
    exercise_id: str


class SwapIn(Strict):
    exercise_id: str
    scope: Literal["today", "program"]


class SlotSwapIn(Strict):
    exercise_id: str = Field(min_length=1, max_length=60)


class NotifyIn(Strict):
    """``PUT /notify``: only the fields sent change. ``tz`` null = the module's zone. The zone,
    the time and the channel are checked by ``services/notify.put`` (422 with a code)."""

    tz: str | None = Field(default=None, max_length=40)
    preview: Literal["off", "telegram", "email", "both"] | None = None
    preview_time: str | None = Field(default=None, max_length=5)
    cards: Literal["new", "all", "none"] | None = None
    recap: bool | None = None  # the Monday recap in Telegram
    ask_effort: bool | None = None  # "how hard was it?" in Telegram after a session


class EmailIn(Strict):
    """``PUT /notify/email``: the address, and that the member agrees to the email text of
    ``consent_version`` (``GET /notify/email``'s ``consent``; the version of the words that were
    on the screen). Checked by ``services/emails.ask``."""

    address: str = Field(min_length=3, max_length=254)
    consent: Literal[True]
    consent_version: str = Field(min_length=1, max_length=12)


class EmailDecisionIn(Strict):
    """The owner's approve or decline of one email request: its ``stamp`` from
    ``GET /group``'s ``email_requests`` (a newer request is refused)."""

    stamp: int = Field(ge=0, le=10**17)


class CodeIn(Strict):
    """``POST /notify/email/confirm``: the 6 digits from the mail (spaces and dashes allowed)."""

    code: str = Field(min_length=6, max_length=12)


class WatchIn(Strict):
    """``PUT /devices/watch``: ``on: true`` agrees to the watch text of ``GET /devices/watch``."""

    on: bool


class ActivityMatchIn(Strict):
    """``POST /devices/activities/{id}/match``: the session, or null for "none of mine"."""

    workout_id: BodyId | None


class FinishIn(Strict):
    finished_at: str | None = Field(default=None, max_length=40)
    rpe: int | None = Field(default=None, ge=1, le=10)  # how hard it was


class WorkoutPatchIn(Strict):
    """``PATCH /workouts/{id}``: how hard it was, 1 to 10; null takes the answer back."""

    rpe: int | None = Field(ge=1, le=10)


class EmptyIn(Strict):
    pass
