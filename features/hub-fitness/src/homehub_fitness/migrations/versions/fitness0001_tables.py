"""Create the fitness tables.

Revision ID: fitness0001
Revises:
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fitness0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("fitness",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fitness_availability",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("ingredient_id", sa.String(length=60), nullable=False),
        sa.Column("shop_id", sa.String(length=20), nullable=False),
        sa.Column("available", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "ingredient_id", "shop_id"),
    )
    op.create_table(
        "fitness_exercise_prefs",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.String(length=60), nullable=False),
        sa.Column("step_kg", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("rep_lo", sa.Integer(), nullable=True),
        sa.Column("rep_hi", sa.Integer(), nullable=True),
        sa.Column("rest_s", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("user_id", "exercise_id"),
    )
    op.create_table(
        "fitness_meal_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("slot", sa.String(length=10), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("recipe_id", sa.String(length=60), nullable=True),
        sa.Column("portion", sa.Numeric(precision=4, scale=2), nullable=True),
        sa.Column("kcal", sa.Integer(), nullable=False),
        sa.Column("protein_g", sa.Integer(), nullable=False),
        sa.Column("fat_g", sa.Integer(), nullable=True),
        sa.Column("carbs_g", sa.Integer(), nullable=True),
        sa.Column("label", sa.String(length=100), nullable=True),
        sa.Column("client_id", sa.String(length=36), nullable=False),
        sa.Column("client_ts", sa.BigInteger(), nullable=False),
        sa.Column("logged_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_id"),
    )
    op.create_index(
        "ix_fitness_meal_logs_user_date", "fitness_meal_logs", ["user_id", "date"], unique=False
    )
    op.create_index(
        "uq_fitness_meal_logs_slot",
        "fitness_meal_logs",
        ["user_id", "date", "slot"],
        unique=True,
        sqlite_where=sa.text("slot IS NOT NULL"),
        postgresql_where=sa.text("slot IS NOT NULL"),
    )
    op.create_table(
        "fitness_meal_plans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("week", sa.String(length=8), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("parent_version", sa.Integer(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("shop_id", sa.String(length=20), nullable=False),
        sa.Column("score", sa.JSON(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("generator_version", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "week", "version", name="uq_fitness_meal_plans_version"),
    )
    op.create_index(
        "ix_fitness_meal_plans_current",
        "fitness_meal_plans",
        ["user_id", "week", "is_current"],
        unique=False,
    )
    op.create_table(
        "fitness_prices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("ingredient_id", sa.String(length=60), nullable=False),
        sa.Column("shop_id", sa.String(length=20), nullable=True),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("price_eur", sa.Numeric(precision=8, scale=2), nullable=False),
        sa.Column("amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("unit", sa.String(length=3), nullable=False),
        sa.Column("unit_price_eur", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("is_promo", sa.Boolean(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("url", sa.String(length=1000), nullable=True),
        sa.Column("observed_on", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_fitness_prices_lookup",
        "fitness_prices",
        ["ingredient_id", "shop_id", "source", "observed_on"],
        unique=False,
    )
    op.create_index(
        "uq_fitness_prices_owner",
        "fitness_prices",
        ["user_id", "ingredient_id", "shop_id"],
        unique=True,
        sqlite_where=sa.text("source = 'owner'"),
        postgresql_where=sa.text("source = 'owner'"),
    )
    op.create_table(
        "fitness_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("sex", sa.String(length=1), nullable=False),
        sa.Column("birth_year", sa.Integer(), nullable=False),
        sa.Column("height_cm", sa.Float(), nullable=False),
        sa.Column("weight_kg", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("activity", sa.String(length=12), nullable=False),
        sa.Column("goal", sa.String(length=10), nullable=False),
        sa.Column("pace", sa.String(length=10), nullable=False),
        sa.Column("training_days", sa.Integer(), nullable=False),
        sa.Column("training_weekdays", sa.JSON(), nullable=False),
        sa.Column("session_min", sa.Integer(), nullable=False),
        sa.Column("experience", sa.String(length=12), nullable=False),
        sa.Column("equipment", sa.JSON(), nullable=False),
        sa.Column("diet", sa.String(length=12), nullable=False),
        sa.Column("exclude_groups", sa.JSON(), nullable=False),
        sa.Column("exclude_ingredients", sa.JSON(), nullable=False),
        sa.Column("max_cook_min", sa.Integer(), nullable=False),
        sa.Column("meals_per_day", sa.Integer(), nullable=False),
        sa.Column("weekly_budget_eur", sa.Numeric(precision=7, scale=2), nullable=False),
        sa.Column("shops", sa.JSON(), nullable=False),
        sa.Column("protein_g_per_kg", sa.Float(), nullable=True),
        sa.Column("meal_prep", sa.Boolean(), nullable=False),
        sa.Column("wake_lock", sa.Boolean(), nullable=False),
        sa.Column("vibrate", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_table(
        "fitness_programs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("template", sa.String(length=20), nullable=False),
        sa.Column("days_per_week", sa.Integer(), nullable=False),
        sa.Column("weekdays", sa.JSON(), nullable=False),
        sa.Column("equipment", sa.JSON(), nullable=False),
        sa.Column("experience", sa.String(length=12), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_deload_on", sa.Date(), nullable=True),
        sa.Column("generator_version", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_fitness_programs_active", "fitness_programs", ["user_id", "is_active"], unique=False
    )
    op.create_table(
        "fitness_shopping_states",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("week", sa.String(length=8), nullable=False),
        sa.Column("ingredient_id", sa.String(length=60), nullable=False),
        sa.Column("checked", sa.Boolean(), nullable=False),
        sa.Column("checked_amount", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("at_home", sa.Boolean(), nullable=False),
        sa.Column("buy_staple", sa.Boolean(), nullable=False),
        sa.Column("client_ts", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "week", "ingredient_id", name="uq_fitness_shopping_item"),
    )
    op.create_table(
        "fitness_suggestions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("snooze_until", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "key", name="uq_fitness_suggestions_key"),
    )
    op.create_index(
        "ix_fitness_suggestions_status", "fitness_suggestions", ["user_id", "status"], unique=False
    )
    op.create_table(
        "fitness_targets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("kcal", sa.Integer(), nullable=False),
        sa.Column("protein_g", sa.Integer(), nullable=False),
        sa.Column("fat_g", sa.Integer(), nullable=False),
        sa.Column("carbs_g", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=10), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_fitness_targets_user_from",
        "fitness_targets",
        ["user_id", "effective_from"],
        unique=False,
    )
    op.create_table(
        "fitness_week_prefs",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("week", sa.String(length=8), nullable=False),
        sa.Column("shop_id", sa.String(length=20), nullable=True),
        sa.Column("days", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("user_id", "week"),
    )
    op.create_table(
        "fitness_weights",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("kg", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "date", name="uq_fitness_weights_day"),
    )
    op.create_table(
        "fitness_workouts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("program_id", sa.Integer(), nullable=True),
        sa.Column("program_day_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("is_deload", sa.Boolean(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("notes", sa.String(length=500), nullable=False),
        sa.Column("client_id", sa.String(length=36), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_id"),
    )
    op.create_index(
        "ix_fitness_workouts_user_date", "fitness_workouts", ["user_id", "date"], unique=False
    )
    op.create_table(
        "fitness_meal_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("slot", sa.String(length=10), nullable=False),
        sa.Column("slot_order", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("recipe_id", sa.String(length=60), nullable=False),
        sa.Column("portion", sa.Numeric(precision=4, scale=2), nullable=False),
        sa.Column("cook_entry_id", sa.Integer(), nullable=True),
        sa.Column("locked", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["fitness_meal_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "date", "slot", name="uq_fitness_meal_entries_slot"),
    )
    op.create_index(
        op.f("ix_fitness_meal_entries_plan_id"), "fitness_meal_entries", ["plan_id"], unique=False
    )
    op.create_table(
        "fitness_program_days",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("program_id", sa.Integer(), nullable=False),
        sa.Column("day_index", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["program_id"], ["fitness_programs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("program_id", "day_index", name="uq_fitness_program_days_index"),
    )
    op.create_table(
        "fitness_workout_exercises",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("workout_id", sa.Integer(), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.String(length=60), nullable=False),
        sa.Column("slot_id", sa.Integer(), nullable=True),
        sa.Column("swapped_from", sa.String(length=60), nullable=True),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("sets_planned", sa.Integer(), nullable=False),
        sa.Column("rep_lo", sa.Integer(), nullable=False),
        sa.Column("rep_hi", sa.Integer(), nullable=False),
        sa.Column("rest_s", sa.Integer(), nullable=False),
        sa.Column("target_weight_kg", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("target_reps", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["workout_id"], ["fitness_workouts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_fitness_workout_exercises_exercise_id"),
        "fitness_workout_exercises",
        ["exercise_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fitness_workout_exercises_workout_id"),
        "fitness_workout_exercises",
        ["workout_id"],
        unique=False,
    )
    op.create_table(
        "fitness_program_slots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("program_day_id", sa.Integer(), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column("pattern", sa.String(length=20), nullable=False),
        sa.Column("exercise_id", sa.String(length=60), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("sets", sa.Integer(), nullable=False),
        sa.Column("rep_lo", sa.Integer(), nullable=False),
        sa.Column("rep_hi", sa.Integer(), nullable=False),
        sa.Column("rest_s", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["program_day_id"], ["fitness_program_days.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("program_day_id", "order", name="uq_fitness_program_slots_order"),
    )
    op.create_table(
        "fitness_workout_sets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("workout_exercise_id", sa.Integer(), nullable=False),
        sa.Column("client_id", sa.String(length=80), nullable=False),
        sa.Column("set_index", sa.Integer(), nullable=False),
        sa.Column("weight_kg", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("reps", sa.Integer(), nullable=True),
        sa.Column("seconds", sa.Integer(), nullable=True),
        sa.Column("done", sa.Boolean(), nullable=False),
        sa.Column("done_at", sa.DateTime(), nullable=True),
        sa.Column("is_warmup", sa.Boolean(), nullable=False),
        sa.Column("client_ts", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workout_exercise_id"], ["fitness_workout_exercises.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_id"),
    )
    op.create_index(
        op.f("ix_fitness_workout_sets_workout_exercise_id"),
        "fitness_workout_sets",
        ["workout_exercise_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_fitness_workout_sets_workout_exercise_id"), table_name="fitness_workout_sets"
    )
    op.drop_table("fitness_workout_sets")
    op.drop_table("fitness_program_slots")
    op.drop_index(
        op.f("ix_fitness_workout_exercises_workout_id"), table_name="fitness_workout_exercises"
    )
    op.drop_index(
        op.f("ix_fitness_workout_exercises_exercise_id"), table_name="fitness_workout_exercises"
    )
    op.drop_table("fitness_workout_exercises")
    op.drop_table("fitness_program_days")
    op.drop_index(op.f("ix_fitness_meal_entries_plan_id"), table_name="fitness_meal_entries")
    op.drop_table("fitness_meal_entries")
    op.drop_index("ix_fitness_workouts_user_date", table_name="fitness_workouts")
    op.drop_table("fitness_workouts")
    op.drop_table("fitness_weights")
    op.drop_table("fitness_week_prefs")
    op.drop_index("ix_fitness_targets_user_from", table_name="fitness_targets")
    op.drop_table("fitness_targets")
    op.drop_index("ix_fitness_suggestions_status", table_name="fitness_suggestions")
    op.drop_table("fitness_suggestions")
    op.drop_table("fitness_shopping_states")
    op.drop_index("ix_fitness_programs_active", table_name="fitness_programs")
    op.drop_table("fitness_programs")
    op.drop_table("fitness_profiles")
    op.drop_index(
        "uq_fitness_prices_owner",
        table_name="fitness_prices",
        sqlite_where=sa.text("source = 'owner'"),
        postgresql_where=sa.text("source = 'owner'"),
    )
    op.drop_index("ix_fitness_prices_lookup", table_name="fitness_prices")
    op.drop_table("fitness_prices")
    op.drop_index("ix_fitness_meal_plans_current", table_name="fitness_meal_plans")
    op.drop_table("fitness_meal_plans")
    op.drop_index(
        "uq_fitness_meal_logs_slot",
        table_name="fitness_meal_logs",
        sqlite_where=sa.text("slot IS NOT NULL"),
        postgresql_where=sa.text("slot IS NOT NULL"),
    )
    op.drop_index("ix_fitness_meal_logs_user_date", table_name="fitness_meal_logs")
    op.drop_table("fitness_meal_logs")
    op.drop_table("fitness_exercise_prefs")
    op.drop_table("fitness_availability")
