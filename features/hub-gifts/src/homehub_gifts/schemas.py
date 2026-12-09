"""Request and response shapes. Everything is for the signed-in owner."""

import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from homehub_gifts import rules
from homehub_gifts.models import (
    MAX_ID,
    MAX_NAME,
    MAX_NOTES,
    MAX_SHORT_TEXT,
    MAX_TITLE,
    MAX_URL,
)

GiftStatus = Literal["idea", "to_buy", "ordered", "arrived", "wrapped", "given"]
Source = Literal["shop", "online"]
Status = Literal["active", "archived"]
# What tomorrow's gift still needs: see ``rules.prep_action``.
PrepAction = Literal["plan", "buy", "wait", "wrap", "ready"]
Phase = Literal["before", "running", "after"]
# Whose birthday it is.
Group = Literal["family", "friends", "other"]

# A field called ``date`` hides the type inside its class; later fields use this name.
DateOnly = date

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_line(value: str | None) -> str | None:
    """One line of text: no control characters or line breaks; empty becomes ``None``."""
    if value is None:
        return None
    text = " ".join(_CONTROL.sub("", value).split())
    return text or None


def _clean_text(value: str | None) -> str | None:
    """Multi-line text: line breaks kept, control characters dropped; empty becomes ``None``."""
    if value is None:
        return None
    text = _CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n")).strip()
    return text or None


