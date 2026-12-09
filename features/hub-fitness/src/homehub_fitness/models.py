"""Fitness tables. All use the ``fitness_`` prefix and the module's own Base.

Every member table carries ``user_id``: the member id, ``fitness_members.id`` (indexed, no
foreign key, so no existing row changed when members came). A Hub user's member id is their
core ``core_users.id``; a Telegram-only member's id is above ``TELEGRAM_ID_BASE``. Every
query filters by the context's member. Catalog references are string ids; there are no catalog
tables. Timestamps are naive UTC; ``Date`` columns are Vilnius dates.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    FetchedValue,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (SQLite keeps no time zones)."""
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    """The module's own declarative base, so its metadata never mixes with the core's."""

    type_annotation_map: ClassVar[dict[Any, Any]] = {
        dict[str, Any]: JSON,
        list[Any]: JSON,
        list[int]: JSON,
        list[str]: JSON,
    }


class Profile(Base):
    __tablename__ = "fitness_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, unique=True)
    sex: Mapped[str] = mapped_column(String(1))
    birth_year: Mapped[int] = mapped_column(Integer)
    height_cm: Mapped[float] = mapped_column(Float)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    activity: Mapped[str] = mapped_column(String(12))
    goal: Mapped[str] = mapped_column(String(10))
    pace: Mapped[str] = mapped_column(String(10))
    training_days: Mapped[int] = mapped_column(Integer)
    training_weekdays: Mapped[list[int]] = mapped_column(JSON)
    session_min: Mapped[int] = mapped_column(Integer)
    experience: Mapped[str] = mapped_column(String(12))
    equipment: Mapped[list[str]] = mapped_column(JSON)
    diet: Mapped[str] = mapped_column(String(12))
    exclude_groups: Mapped[list[str]] = mapped_column(JSON)
    exclude_ingredients: Mapped[list[str]] = mapped_column(JSON)
    max_cook_min: Mapped[int] = mapped_column(Integer)
    meals_per_day: Mapped[int] = mapped_column(Integer)
    weekly_budget_eur: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    shops: Mapped[list[str]] = mapped_column(JSON)
    protein_g_per_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    meal_prep: Mapped[bool] = mapped_column(Boolean, default=True)
    wake_lock: Mapped[bool] = mapped_column(Boolean, default=True)
    vibrate: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Target(Base):
    __tablename__ = "fitness_targets"
    __table_args__ = (Index("ix_fitness_targets_user_from", "user_id", "effective_from"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    effective_from: Mapped[date] = mapped_column(Date)
    kcal: Mapped[int] = mapped_column(Integer)
    protein_g: Mapped[int] = mapped_column(Integer)
    fat_g: Mapped[int] = mapped_column(Integer)
    carbs_g: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(10))
    details: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MealPlan(Base):
    __tablename__ = "fitness_meal_plans"
    __table_args__ = (
        UniqueConstraint("user_id", "week", "version", name="uq_fitness_meal_plans_version"),
        Index("ix_fitness_meal_plans_current", "user_id", "week", "is_current"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    week: Mapped[str] = mapped_column(String(8))
    version: Mapped[int] = mapped_column(Integer)
    parent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean)
    seed: Mapped[int] = mapped_column(BigInteger)
    profile_version: Mapped[int] = mapped_column(Integer)
    target_id: Mapped[int] = mapped_column(Integer)
    shop_id: Mapped[str] = mapped_column(String(20))
    score: Mapped[dict[str, Any]] = mapped_column(JSON)
    warnings: Mapped[list[Any]] = mapped_column(JSON)
    generator_version: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MealEntry(Base):
    __tablename__ = "fitness_meal_entries"
    __table_args__ = (
        UniqueConstraint("plan_id", "date", "slot", name="uq_fitness_meal_entries_slot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("fitness_meal_plans.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date)
    slot: Mapped[str] = mapped_column(String(10))
    slot_order: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))
    recipe_id: Mapped[str] = mapped_column(String(60))
    portion: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    cook_entry_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)


