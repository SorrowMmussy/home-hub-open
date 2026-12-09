"""Request and response models."""

import datetime as dt
from datetime import datetime
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from homehub_morning.models import MAX_LONG_TEXT, MAX_SHORT_TEXT, MAX_TITLE


def _blank_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


HHMM = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE)]
ShortText = Annotated[
    Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_SHORT_TEXT)] | None,
    BeforeValidator(_blank_to_none),
]
LongText = Annotated[
    Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_LONG_TEXT)] | None,
    BeforeValidator(_blank_to_none),
]
DidIt = Literal["yes", "partly", "no"]
MAX_EXTRAS = 2


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------------------ settings


class SettingsPatch(Strict):
    """Omitted fields stay as they are. A nudge time of null switches that nudge off."""

    timezone: str | None = None
    nudge_morning: HHMM | None = None
    nudge_evening: HHMM | None = None

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("unknown time zone") from error
        return value

    @model_validator(mode="after")
    def _not_null(self) -> Self:
        if "timezone" in self.model_fields_set and self.timezone is None:
            raise ValueError("timezone cannot be null")
        return self


class SettingsOut(BaseModel):
    timezone: str
    nudge_morning: str | None
    nudge_evening: str | None


# ----------------------------------------------------------------------------------- plan


class Pick(Strict):
    """One thing for the day: an item from the backlog (``item_id``), or a new one (``title``).

    With both, the picked item is renamed to ``title``.
    """

    item_id: int | None = None
    title: Title | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.item_id is None and self.title is None:
            raise ValueError("give item_id or title")
        return self


class PlanIn(Strict):
    """The whole morning in one request: the one thing, up to two extras, an optional "when"."""

    highlight: Pick
    extras: Annotated[list[Pick], Field(max_length=MAX_EXTRAS)] = []
    when: ShortText = None


class EveningIn(Strict):
    """The optional evening: "Did you do it?" and one line about a win. Both may be left out."""

    did_it: DidIt | None = None
    win: LongText = None


class DayOut(BaseModel):
    date: dt.date
    committed_at: datetime | None
    evening_done_at: datetime | None
    when: str | None
    did_it: DidIt | None
    win: str | None


# --------------------------------------------------------------------------------- items

ItemState = Literal["inbox", "later", "planned", "done", "dropped"]


class ItemCreate(Strict):
    title: Title
    state: Literal["inbox", "later"] = "inbox"


class ItemPatch(Strict):
    title: Title | None = None
    state: Literal["inbox", "later", "dropped"] | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("nothing to change")
        for field in ("title", "state"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ItemOut(BaseModel):
    id: int
    title: str
    state: ItemState
    created_at: datetime


class SuggestionOut(BaseModel):
    """A one-tap pick for the morning: the last plan's unfinished things first, then the inbox.

    ``yesterday`` when that plan was the day before, ``earlier`` when it is older.
    """

    item_id: int
    title: str
    source: Literal["yesterday", "earlier", "inbox"]


# ---------------------------------------------------------------------------------- MITs


class MitCreate(Strict):
    """Put one more thing on the day: an existing item (``item_id``) or a new one (``title``)."""

    item_id: int | None = None
    title: Title | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.item_id is None) == (self.title is None):
            raise ValueError("give either item_id or title")
        return self


class MitPatch(Strict):
    done: bool


class MitOut(BaseModel):
    """One thing on a day's plan. Rank 1 is the one thing; 2 and 3 are the extras."""

    id: int
    item_id: int
    date: dt.date
    rank: int
    title: str
    done: bool
    done_at: datetime | None


# --------------------------------------------------------------------------------- today


class ShowedUp(BaseModel):
    """Days with a one thing picked: in the month of the date asked for, and ever. No streaks."""

    month: int
    total: int


class TodayOut(BaseModel):
    date: dt.date
    local_date: dt.date
    settings: SettingsOut
    day: DayOut | None
    mits: list[MitOut]
    max_mits: int
    suggestions: list[SuggestionOut]
    inbox: list[ItemOut]
    later: list[ItemOut]
    showed_up: ShowedUp


# ------------------------------------------------------------------------------- history


class HistoryDay(BaseModel):
    date: dt.date
    title: str
    done: bool
    did_it: DidIt | None
    extras_total: int
    extras_done: int
    win: str | None


class HistoryOut(BaseModel):
    date: dt.date
    showed_up: ShowedUp
    highlights_done: int
    days: list[HistoryDay]


# --------------------------------------------------------------------------------- agent


class AgentStatus(BaseModel):
    date: dt.date
    morning_done: bool
    evening_done: bool
    mits_total: int
    mits_done: int
    streak: int
    nudge_morning: str | None
    nudge_evening: str | None
    timezone: str


class AgentStatusOut(AgentStatus):
    """What the agent route answers: the status, and whose it is."""

    user: str