def _as_utc(value: datetime | None) -> datetime | None:
    """Stored timestamps are naive UTC; say so on the way out ("...Z"), so no client guesses."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _check_zone(value: str) -> str:
    rules.zone(value)
    return value


def _check_url(value: str | None) -> str | None:
    value = _clean_line(value)
    if value is None:
        return None
    if not re.match(r"^https?://[^\s]+$", value, re.IGNORECASE):
        raise ValueError("link must start with http:// or https://")
    return value


Title = Annotated[str | None, Field(max_length=MAX_TITLE), AfterValidator(_clean_line)]
Name = Annotated[str | None, Field(max_length=MAX_NAME), AfterValidator(_clean_line)]
Notes = Annotated[str | None, Field(max_length=MAX_NOTES), AfterValidator(_clean_text)]
Stamp = Annotated[datetime, AfterValidator(_as_utc)]
Zone = Annotated[str, Field(max_length=64), AfterValidator(_check_zone)]
Url = Annotated[str | None, Field(max_length=MAX_URL), AfterValidator(_check_url)]
Cents = Annotated[int | None, Field(ge=0, le=100_000_000)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Day = Annotated[int, Field(ge=1, le=31)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------------------ calendars


class CalendarCreate(_Strict):
    title: Annotated[str, Field(min_length=1, max_length=MAX_TITLE)]
    recipient_name: Name = None
    start_date: date | None = None  # default: December 1 of this year
    days: Annotated[int, Field(ge=1, le=31)] = 24
    timezone: Zone = "Europe/Vilnius"
    budget_cents: Cents = None
    currency: Currency = "EUR"

    @model_validator(mode="after")
    def _title_not_blank(self) -> "CalendarCreate":
        cleaned = _clean_line(self.title)
        if not cleaned:
            raise ValueError("title must not be blank")
        self.title = cleaned
        return self


class CalendarPatch(_Strict):
    title: Annotated[str | None, Field(min_length=1, max_length=MAX_TITLE)] = None
    recipient_name: Name = None
    start_date: date | None = None
    days: Annotated[int | None, Field(ge=1, le=31)] = None
    timezone: Annotated[str | None, Field(max_length=64)] = None
    budget_cents: Cents = None
    currency: Annotated[str | None, Field(pattern=r"^[A-Z]{3}$")] = None
    status: Status | None = None

    @model_validator(mode="after")
    def _checks(self) -> "CalendarPatch":
        if "title" in self.model_fields_set:
            self.title = _clean_line(self.title)
            if not self.title:
                raise ValueError("title must not be blank")
        for field in ("start_date", "days", "timezone", "currency", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} must not be null")
        if self.timezone is not None:
            rules.zone(self.timezone)
        return self


class GiftLine(BaseModel):
    """One gift, as short as the Today card and the Home widget need it."""

    day: int
    date: date
    gift_name: str | None
    # First line of the notes: how to give it, where to hide it.
    note: str | None
    status: GiftStatus
    shop: str | None
    link_url: str | None
    price_cents: int | None
    buy_by: DateOnly
    # Days past the buy-by date (0 = buy it today). Only meaningful while it is not bought.
    days_late: int


class PrepLine(GiftLine):
    action: PrepAction


class TodayOut(BaseModel):
    """What the day asks for. The same block feeds the Today card and the Home widget."""

    local_date: date
    phase: Phase
    # Days until day 1 (0 once it runs).
    starts_in_days: int
    # Today's gift; ``gift_name`` is None when the day has no plan.
    give: GiftLine | None
    # Not bought yet and the buy-by date is today or past. Oldest first.
    buy_now: list[GiftLine]
    # Tomorrow's gift and what it still needs.
    prep: PrepLine | None
    # Days from today to three days ahead that have no gift yet.
    unplanned: list[int]


class CalendarSummary(BaseModel):
    """Numbers for the calendar card and the Budget tab."""

    planned_count: int
    given_count: int
    # Named gifts that are not bought yet.
    to_buy_count: int
    planned_cents: int
    spent_cents: int
    ends_on: date


class CalendarOut(BaseModel):
    id: int
    title: str
    recipient_name: str
    year: int
    start_date: date
    days: int
    timezone: str
    budget_cents: int | None
    currency: str
    status: Status
    created_at: Stamp
    updated_at: Stamp
    summary: CalendarSummary
    today: TodayOut


# ---------------------------------------------------------------------------------- doors


class DoorOut(BaseModel):
    day: int
    date: date
    gift_name: str | None
    notes: str | None
    shop: str | None
    link_url: str | None
    price_cents: int | None
    # Shop or online: the owner's choice, else worked out from the link.
    source: Source
    source_auto: bool
    # The date to buy it by: the owner's, else the day minus the lead time.
    buy_by: DateOnly
    buy_by_auto: bool
    status: GiftStatus
    photo_id: int | None


class DoorPatch(_Strict):
    gift_name: Title = None
    notes: Notes = None
    shop: Name = None
    link_url: Url = None
    price_cents: Cents = None
    source: Source | None = None  # null: work it out again
    buy_by: date | None = None  # null: back to the default
    status: GiftStatus | None = None
    photo_id: Annotated[int | None, Field(ge=1, le=MAX_ID)] = None

    @model_validator(mode="after")
    def _not_null(self) -> "DoorPatch":
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status must not be null")
        return self


class DaySwap(_Strict):
    """Drag and drop: two days trade everything but their number and date."""

    a: Day
    b: Day

    @model_validator(mode="after")
    def _two_days(self) -> "DaySwap":
        if self.a == self.b:
            raise ValueError("pick two different days")
        return self


class CalendarDetail(CalendarOut):
    doors: list[DoorOut]


class PhotoOut(BaseModel):
    id: int
    width: int
    height: int
    bytes: int
    mime: str


# ---------------------------------------------------------------------------------- ideas


class IdeaIn(_Strict):
    text: Annotated[str, Field(min_length=1, max_length=MAX_SHORT_TEXT)]
    price_cents: Cents = None
    link_url: Url = None

    @model_validator(mode="after")
    def _text_not_blank(self) -> "IdeaIn":
        cleaned = _clean_line(self.text)
        if not cleaned:
            raise ValueError("text must not be blank")
        self.text = cleaned
        return self


class IdeaOut(BaseModel):
    id: int
    text: str
    price_cents: int | None
    link_url: str | None
    used_day: int | None
    created_at: Stamp


class IdeaUse(_Strict):
    day: Day


class IdeaSeed(BaseModel):
    """A built-in suggestion (package data, the same for everyone)."""

    text: str
    group: str


# ------------------------------------------------------------------------------ birthdays

BirthDay = Annotated[int, Field(ge=1, le=31)]
BirthMonth = Annotated[int, Field(ge=1, le=12)]
BirthYear = Annotated[int | None, Field(ge=1900, le=2100)]
WindowDays = Annotated[int, Field(ge=1, le=366)]
ShortText = Annotated[str | None, Field(max_length=MAX_SHORT_TEXT), AfterValidator(_clean_line)]


class PersonCreate(_Strict):
    name: Annotated[str, Field(min_length=1, max_length=MAX_NAME)]
    group: Group
    birth_day: BirthDay
    birth_month: BirthMonth
    birth_year: BirthYear = None  # not known: the list leaves "turns 30" out
    starred: bool = False
    gift_on: bool = True
    ideas: Notes = None

    @model_validator(mode="after")
    def _checks(self) -> "PersonCreate":
        cleaned = _clean_line(self.name)
        if not cleaned:
            raise ValueError("name must not be blank")
        self.name = cleaned
        if not rules.valid_birthday(self.birth_month, self.birth_day, self.birth_year):
            raise ValueError("that day is not in that month")
        return self


class PersonPatch(_Strict):
    """Only the fields that changed. The birthday is checked as a whole once they are applied."""

    name: Annotated[str | None, Field(min_length=1, max_length=MAX_NAME)] = None
    group: Group | None = None
    birth_day: BirthDay | None = None
    birth_month: BirthMonth | None = None
    birth_year: BirthYear = None  # null: the year is not known
    starred: bool | None = None
    gift_on: bool | None = None
    ideas: Notes = None

    @model_validator(mode="after")
    def _checks(self) -> "PersonPatch":
        if "name" in self.model_fields_set:
            self.name = _clean_line(self.name)
            if not self.name:
                raise ValueError("name must not be blank")
        for field in ("group", "birth_day", "birth_month", "starred", "gift_on"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} must not be null")
        return self


class PersonYearPatch(_Strict):
    """One birthday of one person: the gift and the tick. Only what was sent changes."""

    gift: ShortText = None
    bought: bool | None = None

    @model_validator(mode="after")
    def _not_null(self) -> "PersonYearPatch":
        if "bought" in self.model_fields_set and self.bought is None:
            raise ValueError("bought must not be null")
        return self


class BirthdayOut(BaseModel):
    """The birthday a row is about: the next one, or one that just passed with its gift still to
    buy. Worked out by the server in the giver's time zone."""

    date: date
    # The key of the gift row: the year of this birthday.
    year: int
    # Days until it. 0 is today; negative means it passed that many days ago.
    days: int
    # Only when the birth year is known.
    turns: int | None
    # A 29 February birthday shown on 28 February.
    moved: bool
    gift: str | None
    bought: bool
    # Amber: a gift is wanted, not bought, and the day is within two weeks or has passed.
    due: bool


