"""Synthetic data in every member table, and table dumps to compare databases.

``fill_member`` runs the demo seed (profile, targets, plans, logs, weights, programs,
workouts, sets) and adds one row to each table the demo leaves empty, then checks that every
member table found by ``account.scopes()`` holds a row: a new table makes it fail until it is
filled here too, so the export and delete tests keep covering everything.
"""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, func, inspect, select, text
from sqlalchemy.orm import Session

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.crypto import Keyring
from homehub_fitness.demo import seed_demo
from homehub_fitness.models import (
    Availability,
    BotAction,
    BotDialog,
    DeviceActivity,
    DeviceDay,
    Email,
    ExercisePrefs,
    ExerciseSwap,
    JournalNote,
    MemberAlias,
    Notify,
    Photo,
    PreviewRow,
    PriceRow,
    ShoppingState,
    Suggestion,
    WeekPrefs,
)
from homehub_fitness.services import account, devices, members, workouts
from tests.conftest import data_key

BOT_TABLES = {
    "fitness_bot_chats", "fitness_bot_state", "fitness_bot_link_codes", "fitness_bot_outbox",
    "fitness_bot_dialogs", "fitness_bot_actions",
}  # fmt: skip
LOG_TABLES = {"fitness_journal", "fitness_photos", "fitness_member_aliases", "fitness_bot_posts"}
SWAP_TABLES = {"fitness_exercise_swaps"}  # fitness0006
MEDIA_TABLES = {"fitness_media_status", "fitness_bot_files"}  # fitness0007
NOTIFY_TABLES = {"fitness_notify", "fitness_previews"}  # fitness0008
EMAIL_TABLES = {"fitness_emails"}  # fitness0009
DEVICE_TABLES = {"fitness_device_activities"}  # fitness0010
DAY_TABLES = {"fitness_device_days"}  # fitness0011
# fitness0012: the one column added to a table that was there before
ADDED_COLUMNS = {("fitness_workouts", "rpe")}
# everything after fitness0002
NEW_TABLES = (
    {"fitness_members", "fitness_audit"}
    | BOT_TABLES
    | LOG_TABLES
    | SWAP_TABLES
    | MEDIA_TABLES
    | NOTIFY_TABLES
    | EMAIL_TABLES
    | DEVICE_TABLES
    | DAY_TABLES
)
NOTE = "synthetic note: slept badly"  # a made-up journal text the raw database must not show
ADDRESS = "member{}@example.org"  # a made-up mail address (a reserved domain), sealed per member


def test_keys(db: Session) -> Keyring:
    """The keyring of the data key next to this test database (tests/conftest.py: data_key)."""
    folder = Path(str(db.get_bind().engine.url.database)).parent
    return Keyring.from_files(data_key(folder))


def _seed(db: Session, member_id: int, today: date, present: set[str]) -> None:
    """The demo seed. On a schema from before ``fitness0006`` (the migration tests fill an old
    database with today's code) there is no swap table to read: no swaps, as there were none.
    The same before ``fitness0010``: no watch table, so no session has a watch activity. Before
    ``fitness0012`` a session has no ``rpe`` to show: the finish's answer is not built."""
    real = (
        workouts.load_swaps, devices.settle, devices.for_workout, devices.detach,
        workouts.workout_out,
    )  # fmt: skip
    columns = {c["name"] for c in inspect(db.get_bind()).get_columns("fitness_workouts")}
    if "rpe" not in columns:
        workouts.workout_out = lambda ctx, w: {}
    if "fitness_exercise_swaps" not in present:
        workouts.load_swaps = lambda ctx: {}
    if "fitness_device_activities" not in present:
        devices.settle = lambda ctx: 0
        devices.for_workout = lambda ctx, w: None
        devices.detach = lambda ctx, workout_id: None
    try:
        seed_demo(db, member_id, default_catalog(), today, log=lambda _line: None)
    finally:
        (
            workouts.load_swaps, devices.settle, devices.for_workout, devices.detach,
            workouts.workout_out,
        ) = real  # fmt: skip


