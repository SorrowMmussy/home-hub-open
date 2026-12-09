"""The calendar becomes the owner's private gift planner: nobody opens it from a link.

Dropped: share links, reactions, riddles, reveal times, the recipient's language, theme, intro and
finale, and the split between "what they see" and "your planning".
Kept, with its data: calendars, doors, photos, ideas. Every text the owner typed on a door stays:
the item name (else the title) is the gift name; the find hint, the private note, the message, a
second title and a riddle all move into the notes. ``ready`` becomes ``wrapped`` (nothing has been
given yet), and ``draft``/``live`` become ``active``.

The four kept tables are read, dropped and built again, children first. SQLite cannot drop a
column that a CHECK names, and dropping a parent table there deletes its children's rows through
the foreign keys; with every row re-inserted by this migration, neither can lose anything.

Revision ID: gifts0002
Revises: gifts0001
Create Date: 2026-11-29
"""

from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "gifts0002"
down_revision: str | None = "gifts0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

Row = Mapping[str, Any]

GIFT_STATUSES = "'idea','to_buy','ordered','arrived','wrapped','given'"
OLD_KINDS = "'gift','note','photo','experience','riddle','hint'"
OLD_PREP = "'idea','to_buy','ordered','arrived','wrapped','ready'"
# Children first: no table is dropped while another still points at it.
KEPT = ("gifts_ideas", "gifts_doors", "gifts_photos", "gifts_calendars")
INDEXES = {
    "gifts_ideas": ("ix_gifts_ideas_owner_user_id", "ix_gifts_ideas_calendar_id"),
    "gifts_doors": ("ix_gifts_doors_calendar_id",),
    "gifts_photos": ("ix_gifts_photos_owner_user_id", "ix_gifts_photos_calendar_id"),
    "gifts_calendars": ("ix_gifts_calendars_owner_user_id",),
}


def _owner() -> sa.Column[int]:
    return sa.Column(
        "owner_user_id",
        sa.Integer,
        sa.ForeignKey("core_users.id", ondelete="CASCADE"),
        nullable=False,
    )


def _calendar(nullable: bool = False) -> sa.Column[int]:
    return sa.Column(
        "calendar_id",
        sa.Integer,
        sa.ForeignKey("gifts_calendars.id", ondelete="CASCADE"),
        nullable=nullable,
    )


def _photo() -> sa.Column[int]:
    return sa.Column(
        "photo_id", sa.Integer, sa.ForeignKey("gifts_photos.id", ondelete="SET NULL"), nullable=True
    )


def _read_and_drop() -> dict[str, list[dict[str, Any]]]:
    """Every row of the kept tables, then the tables are gone (children first)."""
    bind = op.get_bind()
    existing = {index["name"] for name in KEPT for index in sa.inspect(bind).get_indexes(name)}
    rows: dict[str, list[dict[str, Any]]] = {}
    for name in KEPT:
        table = sa.Table(name, sa.MetaData(), autoload_with=bind)
        rows[name] = [dict(row) for row in bind.execute(sa.select(table)).mappings()]
    for name in KEPT:
        for index in INDEXES[name]:
            if index in existing:
                op.drop_index(index, name)
        op.drop_table(name)
    return rows


def _insert(table: sa.Table, rows: list[dict[str, Any]]) -> None:
    if rows:
        op.bulk_insert(table, rows)