class LastGift(BaseModel):
    """ "Last time: a scarf (2025)": the latest earlier year with a gift written down."""

    year: int
    gift: str


class PersonOut(BaseModel):
    id: int
    name: str
    group: Group
    birth_day: int
    birth_month: int
    birth_year: int | None
    starred: bool
    gift_on: bool
    ideas: str | None
    birthday: BirthdayOut
    last: LastGift | None
    # Inside the giver's Home window (longer for a starred person) and in a group shown on Home.
    on_home: bool


class BirthdaySettings(BaseModel):
    window_days: int
    star_window_days: int
    home_groups: list[Group]
    timezone: str


class BirthdaySettingsPatch(_Strict):
    window_days: WindowDays | None = None
    star_window_days: WindowDays | None = None
    home_groups: Annotated[list[Group] | None, Field(min_length=1, max_length=3)] = None
    timezone: Annotated[str | None, Field(max_length=64)] = None

    @model_validator(mode="after")
    def _checks(self) -> "BirthdaySettingsPatch":
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} must not be null")
        if self.timezone is not None:
            rules.zone(self.timezone)
        return self


class BirthdaysOut(BaseModel):
    """Everyone, nearest birthday first. The Birthdays tab and the Home widget read this one
    answer, so they always agree."""

    today: date
    settings: BirthdaySettings
    people: list[PersonOut]
