"""Create the gifts tables: calendars, photos, doors, share links, reactions, ideas.

Revision ID: gifts0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "gifts0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("gifts",)
depends_on: str | Sequence[str] | None = None

KINDS = "'gift','note','photo','experience','riddle','hint'"
PREP = "'idea','to_buy','ordered','arrived','wrapped','ready'"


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


def upgrade() -> None:
    op.create_table(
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

    op.create_table(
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

    op.create_table(
        "gifts_doors",
        sa.Column("id", sa.Integer, primary_key=True),
        _calendar(),
        sa.Column("day", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("title", sa.String(120), nullable=True),
        sa.Column("message", sa.Text, nullable=True),
        sa.Column("find_hint", sa.String(300), nullable=True),
        sa.Column(
            "photo_id",
            sa.Integer,
            sa.ForeignKey("gifts_photos.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.CheckConstraint(f"kind IN ({KINDS})"),
        sa.CheckConstraint(f"prep_status IN ({PREP})"),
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

    op.create_table(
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


def downgrade() -> None:
    op.drop_index("ix_gifts_ideas_owner_user_id", "gifts_ideas")
    op.drop_table("gifts_ideas")
    op.drop_index("ix_gifts_reactions_door_id", "gifts_reactions")
    op.drop_table("gifts_reactions")
    op.drop_index("ix_gifts_share_links_calendar_id", "gifts_share_links")
    op.drop_table("gifts_share_links")
    op.drop_index("ix_gifts_doors_calendar_id", "gifts_doors")
    op.drop_table("gifts_doors")
    op.drop_index("ix_gifts_photos_calendar_id", "gifts_photos")
    op.drop_index("ix_gifts_photos_owner_user_id", "gifts_photos")
    op.drop_table("gifts_photos")
    op.drop_index("ix_gifts_calendars_owner_user_id", "gifts_calendars")
    op.drop_table("gifts_calendars")
