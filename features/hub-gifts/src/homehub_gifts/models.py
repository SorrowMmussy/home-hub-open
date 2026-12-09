"""SQLAlchemy models. Every table uses the ``gifts_`` prefix, as the module convention requires.

- ``gifts_calendars``: one Advent plan a Hub user keeps for one person.
- ``gifts_doors``: one row per day: the gift, where to get it, when to buy it, how far it is.
- ``gifts_photos``: metadata of item photos; the WebP files live under ``GIFTS_DATA_DIR``.
- ``gifts_ideas``: the idea bank ("they mentioned ...") of one calendar.
- ``gifts_persons``: the people a giver buys a birthday gift for (gifts0004).
- ``gifts_person_years``: one row per person per birthday year: the gift and whether it is bought.
- ``gifts_settings``: one row per giver: the birthday windows, the groups shown on Home and the
  time zone "today" is worked out in. Not every giver has a row; a missing one means the defaults.

Everything here is private to the owner. Nobody else ever sees a calendar or a person.

``owner_user_id`` points at ``core_users.id``. The foreign key lives in the migration only: the
core's tables are in another metadata, so the ORM column is a plain indexed integer.
"""

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

MAX_TITLE = 120
MAX_NAME = 80
MAX_NOTES = 4000
MAX_SHORT_TEXT = 300
MAX_URL = 500
# The largest integer a database column holds (SQLite and Postgres BIGINT): ids past it are
# simply not there, never an overflow error.
MAX_ID = 2**63 - 1

# A gift moves along this line, left to right.
GIFT_STATUSES = ("idea", "to_buy", "ordered", "arrived", "wrapped", "given")
# Statuses that mean the money is spent.
BOUGHT_STATUSES = ("ordered", "arrived", "wrapped", "given")
# Where it is bought. It decides the default buy-by date: see ``rules.LEAD_DAYS``.
SOURCES = ("shop", "online")
STATUSES = ("active", "archived")
# Whose birthday it is: the three groups of the Birthdays list.
GROUPS = ("family", "friends", "other")
DEFAULT_ZONE = "Europe/Vilnius"
# How far ahead a birthday shows on Home: 30 days, and about half a year for a starred person.
DEFAULT_WINDOW_DAYS = 30
DEFAULT_STAR_WINDOW_DAYS = 180


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    """Module-private base: keeps this module's metadata apart from the core's."""


class Calendar(Base):
    __tablename__ = "gifts_calendars"
    __table_args__ = (
        CheckConstraint("days BETWEEN 1 AND 31"),
        CheckConstraint(_in("status", STATUSES)),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, index=True)
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    # The person the gifts are for.
    recipient_name: Mapped[str] = mapped_column(String(MAX_NAME), default="")
    year: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer, default=24)
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Vilnius")
    budget_cents: Mapped[int | None] = mapped_column(Integer, default=None)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    status: Mapped[str] = mapped_column(String(8), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class Door(Base):
    __tablename__ = "gifts_doors"
    __table_args__ = (
        UniqueConstraint("calendar_id", "day"),
        CheckConstraint("day BETWEEN 1 AND 31"),
        CheckConstraint(_in("status", GIFT_STATUSES)),
        CheckConstraint(f"source IS NULL OR {_in('source', SOURCES)}"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    calendar_id: Mapped[int] = mapped_column(
        ForeignKey("gifts_calendars.id", ondelete="CASCADE"), index=True
    )
    day: Mapped[int] = mapped_column(Integer)

    gift_name: Mapped[str | None] = mapped_column(String(MAX_TITLE), default=None)
    # How to give it, where to hide it. The first line shows on the Today card.
    notes: Mapped[str | None] = mapped_column(Text, default=None)
    shop: Mapped[str | None] = mapped_column(String(MAX_NAME), default=None)
    link_url: Mapped[str | None] = mapped_column(String(MAX_URL), default=None)
    price_cents: Mapped[int | None] = mapped_column(Integer, default=None)
    # None = work it out: an item with a link is an online order, anything else a shop.
    source: Mapped[str | None] = mapped_column(String(8), default=None)
    # None = the default: the day minus the lead time of its source.
    buy_by: Mapped[date | None] = mapped_column(Date, default=None)
    status: Mapped[str] = mapped_column(String(8), default="idea")
    photo_id: Mapped[int | None] = mapped_column(
        ForeignKey("gifts_photos.id", ondelete="SET NULL"), default=None
    )
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Photo(Base):
    __tablename__ = "gifts_photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, index=True)
    calendar_id: Mapped[int] = mapped_column(
        ForeignKey("gifts_calendars.id", ondelete="CASCADE"), index=True
    )
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(32))
    bytes: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class Idea(Base):
    __tablename__ = "gifts_ideas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, index=True)
    calendar_id: Mapped[int] = mapped_column(
        ForeignKey("gifts_calendars.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(String(MAX_SHORT_TEXT))
    price_cents: Mapped[int | None] = mapped_column(Integer, default=None)
    link_url: Mapped[str | None] = mapped_column(String(MAX_URL), default=None)
    # The day this idea was used for (it stays in the bank, marked).
    used_day: Mapped[int | None] = mapped_column(Integer, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class Person(Base):
    """Someone the giver buys a birthday gift for. Private to the giver: nobody else sees the
    row, the person it is about least of all."""

    __tablename__ = "gifts_persons"
    __table_args__ = (
        CheckConstraint(_in("person_group", GROUPS)),
        CheckConstraint("birth_month BETWEEN 1 AND 12"),
        CheckConstraint("birth_day BETWEEN 1 AND 31"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    # ``group`` is a reserved word in SQL, so the column has a longer name.
    group: Mapped[str] = mapped_column("person_group", String(8))
    birth_month: Mapped[int] = mapped_column(Integer)
    birth_day: Mapped[int] = mapped_column(Integer)
    # None = the year is not known: the list then leaves "turns 30" out.
    birth_year: Mapped[int | None] = mapped_column(Integer, default=None)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    # The "Gift?" switch. Off: the birthday still shows, with no tick and nothing to buy.
    gift_on: Mapped[bool] = mapped_column(Boolean, default=True)
    # Ideas jotted down at any time of the year.
    ideas: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class PersonYear(Base):
    """One birthday of one person: what the gift is and whether it is bought. ``year`` is the year
    of that birthday, so a new year starts empty by itself and the old rows are the history."""

    __tablename__ = "gifts_person_years"

    person_id: Mapped[int] = mapped_column(
        ForeignKey("gifts_persons.id", ondelete="CASCADE"), primary_key=True
    )
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    gift: Mapped[str | None] = mapped_column(String(MAX_SHORT_TEXT), default=None)
    bought: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class GiverSettings(Base):
    """What one giver chose for their birthdays (gifts0003 made the table, gifts0004 these
    columns). A giver without a row gets the defaults; the row is written on the first change."""

    __tablename__ = "gifts_settings"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The old reminders switch. Nothing reads it.
    nudges_on: Mapped[bool] = mapped_column(Boolean, default=False)
    # How many days ahead a birthday shows on Home; a starred person has a longer window.
    window_days: Mapped[int] = mapped_column(Integer, default=DEFAULT_WINDOW_DAYS)
    star_window_days: Mapped[int] = mapped_column(Integer, default=DEFAULT_STAR_WINDOW_DAYS)
    # The groups shown on Home, as "family,friends,other".
    home_groups: Mapped[str] = mapped_column(String(32), default=",".join(GROUPS))
    # "Today" for birthdays is this zone's date.
    timezone: Mapped[str] = mapped_column(String(64), default=DEFAULT_ZONE)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