def _photos_table() -> sa.Table:
    table = op.create_table(
        "gifts_photos",
        sa.Column("id", sa.Integer, primary_key=True),
        _owner(),
        _calendar(),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("mime", sa.String(32), nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False),
        sa.Column("width", sa.Integer, nullable=False),
        sa.Column("height", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_gifts_photos_owner_user_id", "gifts_photos", ["owner_user_id"])
    op.create_index("ix_gifts_photos_calendar_id", "gifts_photos", ["calendar_id"])
    return table


# -------------------------------------------------------------------------------- upgrade


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def gift_name(door: Row) -> str | None:
    return _text(door["item_name"]) or _text(door["title"]) or None


def notes(door: Row) -> str | None:
    """Everything else the owner typed on the door, the "where to hide" line first."""
    parts = [_text(door["find_hint"]), _text(door["private_note"])]
    title = _text(door["title"])
    if title and _text(door["item_name"]) and title != _text(door["item_name"]):
        parts.append(title)
    parts.append(_text(door["message"]))
    question, answer = _text(door["riddle_question"]), _text(door["riddle_answer"])
    if question or answer:
        parts.append("Riddle: " + " = ".join(part for part in (question, answer) if part))
    return "\n".join(part for part in parts if part) or None


def upgrade() -> None:
    # The first statement that changes data. On SQLite it also opens the transaction (the driver
    # starts one only before INSERT/UPDATE/DELETE), so a failure below rolls everything back.
    op.execute("DELETE FROM gifts_reactions")
    op.execute("DELETE FROM gifts_share_links")
    op.drop_index("ix_gifts_reactions_door_id", "gifts_reactions")
    op.drop_table("gifts_reactions")
    op.drop_index("ix_gifts_share_links_calendar_id", "gifts_share_links")
    op.drop_table("gifts_share_links")
    old = _read_and_drop()

    calendars = op.create_table(
        "gifts_calendars",
        sa.Column("id", sa.Integer, primary_key=True),
        _owner(),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("recipient_name", sa.String(80), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("days", sa.Integer, nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("budget_cents", sa.Integer, nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("days BETWEEN 1 AND 31"),
        sa.CheckConstraint("status IN ('active','archived')"),
    )
    op.create_index("ix_gifts_calendars_owner_user_id", "gifts_calendars", ["owner_user_id"])
    photos = _photos_table()
    doors = op.create_table(
        "gifts_doors",
        sa.Column("id", sa.Integer, primary_key=True),
        _calendar(),
        sa.Column("day", sa.Integer, nullable=False),
        sa.Column("gift_name", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("shop", sa.String(80), nullable=True),
        sa.Column("link_url", sa.String(500), nullable=True),
        sa.Column("price_cents", sa.Integer, nullable=True),
        sa.Column("source", sa.String(8), nullable=True),
        sa.Column("buy_by", sa.Date, nullable=True),
        sa.Column("status", sa.String(8), nullable=False),
        _photo(),
        sa.Column("updated_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("calendar_id", "day"),
        sa.CheckConstraint("day BETWEEN 1 AND 31"),
        sa.CheckConstraint(f"status IN ({GIFT_STATUSES})"),
        sa.CheckConstraint("source IS NULL OR source IN ('shop','online')"),
    )
    op.create_index("ix_gifts_doors_calendar_id", "gifts_doors", ["calendar_id"])
    ideas = op.create_table(
        "gifts_ideas",
        sa.Column("id", sa.Integer, primary_key=True),
        _owner(),
        _calendar(),
        sa.Column("text", sa.String(300), nullable=False),
        sa.Column("price_cents", sa.Integer, nullable=True),
        sa.Column("link_url", sa.String(500), nullable=True),
        sa.Column("used_day", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_gifts_ideas_owner_user_id", "gifts_ideas", ["owner_user_id"])
    op.create_index("ix_gifts_ideas_calendar_id", "gifts_ideas", ["calendar_id"])

    kept = [c.name for c in calendars.columns]
    _insert(
        calendars,
        [
            {name: row[name] for name in kept}
            | {"status": "archived" if row["status"] == "archived" else "active"}
            for row in old["gifts_calendars"]
        ],
    )
    _insert(photos, old["gifts_photos"])
    _insert(
        doors,
        [
            {
                "id": row["id"],
                "calendar_id": row["calendar_id"],
                "day": row["day"],
                "gift_name": gift_name(row),
                "notes": notes(row),
                "shop": row["shop"],
                "link_url": row["link_url"],
                "price_cents": row["price_cents"],
                "source": None,
                "buy_by": None,
                "status": "wrapped" if row["prep_status"] == "ready" else row["prep_status"],
                "photo_id": row["photo_id"],
                "updated_at": row["updated_at"],
            }
            for row in old["gifts_doors"]
        ],
    )
    _insert(
        ideas,
        [
            {
                "id": row["id"],
                "owner_user_id": row["owner_user_id"],
                "calendar_id": row["calendar_id"],
                "text": row["text"],
                "price_cents": row["price_cents"],
                "link_url": row["link_url"],
                "used_day": None,
                "created_at": row["created_at"],
            }
            for row in old["gifts_ideas"]
            if row["calendar_id"] is not None  # an idea now always belongs to a calendar
        ],
    )


# ------------------------------------------------------------------------------ downgrade


def downgrade() -> None:
    """Back to the gifts0001 tables. Links, reactions and riddles do not come back."""
    op.execute("UPDATE gifts_doors SET status = 'wrapped' WHERE status = 'given'")
    new = _read_and_drop()

    calendars = op.create_table(
        "gifts_calendars",
        sa.Column("id", sa.Integer, primary_key=True),
        _owner(),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("recipient_name", sa.String(80), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("days", sa.Integer, nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("recipient_language", sa.String(2), nullable=False),
        sa.Column("theme", sa.String(16), nullable=False),
        sa.Column("intro_message", sa.Text, nullable=True),
        sa.Column("finale_message", sa.Text, nullable=True),
        sa.Column("budget_cents", sa.Integer, nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("layout_seed", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("days BETWEEN 1 AND 31"),
        sa.CheckConstraint("recipient_language IN ('en','lt')"),
        sa.CheckConstraint("theme IN ('classic','snow','midnight')"),
        sa.CheckConstraint("status IN ('draft','live','archived')"),
    )
    op.create_index("ix_gifts_calendars_owner_user_id", "gifts_calendars", ["owner_user_id"])
    photos = _photos_table()
    doors = op.create_table(
        "gifts_doors",
        sa.Column("id", sa.Integer, primary_key=True),
        _calendar(),
        sa.Column("day", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("title", sa.String(120), nullable=True),
        sa.Column("message", sa.Text, nullable=True),
        sa.Column("find_hint", sa.String(300), nullable=True),
        _photo(),
        sa.Column("reveal_at_time", sa.String(5), nullable=True),
        sa.Column("riddle_question", sa.String(300), nullable=True),
        sa.Column("riddle_answer", sa.String(300), nullable=True),
        sa.Column("item_name", sa.String(120), nullable=True),
        sa.Column("price_cents", sa.Integer, nullable=True),
        sa.Column("shop", sa.String(80), nullable=True),
        sa.Column("link_url", sa.String(500), nullable=True),
        sa.Column("prep_status", sa.String(8), nullable=False),
        sa.Column("private_note", sa.Text, nullable=True),
        sa.Column("first_opened_at", sa.DateTime, nullable=True),
        sa.Column("riddle_solved_at", sa.DateTime, nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("calendar_id", "day"),
        sa.CheckConstraint("day BETWEEN 1 AND 31"),
        sa.CheckConstraint(f"kind IN ({OLD_KINDS})"),
        sa.CheckConstraint(f"prep_status IN ({OLD_PREP})"),
    )
    op.create_index("ix_gifts_doors_calendar_id", "gifts_doors", ["calendar_id"])
    op.create_table(
        "gifts_share_links",
        sa.Column("id", sa.Integer, primary_key=True),
        _calendar(),
        sa.Column("token_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("revoked_at", sa.DateTime, nullable=True),
        sa.Column("last_opened_at", sa.DateTime, nullable=True),
        sa.Column("open_count", sa.Integer, nullable=False),
    )
    op.create_index("ix_gifts_share_links_calendar_id", "gifts_share_links", ["calendar_id"])
    op.create_table(
        "gifts_reactions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "door_id",
            sa.Integer,
            sa.ForeignKey("gifts_doors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("text", sa.String(280), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("kind IN ('heart','reply')"),
    )
    op.create_index("ix_gifts_reactions_door_id", "gifts_reactions", ["door_id"])
    ideas = op.create_table(
        "gifts_ideas",
        sa.Column("id", sa.Integer, primary_key=True),
        _owner(),
        _calendar(nullable=True),
        sa.Column("text", sa.String(300), nullable=False),
        sa.Column("kind", sa.String(12), nullable=True),
        sa.Column("price_cents", sa.Integer, nullable=True),
        sa.Column("link_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_gifts_ideas_owner_user_id", "gifts_ideas", ["owner_user_id"])

    _insert(
        calendars,
        [
            row
            | {
                "status": "archived" if row["status"] == "archived" else "draft",
                "recipient_language": "en",
                "theme": "classic",
                "intro_message": None,
                "finale_message": None,
                "layout_seed": 0,
            }
            for row in new["gifts_calendars"]
        ],
    )
    _insert(photos, new["gifts_photos"])
    _insert(
        doors,
        [
            {
                "id": row["id"],
                "calendar_id": row["calendar_id"],
                "day": row["day"],
                "kind": "gift",
                "title": None,
                "message": None,
                "find_hint": None,
                "photo_id": row["photo_id"],
                "reveal_at_time": None,
                "riddle_question": None,
                "riddle_answer": None,
                "item_name": row["gift_name"],
                "price_cents": row["price_cents"],
                "shop": row["shop"],
                "link_url": row["link_url"],
                "prep_status": row["status"],
                "private_note": row["notes"],
                "first_opened_at": None,
                "riddle_solved_at": None,
                "updated_at": row["updated_at"],
            }
            for row in new["gifts_doors"]
        ],
    )
    _insert(
        ideas,
        [
            {key: row[key] for key in row if key != "used_day"} | {"kind": None}
            for row in new["gifts_ideas"]
        ],
    )
