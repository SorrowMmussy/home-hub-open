"""Morning data per person: every table gets ``space_id``; settings and days are keyed by it.

Revision ID: morning0002
Revises: morning0001

Every row that exists goes to the owner's private space (none is made when the tables are empty;
the migration refuses when rows exist and the Hub has no owner).

``morning_settings`` and ``morning_day`` change their primary key, so they are rebuilt by hand
(create ``<table>_new``, copy, drop, rename): a batch rebuild would lose the unnamed check on
``morning_settings.id``. The core runs migrations with SQLite foreign keys off and checks them
afterwards. ``morning_item`` and ``morning_mit`` keep their key and gain ``space_id`` in batch
mode, with their unnamed checks passed again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from homehub.core.migration_helpers import backfill_space, require_owner_space
from sqlalchemy.sql.schema import SchemaItem

revision: str = "morning0002"
down_revision: str | None = "morning0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = "core0003"

TABLES = ["morning_settings", "morning_day", "morning_item", "morning_mit"]

SETTINGS_COLUMNS = [
    "timezone",
    "wake_time",
    "work_start",
    "work_end",
    "peak",
    "peak_start",
    "peak_end",
    "focus_hours",
    "buffer_min",
    "nudge_morning",
    "nudge_evening",
    "tags",
    "show_win",
    "show_brain_dump",
    "show_if_then",
    "show_timebox",
    "show_intention",
    "updated_at",
]
DAY_COLUMNS = [
    "date",
    "mode",
    "step",
    "started_at",
    "committed_at",
    "duration_s",
    "evening_done_at",
    "sleep_hours",
    "sleep_quality",
    "energy",
    "mood",
    "win_yesterday",
    "if_then_when",
    "if_then_obstacle",
    "if_then_action",
    "intention_prompt",
    "intention_text",
    "good_thing",
    "lesson",
    "updated_at",
]


def _checks(table: str) -> tuple[sa.CheckConstraint, ...]:
    """The unnamed checks of ``morning0001``: a batch rebuild omits them unless passed again."""
    if table == "morning_item":
        return (
            sa.CheckConstraint(
                "state IN ('inbox','later','planned','next','leftover','done','dropped')"
            ),
        )
    return (
        sa.CheckConstraint("rank BETWEEN 1 AND 3"),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('done','missed')"),
    )


def _settings_columns() -> list[SchemaItem]:
    """Every column of ``morning_settings`` except its key, as in ``morning0001``."""
    return [
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("wake_time", sa.String(5), nullable=False),
        sa.Column("work_start", sa.String(5), nullable=False),
        sa.Column("work_end", sa.String(5), nullable=False),
        sa.Column("peak", sa.String(8), nullable=False),
        sa.Column("peak_start", sa.String(5), nullable=False),
        sa.Column("peak_end", sa.String(5), nullable=False),
        sa.Column("focus_hours", sa.Float, nullable=False),
        sa.Column("buffer_min", sa.Integer, nullable=False),
        sa.Column("nudge_morning", sa.String(5), nullable=True),
        sa.Column("nudge_evening", sa.String(5), nullable=True),
        sa.Column("tags", sa.String(200), nullable=False),
        sa.Column("show_win", sa.Boolean, nullable=False),
        sa.Column("show_brain_dump", sa.Boolean, nullable=False),
        sa.Column("show_if_then", sa.Boolean, nullable=False),
        sa.Column("show_timebox", sa.Boolean, nullable=False),
        sa.Column("show_intention", sa.Boolean, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=True),
    ]


def _day_columns() -> list[SchemaItem]:
    """Every column of ``morning_day`` except ``date``, as in ``morning0001``."""
    return [
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("step", sa.String(16), nullable=True),
        sa.Column("started_at", sa.DateTime, nullable=True),
        sa.Column("committed_at", sa.DateTime, nullable=True),
        sa.Column("duration_s", sa.Integer, nullable=True),
        sa.Column("evening_done_at", sa.DateTime, nullable=True),
        sa.Column("sleep_hours", sa.Float, nullable=True),
        sa.Column("sleep_quality", sa.SmallInteger, nullable=True),
        sa.Column("energy", sa.SmallInteger, nullable=True),
        sa.Column("mood", sa.SmallInteger, nullable=True),
        sa.Column("win_yesterday", sa.String(200), nullable=True),
        sa.Column("if_then_when", sa.String(200), nullable=True),
        sa.Column("if_then_obstacle", sa.String(200), nullable=True),
        sa.Column("if_then_action", sa.String(200), nullable=True),
        sa.Column("intention_prompt", sa.String(16), nullable=True),
        sa.Column("intention_text", sa.String(300), nullable=True),
        sa.Column("good_thing", sa.String(300), nullable=True),
        sa.Column("lesson", sa.String(300), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=True),
        sa.CheckConstraint("mode IN ('full','short')"),
        sa.CheckConstraint("sleep_quality BETWEEN 1 AND 5"),
        sa.CheckConstraint("energy BETWEEN 1 AND 5"),
        sa.CheckConstraint("mood BETWEEN 1 AND 5"),
    ]


def _space_column(*, primary_key: bool = False) -> sa.Column[int]:
    return sa.Column(
        "space_id",
        sa.Integer,
        sa.ForeignKey("core_spaces.id"),
        nullable=False,
        primary_key=primary_key,
        autoincrement=False,
    )


def _swap(table: str, columns: list[str], select_list: str, space: int | None = None) -> None:
    """Copy ``table`` into ``<table>_new`` (already made), drop it, rename the new one."""
    names = ", ".join(columns)
    op.get_bind().execute(
        sa.text(f"INSERT INTO {table}_new ({names}) SELECT {select_list} FROM {table}"),  # noqa: S608
        {"space": space},
    )
    op.drop_table(table)
    op.rename_table(f"{table}_new", table)


def _space_ids(bind: sa.Connection) -> set[int]:
    found: set[int] = set()
    for table in TABLES:
        rows = bind.execute(sa.text(f"SELECT DISTINCT space_id FROM {table}"))  # noqa: S608
        found.update(int(r[0]) for r in rows if r[0] is not None)
    return found


def upgrade() -> None:
    bind = op.get_bind()
    # Before any DDL: whose rows are these? (None: all four tables are empty.)
    space = require_owner_space(bind, TABLES)

    op.create_table("morning_settings_new", _space_column(primary_key=True), *_settings_columns())
    _swap(
        "morning_settings",
        ["space_id", *SETTINGS_COLUMNS],
        f":space, {', '.join(SETTINGS_COLUMNS)}",
        space,
    )

    op.create_table(
        "morning_day_new",
        _space_column(),
        sa.Column("date", sa.Date, nullable=False),
        *_day_columns(),
        sa.PrimaryKeyConstraint("space_id", "date"),
    )
    _swap("morning_day", ["space_id", *DAY_COLUMNS], f":space, {', '.join(DAY_COLUMNS)}", space)

    for table in ("morning_item", "morning_mit"):
        op.add_column(table, sa.Column("space_id", sa.Integer, nullable=True))
        if space is not None:
            backfill_space(bind, table, space)
        with op.batch_alter_table(table, table_args=_checks(table)) as batch:
            batch.alter_column("space_id", existing_type=sa.Integer, nullable=False)
            batch.create_foreign_key(f"fk_{table}_space", "core_spaces", ["space_id"], ["id"])
            batch.create_index(f"ix_{table}_space_id", ["space_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if len(_space_ids(bind)) > 1:
        raise RuntimeError(
            "morning rows belong to more than one person; refusing to merge them into one Hub"
        )

    for table in ("morning_mit", "morning_item"):
        with op.batch_alter_table(table, table_args=_checks(table)) as batch:
            batch.drop_index(f"ix_{table}_space_id")
            batch.drop_constraint(f"fk_{table}_space", type_="foreignkey")
            batch.drop_column("space_id")

    op.create_table(
        "morning_day_new",
        sa.Column("date", sa.Date, primary_key=True),
        *_day_columns(),
    )
    _swap("morning_day", DAY_COLUMNS, ", ".join(DAY_COLUMNS))

    op.create_table(
        "morning_settings_new",
        sa.Column("id", sa.Integer, primary_key=True),
        *_settings_columns(),
        sa.CheckConstraint("id = 1"),
    )
    _swap("morning_settings", ["id", *SETTINGS_COLUMNS], f"1, {', '.join(SETTINGS_COLUMNS)}")
