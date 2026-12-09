"""SQLAlchemy models. Every table uses the ``morning_`` prefix, as the module convention requires.

Every table is per person: all four inherit ``SpaceScoped`` and live in the person's private
space (the module declares ``spaces="personal"``); the session guard limits every query to it.

- ``morning_settings``: one row per space: the person's time zone and nudge times.
- ``morning_day``: one row per (space, date): when the one thing was picked (``committed_at``),
  the optional "when" line (``if_then_when``), the evening answer (``did_it``) and the win
  (``good_thing``).
- ``morning_item``: anything to do: inbox, later, planned, done or dropped.
- ``morning_mit``: one row per (date, item) on a day's plan; rank 1 is the one thing, 2 and 3 are
  the extras. An item picked again on another day gets a new row, so every day keeps its history.

The flow uses a small part of these tables. Columns of the old ritual (check-in,
estimates, timebox, timers, hours, steps) and the item states ``next`` and ``leftover`` stay so old
rows keep reading; nothing writes them any more, and ``next`` / ``leftover`` read as the inbox.
"""

from datetime import date, datetime

from homehub.core.scope import SpaceScoped
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

MAX_TITLE = 200
MAX_TAG = 20
MAX_SHORT_TEXT = 200
MAX_LONG_TEXT = 300

# Item states.
INBOX = "inbox"  # captured (brain dump, quick add), not sorted yet
LATER = "later"  # parked on purpose
PLANNED = "planned"  # on a day's plan, not closed yet
NEXT = "next"  # old flow only: kept for the next plan. Reads as the inbox
LEFTOVER = "leftover"  # old flow only: waited for keep/move/drop. Reads as the inbox
DONE = "done"
DROPPED = "dropped"
ITEM_STATES = (INBOX, LATER, PLANNED, NEXT, LEFTOVER, DONE, DROPPED)
BACKLOG = (INBOX, NEXT, LEFTOVER)  # what the Inbox list shows

# MIT outcomes (NULL while the day is open). "missed" only means the day closed without it; the UI
# never says so.
MIT_DONE = "done"
MIT_MISSED = "missed"

# The evening answer to "Did you do it?" (NULL: not asked, or skipped).
DID_IT = ("yes", "partly", "no")


class Base(DeclarativeBase):
    """Module-private base: keeps this module's metadata apart from the core's."""


class MorningSettings(SpaceScoped, Base):
    __tablename__ = "morning_settings"

    # One row per space: the key is the space itself (no index of its own needed).
    space_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Vilnius")
    wake_time: Mapped[str] = mapped_column(String(5), default="07:00")
    work_start: Mapped[str] = mapped_column(String(5), default="09:00")
    work_end: Mapped[str] = mapped_column(String(5), default="17:30")
    peak: Mapped[str] = mapped_column(String(8), default="morning")
    peak_start: Mapped[str] = mapped_column(String(5), default="09:00")
    peak_end: Mapped[str] = mapped_column(String(5), default="11:30")
    focus_hours: Mapped[float] = mapped_column(Float, default=4.0)
    buffer_min: Mapped[int] = mapped_column(Integer, default=10)
    # A new person gets no nudge until they set a time (the agent route answers nudges_off).
    nudge_morning: Mapped[str | None] = mapped_column(String(5), default=None)
    nudge_evening: Mapped[str | None] = mapped_column(String(5), default=None)
    tags: Mapped[str] = mapped_column(String(200), default="deep,admin,people")
    show_win: Mapped[bool] = mapped_column(Boolean, default=True)
    show_brain_dump: Mapped[bool] = mapped_column(Boolean, default=True)
    show_if_then: Mapped[bool] = mapped_column(Boolean, default=True)
    show_timebox: Mapped[bool] = mapped_column(Boolean, default=True)
    show_intention: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Day(SpaceScoped, Base):
    __tablename__ = "morning_day"
    __table_args__ = (
        PrimaryKeyConstraint("space_id", "date"),
        CheckConstraint("mode IN ('full','short')"),
        CheckConstraint("sleep_quality BETWEEN 1 AND 5"),
        CheckConstraint("energy BETWEEN 1 AND 5"),
        CheckConstraint("mood BETWEEN 1 AND 5"),
    )

    space_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(8), default="full")
    step: Mapped[str | None] = mapped_column(String(16), default=None)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    duration_s: Mapped[int | None] = mapped_column(Integer, default=None)
    evening_done_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    sleep_hours: Mapped[float | None] = mapped_column(Float, default=None)
    sleep_quality: Mapped[int | None] = mapped_column(SmallInteger, default=None)
    energy: Mapped[int | None] = mapped_column(SmallInteger, default=None)
    mood: Mapped[int | None] = mapped_column(SmallInteger, default=None)
    win_yesterday: Mapped[str | None] = mapped_column(String(MAX_SHORT_TEXT), default=None)
    if_then_when: Mapped[str | None] = mapped_column(String(MAX_SHORT_TEXT), default=None)
    if_then_obstacle: Mapped[str | None] = mapped_column(String(MAX_SHORT_TEXT), default=None)
    if_then_action: Mapped[str | None] = mapped_column(String(MAX_SHORT_TEXT), default=None)
    intention_prompt: Mapped[str | None] = mapped_column(String(16), default=None)
    intention_text: Mapped[str | None] = mapped_column(String(MAX_LONG_TEXT), default=None)
    good_thing: Mapped[str | None] = mapped_column(String(MAX_LONG_TEXT), default=None)
    lesson: Mapped[str | None] = mapped_column(String(MAX_LONG_TEXT), default=None)
    did_it: Mapped[str | None] = mapped_column(String(8), default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Item(SpaceScoped, Base):
    __tablename__ = "morning_item"
    __table_args__ = (
        CheckConstraint(
            "state IN ('inbox','later','planned','next','leftover','done','dropped')",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    tag: Mapped[str | None] = mapped_column(String(MAX_TAG), default=None)
    state: Mapped[str] = mapped_column(String(12), default=INBOX, index=True)
    source: Mapped[str] = mapped_column(String(8), default="quick")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Mit(SpaceScoped, Base):
    __tablename__ = "morning_mit"
    __table_args__ = (
        UniqueConstraint("date", "item_id"),  # an item belongs to one space, so this stays
        CheckConstraint("rank BETWEEN 1 AND 3"),
        CheckConstraint("outcome IS NULL OR outcome IN ('done','missed')"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("morning_item.id", ondelete="CASCADE"))
    rank: Mapped[int] = mapped_column(SmallInteger)
    estimate_min: Mapped[int | None] = mapped_column(Integer, default=None)
    timebox_start: Mapped[str | None] = mapped_column(String(5), default=None)
    outcome: Mapped[str | None] = mapped_column(String(8), default=None)
    actual_min: Mapped[int | None] = mapped_column(Integer, default=None)
    timer_started_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime)