def fill_member(db: Session, member_id: int, today: date, audit: bool = True) -> None:
    present = set(inspect(db.get_bind()).get_table_names())  # older schemas lack the bot's
    _seed(db, member_id, today, present)
    week = f"{today.isocalendar().year}-W{today.isocalendar().week:02d}"
    db.add_all(
        [
            PriceRow(
                user_id=member_id, ingredient_id="chicken-breast", shop_id="lidl", source="owner",
                price_eur=Decimal("7.29"), amount=Decimal(1000), unit="g",
                unit_price_eur=Decimal("7.29"), observed_on=today,
            ),
            WeekPrefs(user_id=member_id, week=week, shop_id="lidl", days=[1, 2, 3]),
            Availability(user_id=member_id, ingredient_id="salt", shop_id="lidl", available=False),
            ShoppingState(
                user_id=member_id, week=week, ingredient_id="salt", checked=True, client_ts=1
            ),
            ExercisePrefs(user_id=member_id, exercise_id="plank", rest_s=45),
            Suggestion(
                user_id=member_id, kind="deload", status="dismissed", key=f"test:{member_id}",
                payload={}, snooze_until=today,
            ),
        ]
    )  # fmt: skip
    if "fitness_bot_dialogs" in present:
        at = datetime(today.year, today.month, today.day, 6)  # fresh: no clean-up takes it
        db.add(BotDialog(user_id=member_id, kind="forget", step="1", data={}, updated_at=at))
        db.add(
            BotAction(
                user_id=member_id, kind="lift", chat_id=-100 - member_id, message_id=1,
                payload={}, created_at=at,
            )
        )  # fmt: skip
    if "fitness_journal" in present:
        keys = test_keys(db)
        db.add_all(
            [
                JournalNote(
                    user_id=member_id, date=today, key_id=keys.current_id,
                    body=keys.seal(member_id, "journal", NOTE.encode()),
                    source_chat_id=-100 - member_id, source_message_id=1,
                ),
                Photo(
                    user_id=member_id, date=today, file="0" * 32 + ".hfb", size=10,
                    sha256="0" * 64, tg_file_unique_id=f"u{member_id}",
                    caption=keys.seal(member_id, "caption", b"week 1"), key_id=keys.current_id,
                ),
                MemberAlias(user_id=member_id, alias="bp", exercise_id="barbell-bench-press"),
            ]
        )  # fmt: skip
    if "fitness_exercise_swaps" in present:
        db.add(
            ExerciseSwap(
                user_id=member_id, exercise_id="bench-press", replacement_id="dumbbell-bench-press"
            )
        )
    if "fitness_notify" in present:
        at = datetime(today.year, today.month, today.day, 16)
        db.add(Notify(user_id=member_id, preview="telegram", preview_time="18:00", updated_at=at))
        db.add(
            PreviewRow(
                user_id=member_id, for_date=today, channel="telegram", state="sent", attempts=1,
                claimed_at=at, sent_at=at, message_ids={"summary": 1, "cards": []},
            )
        )  # fmt: skip
    if "fitness_emails" in present:
        keys = test_keys(db)
        at = datetime(today.year, today.month, today.day, 6)
        address = ADDRESS.format(member_id)
        db.add(
            Email(
                user_id=member_id, address=keys.seal(member_id, "email", address.encode()),
                masked="m•••@e•••.org", key_id=keys.current_id, state="active", code_tries=0,
                code_due=False, code_mails=1, code_day=today, consent_at=at,
                consent_version="2026-12b", asked_at=at, soft_fails=0, updated_at=at,
            )
        )  # fmt: skip
    if "fitness_device_activities" in present:
        at = datetime(today.year, today.month, today.day, 17)
        db.add(
            DeviceActivity(
                user_id=member_id, source="fit_upload", external_id=f"{member_id:064x}",
                device="Garmin Forerunner 265", sport="strength", started_at=at, duration_s=3120,
                avg_hr=118, max_hr=156, kcal=310, zones=[240, 900, 1200, 480, 120],
                aerobic_te=Decimal("2.4"), sets_n=2, avg_rest_s=120, match="none", created_at=at,
                sets=[
                    {"start_s": 300, "duration_s": 40, "kind": "active", "reps": 8,
                     "weight_kg": None},
                    {"start_s": 460, "duration_s": 42, "kind": "active", "reps": 8,
                     "weight_kg": None},
                ],
            )
        )  # fmt: skip
    if "fitness_device_days" in present:  # the owner's nights from a Garmin key
        db.add(
            DeviceDay(
                user_id=member_id, date=today, sleep_min=402, hrv_ms=48, resting_hr=52,
                body_battery_high=81, body_battery_low=22, stress_avg=31,
                fetched_at=datetime(today.year, today.month, today.day, 5),
            )
        )  # fmt: skip
    if audit:
        members.audit(
            db, "consent", datetime(2026, 11, 1), actor_id=member_id, subject_id=member_id
        )
    db.commit()
    for name, scope in account.scopes().items():
        if name not in present:
            continue
        n = db.scalar(  # counted: an older schema may lack a column of today's table
            select(func.count()).select_from(scope.table).where(scope.where(member_id))
        )
        assert (n or 0) > 0, f"fill_member leaves {name} empty for member {member_id}: add a row"


def add_importer_price(db: Session, today: date) -> None:
    db.add(
        PriceRow(
            user_id=None, ingredient_id="oats", shop_id=None, source="import:test",
            price_eur=Decimal("1.19"), amount=Decimal(500), unit="g",
            unit_price_eur=Decimal("2.38"), observed_on=today,
        )
    )  # fmt: skip
    db.commit()


def dump(
    engine: Engine,
    skip: set[str] | None = None,
    skip_columns: set[tuple[str, str]] | None = None,
) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every table (SQLite, in rowid order), but alembic's and ``skip``, and
    without the ``(table, column)`` pairs of ``skip_columns`` (a column a migration added)."""
    found = inspect(engine)
    names = sorted(set(found.get_table_names()) - {"alembic_version"} - (skip or set()))
    out = {}
    with engine.connect() as conn:
        for n in names:
            cols = [
                c["name"]
                for c in found.get_columns(n)
                if (n, c["name"]) not in (skip_columns or set())
            ]
            listed = ", ".join(f'"{c}"' for c in cols)
            rows = conn.execute(text(f'SELECT {listed} FROM "{n}" ORDER BY rowid'))
            out[n] = [tuple(r) for r in rows]
    return out


def columns(engine: Engine, table: str) -> list[str]:
    return [c["name"] for c in inspect(engine).get_columns(table)]


def schema(engine: Engine, skip: set[str] | None = None) -> list[tuple[Any, ...]]:
    """Every table and index definition SQLite stores, but those of ``skip`` tables."""
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name")
        ).all()
    return [tuple(r) for r in rows if r.tbl_name not in (skip or set())]