class MealLog(Base):
    __tablename__ = "fitness_meal_logs"
    __table_args__ = (
        Index(
            "uq_fitness_meal_logs_slot",
            "user_id",
            "date",
            "slot",
            unique=True,
            sqlite_where=text("slot IS NOT NULL"),
            postgresql_where=text("slot IS NOT NULL"),
        ),
        Index("ix_fitness_meal_logs_user_date", "user_id", "date"),
        UniqueConstraint("user_id", "client_id", name="uq_fitness_meal_logs_client"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    slot: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(10))
    recipe_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    portion: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    kcal: Mapped[int] = mapped_column(Integer)
    protein_g: Mapped[int] = mapped_column(Integer)
    fat_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    carbs_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    client_id: Mapped[str] = mapped_column(String(36))
    client_ts: Mapped[int] = mapped_column(BigInteger)
    logged_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Weight(Base):
    __tablename__ = "fitness_weights"
    __table_args__ = (UniqueConstraint("user_id", "date", name="uq_fitness_weights_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    kg: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PriceRow(Base):
    __tablename__ = "fitness_prices"
    __table_args__ = (
        Index("ix_fitness_prices_lookup", "ingredient_id", "shop_id", "source", "observed_on"),
        Index(
            "uq_fitness_prices_owner",
            "user_id",
            "ingredient_id",
            "shop_id",
            unique=True,
            sqlite_where=text("source = 'owner'"),
            postgresql_where=text("source = 'owner'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ingredient_id: Mapped[str] = mapped_column(String(60))
    shop_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    price_eur: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit: Mapped[str] = mapped_column(String(3))
    unit_price_eur: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    is_promo: Mapped[bool] = mapped_column(Boolean, default=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    observed_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WeekPrefs(Base):
    __tablename__ = "fitness_week_prefs"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    week: Mapped[str] = mapped_column(String(8), primary_key=True)
    shop_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    days: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)


class Availability(Base):
    __tablename__ = "fitness_availability"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingredient_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    shop_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    available: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ShoppingState(Base):
    __tablename__ = "fitness_shopping_states"
    __table_args__ = (
        UniqueConstraint("user_id", "week", "ingredient_id", name="uq_fitness_shopping_item"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    week: Mapped[str] = mapped_column(String(8))
    ingredient_id: Mapped[str] = mapped_column(String(60))
    checked: Mapped[bool] = mapped_column(Boolean, default=False)
    checked_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    at_home: Mapped[bool] = mapped_column(Boolean, default=False)
    buy_staple: Mapped[bool] = mapped_column(Boolean, default=False)
    client_ts: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Program(Base):
    __tablename__ = "fitness_programs"
    __table_args__ = (Index("ix_fitness_programs_active", "user_id", "is_active"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    template: Mapped[str] = mapped_column(String(20))
    days_per_week: Mapped[int] = mapped_column(Integer)
    weekdays: Mapped[list[int]] = mapped_column(JSON)
    equipment: Mapped[list[str]] = mapped_column(JSON)
    experience: Mapped[str] = mapped_column(String(12))
    starts_on: Mapped[date] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean)
    last_deload_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    generator_version: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProgramDay(Base):
    __tablename__ = "fitness_program_days"
    __table_args__ = (
        UniqueConstraint("program_id", "day_index", name="uq_fitness_program_days_index"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("fitness_programs.id", ondelete="CASCADE"))
    day_index: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(40))
    weekday: Mapped[int] = mapped_column(Integer)


class ProgramSlot(Base):
    __tablename__ = "fitness_program_slots"
    __table_args__ = (
        UniqueConstraint("program_day_id", "order", name="uq_fitness_program_slots_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_day_id: Mapped[int] = mapped_column(
        ForeignKey("fitness_program_days.id", ondelete="CASCADE")
    )
    order: Mapped[int] = mapped_column(Integer)
    pattern: Mapped[str] = mapped_column(String(20))
    exercise_id: Mapped[str] = mapped_column(String(60))
    priority: Mapped[int] = mapped_column(Integer)
    sets: Mapped[int] = mapped_column(Integer)
    rep_lo: Mapped[int] = mapped_column(Integer)
    rep_hi: Mapped[int] = mapped_column(Integer)
    rest_s: Mapped[int] = mapped_column(Integer)


class Workout(Base):
    __tablename__ = "fitness_workouts"
    __table_args__ = (
        Index("ix_fitness_workouts_user_date", "user_id", "date"),
        UniqueConstraint("user_id", "client_id", name="uq_fitness_workouts_client"),
    )
    # ``rpe`` is not read back after an insert (see the column): an insert does not name it
    __mapper_args__ = {"eager_defaults": False}  # noqa: RUF012 - SQLAlchemy reads it as is

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(10))
    program_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    program_day_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(12))
    is_deload: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str] = mapped_column(String(500), default="")
    client_id: Mapped[str] = mapped_column(String(36))
    # How hard it was: the member's own 1 to 10 (session RPE, fitness0012); null until
    # answered. Deferred, and left to the database on insert (``FetchedValue``: no DDL), so a
    # plain ``select(Workout)`` or a new session never names it: today's code still reads and
    # fills a database from before fitness0012 (the migration tests do that).
    rpe: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True, deferred=True, server_default=FetchedValue()
    )


class WorkoutExercise(Base):
    __tablename__ = "fitness_workout_exercises"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workout_id: Mapped[int] = mapped_column(
        ForeignKey("fitness_workouts.id", ondelete="CASCADE"), index=True
    )
    order: Mapped[int] = mapped_column(Integer)
    exercise_id: Mapped[str] = mapped_column(String(60), index=True)
    slot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    swapped_from: Mapped[str | None] = mapped_column(String(60), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sets_planned: Mapped[int] = mapped_column(Integer)
    rep_lo: Mapped[int] = mapped_column(Integer)
    rep_hi: Mapped[int] = mapped_column(Integer)
    rest_s: Mapped[int] = mapped_column(Integer)
    target_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    target_reps: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)


class WorkoutSet(Base):
    __tablename__ = "fitness_workout_sets"
    __table_args__ = (
        UniqueConstraint("workout_exercise_id", "client_id", name="uq_fitness_workout_sets_client"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workout_exercise_id: Mapped[int] = mapped_column(
        ForeignKey("fitness_workout_exercises.id", ondelete="CASCADE"), index=True
    )
    client_id: Mapped[str] = mapped_column(String(80))
    set_index: Mapped[int] = mapped_column(Integer)
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_warmup: Mapped[bool] = mapped_column(Boolean, default=False)
    client_ts: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ExercisePrefs(Base):
    __tablename__ = "fitness_exercise_prefs"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exercise_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    step_kg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    rep_lo: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rep_hi: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rest_s: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ExerciseSwap(Base):
    """A swap the member made "from now on": they do ``replacement_id``
    instead of ``exercise_id``. The program generator reads these rows, so a new program keeps
    the choice. Catalog ids only; logs and weights never change with a swap."""

    __tablename__ = "fitness_exercise_swaps"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    exercise_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    replacement_id: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Suggestion(Base):
    __tablename__ = "fitness_suggestions"
    __table_args__ = (
        UniqueConstraint("user_id", "key", name="uq_fitness_suggestions_key"),
        Index("ix_fitness_suggestions_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(12))
    key: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    snooze_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# ``watch``: keep watch data; asked on the first file.
MEMBER_SETTINGS = ("announce_prs", "weekly_summary", "llm_text", "llm_photos", "coach", "watch")
TELEGRAM_ID_BASE = 1_000_000  # Telegram-only member ids start above it; Hub ids are core ids


def default_member_settings() -> dict[str, Any]:
    """A member's switches: all off until the member chooses."""
    return dict.fromkeys(MEMBER_SETTINGS, False)


class Member(Base):
    """One person with fitness data: a Hub login, a Telegram id, or both.

    ``id`` is set by the service, never by autoincrement: the core user id for Hub users, from
    ``TELEGRAM_ID_BASE + 1`` up for Telegram-only members. Ids are never reused; a forgotten
    member stays as a tombstone (``status='forgotten'``, personal columns NULL).
    """

    __tablename__ = "fitness_members"
    __table_args__ = (
        UniqueConstraint("core_user_id", name="uq_fitness_members_core_user"),
        UniqueConstraint("tg_user_id", name="uq_fitness_members_tg_user"),
        Index(
            "uq_fitness_members_owner",
            "role",
            unique=True,
            sqlite_where=text("role = 'owner'"),
            postgresql_where=text("role = 'owner'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    core_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tg_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tg_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role: Mapped[str] = mapped_column(String(8), default="member")
    status: Mapped[str] = mapped_column(String(10), default="active")
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consent_version: Mapped[str | None] = mapped_column(String(12), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    left_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delete_after: Mapped[date | None] = mapped_column(Date, nullable=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=default_member_settings)
    can_dm: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Audit(Base):
    """Who did what to whom. Codes and ids only: never text, names, weights."""

    __tablename__ = "fitness_audit"
    __table_args__ = (
        Index("ix_fitness_audit_at", "at"),
        Index("ix_fitness_audit_subject", "subject_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    detail: Mapped[str | None] = mapped_column(String(120), nullable=True)


# The Telegram bot. Chats, state, link codes and the outbox belong to no member
# (``account.GLOBAL_TABLES``); dialogs and actions carry ``user_id`` and are member data.


class BotChat(Base):
    """A Telegram group the bot was added to. It answers only where ``allowed`` (3.3 step 3)."""

    __tablename__ = "fitness_bot_chats"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str | None] = mapped_column(String(128), nullable=True)
    kind: Mapped[str] = mapped_column(String(12))
    allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    announce_prs: Mapped[bool] = mapped_column(Boolean, default=True)
    weekly_summary: Mapped[bool] = mapped_column(Boolean, default=True)
    added_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    left_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BotState(Base):
    """Small facts the bot keeps: ``offset``, ``instance``, ``heartbeat``, ``me``, job runs."""

    __tablename__ = "fitness_bot_state"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BotLinkCode(Base):
    """A one-time code from the Hub that binds a Telegram id to a Hub login."""

    __tablename__ = "fitness_bot_link_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    core_user_id: Mapped[int] = mapped_column(Integer, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BotOutbox(Base):
    """A Telegram call the bot makes for someone else (the web API, jobs). The web never sends."""

    __tablename__ = "fitness_bot_outbox"
    __table_args__ = (Index("ix_fitness_bot_outbox_sent", "sent_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    method: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(120), nullable=True)


class BotDialog(Base):
    """A member's open multi-step exchange in the private chat; expires after 24 h."""

    __tablename__ = "fitness_bot_dialogs"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(16))
    step: Mapped[str] = mapped_column(String(24))
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# An offered photo ([Save as progress photo] [Ignore]): its payload holds the Telegram file id,
# which can fetch the photo again, so an offer nobody answered goes when its button expires.
# The same holds for a watch file that waits for the member's "keep watch data?" answer.
ACTION_PHOTO_OFFER = "photo_ask"
ACTION_WATCH_OFFER = "watch_ask"
FILE_OFFERS = (ACTION_PHOTO_OFFER, ACTION_WATCH_OFFER)
PHOTO_OFFER_TTL = timedelta(hours=24)


class BotAction(Base):
    """What the bot did for one source message (natural key ``chat_id, message_id``; 3.2)."""

    __tablename__ = "fitness_bot_actions"
    __table_args__ = (
        UniqueConstraint("chat_id", "message_id", name="uq_fitness_bot_actions_source"),
        Index("ix_fitness_bot_actions_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    chat_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int] = mapped_column(BigInteger)
    reply_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# Journal notes, progress photos and the member's own exercise words.
# Free text and files of a member are sealed (``crypto.py``): ``body``, ``caption`` and the photo
# files hold blobs only, and ``key_id`` names the key that sealed them.


class JournalNote(Base):
    """A journal note. ``body`` is sealed; the source message is its natural key."""

    __tablename__ = "fitness_journal"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "source_chat_id", "source_message_id", name="uq_fitness_journal_source"
        ),
        Index("ix_fitness_journal_user_date", "user_id", "date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    body: Mapped[bytes] = mapped_column(LargeBinary)
    key_id: Mapped[str] = mapped_column(String(16))
    source_chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Photo(Base):
    """A progress photo: a sealed file ``<data_dir>/photos/<user_id>/<file>``. ``sha256`` is of
    the sealed file; ``size`` (column ``bytes``) is the photo's own size. Telegram's
    ``file_unique_id`` is the natural key."""

    __tablename__ = "fitness_photos"
    __table_args__ = (
        UniqueConstraint("user_id", "tg_file_unique_id", name="uq_fitness_photos_file"),
        Index("ix_fitness_photos_user_date", "user_id", "date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    file: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column("bytes", Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    tg_file_unique_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    caption: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    key_id: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MemberAlias(Base):
    """A word the member chose an exercise for when the bot asked (``Option.remember``)."""

    __tablename__ = "fitness_member_aliases"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    alias: Mapped[str] = mapped_column(String(80), primary_key=True)
    exercise_id: Mapped[str] = mapped_column(String(60))


class BotPost(Base):
    """Something the bot announces once: ``pr:<member>:<exercise>:<kind>:<date>`` or
    ``weekly:<chat>:<ISO week>``. Ids and codes only; the bot's own table."""

    __tablename__ = "fitness_bot_posts"

    key: Mapped[str] = mapped_column(String(96), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# Exercise media. Both belong to no member
# (``account.GLOBAL_TABLES``): catalog ids and Telegram file ids only.


class MediaStatus(Base):
    """What the weekly link check last heard of an exercise's video (oEmbed). ``ok``: True
    alive, False dead (two 404s in a row: hidden everywhere), None unsure or not checked."""

    __tablename__ = "fitness_media_status"

    exercise_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    video_id: Mapped[str] = mapped_column(String(11))
    ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    fails: Mapped[int] = mapped_column(Integer, default=0)
    code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BotFile(Base):
    """A catalog picture's Telegram ``file_id``: uploaded once, then sent by id."""

    __tablename__ = "fitness_bot_files"

    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    file_id: Mapped[str] = mapped_column(String(200))
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# Tomorrow's workout. Both are member data: the member's choices,
# and what was sent or decided for each day. Neither holds a message body.

PREVIEW_MODES = ("off", "telegram", "email", "both")
CARD_MODES = ("new", "all", "none")


class Notify(Base):
    """A member's notification choices; the row is made on the first change. ``tz`` None means
    the module's zone. ``recap`` and ``ask_effort``: the Monday recap, the effort question."""

    __tablename__ = "fitness_notify"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    tz: Mapped[str | None] = mapped_column(String(40), nullable=True)
    preview: Mapped[str] = mapped_column(String(8), default="off")
    preview_time: Mapped[str] = mapped_column(String(5), default="18:00")
    cards: Mapped[str] = mapped_column(String(4), default="new")
    recap: Mapped[bool] = mapped_column(Boolean, default=False)
    ask_effort: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PreviewRow(Base):
    """What was sent or decided for one member, day and channel: once (the unique key).

    ``channel``: ``telegram`` (the evening job), ``now`` (the member asked "show it now"; it
    never stands in the job's way), later ``email``. ``state``: ``claimed`` (written and
    committed before any send), ``sent``, ``failed`` (tried again, 3 attempts in all) or
    ``skipped`` with a ``reason`` (``rest``, ``no_program``, ``no_profile``, ``started``,
    ``no_dm``, ``error:<Type>``). ``message_ids``: ``{"summary": id, "cards": [ids]}`` of the
    Telegram messages, so a swap can edit the summary. Ids, dates and codes only."""

    __tablename__ = "fitness_previews"
    __table_args__ = (
        UniqueConstraint("user_id", "for_date", "channel", name="uq_fitness_previews_once"),
        Index("ix_fitness_previews_claimed", "claimed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    for_date: Mapped[date] = mapped_column(Date)
    channel: Mapped[str] = mapped_column(String(8))
    state: Mapped[str] = mapped_column(String(8))
    reason: Mapped[str | None] = mapped_column(String(24), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    claimed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    message_ids: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


# Tomorrow's workout by email: member data. The address is sealed
# (kind ``email``); no hash of it is kept anywhere.

EMAIL_STATES = ("asked", "approved", "active", "bounced", "complaint")


class Email(Base):
    """A member's mail address and where it stands, one row per member.

    ``state``: ``asked`` (typed and sealed; the owner has not approved the member yet),
    ``approved`` (a code is mailed or typed next), ``active`` (proved with the code), ``bounced``
    or ``complaint`` (stopped; the sealed address is erased). Stopping email or a decline
    deletes the row. ``address`` is the sealed address (``crypto``, kind ``email``), None once
    erased; ``masked`` is what the owner and the screens show (``a•••@g•••.com``).
    ``code_due``: the bot mails a fresh code next; the code itself is never stored, only
    ``code_hash``. ``code_mails`` counts the code mails of ``code_day`` (3 a day at most)."""

    __tablename__ = "fitness_emails"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    address: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    masked: Mapped[str] = mapped_column(String(40))
    key_id: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(10))
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    code_tries: Mapped[int] = mapped_column(Integer, default=0)
    code_due: Mapped[bool] = mapped_column(Boolean, default=False)
    code_mails: Mapped[int] = mapped_column(Integer, default=0)
    code_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    consent_at: Mapped[datetime] = mapped_column(DateTime)
    consent_version: Mapped[str] = mapped_column(String(12))
    asked_at: Mapped[datetime] = mapped_column(DateTime)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    soft_fails: Mapped[int] = mapped_column(Integer, default=0)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# Watch data: member data. What is kept of one recording: totals,
# the time in heart-rate zones, set and rest times. Never the file, a position or a per-second
# value: there is no column for one.

DEVICE_SOURCES = ("fit_upload", "garmin_personal")
DEVICE_MATCHES = ("auto", "manual", "none")


class DeviceActivity(Base):
    """One activity from a watch, once per member (``external_id``: the sha256 of the FIT
    file, or ``garmin:<activity id>``).

    ``device`` is a name from our own table of product numbers, never the file's free text.
    ``sport`` is our code (``engine/device.SPORT_WORDS``). ``started_at`` is naive UTC;
    ``duration_s`` the watch's timer. ``zones``: seconds in zones 1 to 5. ``sets``:
    ``[{start_s, duration_s, kind: active|rest, reps, weight_kg}]`` as the watch timed them
    (``sets_n`` active ones, ``avg_rest_s`` between them); reps and weights there are the
    watch's, never copied to the log. ``workout_id`` is the session it stands next to and
    ``match`` how it got there: ``auto`` (the matcher), ``manual`` (the member said so; with no
    session: "not one of mine", never matched again) or ``none`` (not matched yet)."""

    __tablename__ = "fitness_device_activities"
    __table_args__ = (
        UniqueConstraint("user_id", "external_id", name="uq_fitness_device_activities_once"),
        Index("ix_fitness_device_activities_user_start", "user_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(16))  # 12 until fitness0011
    external_id: Mapped[str] = mapped_column(String(64))
    device: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sport: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    duration_s: Mapped[int] = mapped_column(Integer)
    moving_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kcal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    zones: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    aerobic_te: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    anaerobic_te: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    load: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sets: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    sets_n: Mapped[int] = mapped_column(Integer, default=0)
    avg_rest_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    workout_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match: Mapped[str] = mapped_column(String(8), default="none")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DeviceDay(Base):
    """One night and day of the owner's watch, from Garmin's Personal API (the
    key's own member only). ``date`` is Garmin's calendar date: the day the member
    woke up, so the row of a date holds the night before it. Every number may be missing (a
    night without the watch). ``sleep_min``: measured sleep, naps not counted; ``hrv_ms``: the
    night's average HRV; ``resting_hr``, ``body_battery_high``/``_low`` and ``stress_avg`` (0 to
    100) of that day as far as it had gone at ``fetched_at``. Member data: export and delete find
    it by ``user_id``. Read by the recovery line (``engine/device.recovery_hint``), which changes
    no target."""

    __tablename__ = "fitness_device_days"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    sleep_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hrv_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resting_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    body_battery_high: Mapped[int | None] = mapped_column(Integer, nullable=True)
    body_battery_low: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stress_avg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


TABLES = tuple(sorted(Base.metadata.tables))
