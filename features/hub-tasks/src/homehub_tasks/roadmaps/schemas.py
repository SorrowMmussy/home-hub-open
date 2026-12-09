"""Request and response models for the roadmap API."""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from homehub_tasks import asks
from homehub_tasks.chats import CHAT_URL_PATTERN
from homehub_tasks.media import MediaOut
from homehub_tasks.roadmaps.deps import check_needs
from homehub_tasks.roadmaps.models import (
    MAX_CODE,
    MAX_KEY,
    MAX_LINE,
    MAX_LINK,
    MAX_NAME,
    MAX_SLUG,
    MAX_TEXT,
    MAX_WHO,
)

SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]*$"
KEY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
# Path segments under /roadmaps that are routes, so they cannot be project slugs.
RESERVED_SLUGS = frozenset({"decisions", "proof-images"})


def _text(max_length: int, pattern: str | None = None) -> StringConstraints:
    return StringConstraints(
        strip_whitespace=True, min_length=1, max_length=max_length, pattern=pattern
    )


Slug = Annotated[str, _text(MAX_SLUG, SLUG_PATTERN)]
Key = Annotated[str, _text(MAX_KEY, KEY_PATTERN)]
Code = Annotated[str, _text(MAX_CODE, KEY_PATTERN)]
Name = Annotated[str, _text(MAX_NAME)]
Line = Annotated[str, _text(MAX_LINE)]
Text = Annotated[str, _text(MAX_TEXT)]
Link = Annotated[str, _text(MAX_LINK)]
Who = Annotated[str, _text(MAX_WHO)]

ItemStatus = Literal["open", "done", "dropped"]
PartStatus = Literal["idle", "in_progress", "stuck", "done"]
MilestoneOverride = Literal["not_started", "in_progress", "done"]
MilestoneStatus = Literal["not_started", "in_progress", "exit_met", "done"]
LaneState = Literal["checked", "running", "queued"]
Unit = Literal["items", "parts"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- sync (PUT /{slug})


class SyncItem(_In):
    key: Key
    title: Line
    link: Link | None = None
    # true / a date = done (the date is kept for history), false = open. Left out = untouched.
    done: bool | date | datetime | None = None
    by: Who | None = None


class PartState(_In):
    """Live state of a part. Every field is optional: a field that is left out is not touched."""

    status: PartStatus | None = None  # null = automatic
    waiting_on: Line | None = None
    note: Line | None = None
    lane: Who | None = None
    lane_state: LaneState | None = None
    proof: Line | None = None


class SyncPart(PartState):
    key: Key | None = None  # default: the name in kebab-case
    name: Name
    # Keys of other parts of this roadmap that must be done first.
    needs: list[Key] = Field(default_factory=list, max_length=50)
    items: list[SyncItem] = Field(default_factory=list, max_length=1000)


class MilestoneState(_In):
    # true / a date = exit met, false or null = not met. Needs proof.
    exit_met: bool | date | datetime | None = None
    status: MilestoneOverride | None = None  # manual chip; null = automatic
    proof: Line | None = None


class SyncMilestone(MilestoneState):
    code: Code
    name: Name
    exit: Line | None = None
    # Codes of milestones that must be done first: every part of this one waits for them.
    needs: list[Code] = Field(default_factory=list, max_length=50)
    parts: list[SyncPart] = Field(default_factory=list, max_length=100)


class SyncBody(_In):
    name: Name
    description: Text | None = None
    repo: Link | None = None
    next: Line | None = None
    by: Who | None = None
    milestones: list[SyncMilestone] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _needs(self) -> Self:
        check_needs(self)  # unknown keys and circles are refused
        return self


class Counts(BaseModel):
    added: int = 0
    updated: int = 0
    removed: int = 0
    restored: int = 0


class SyncResult(BaseModel):
    slug: str
    created: bool
    changed: bool
    milestones: Counts
    parts: Counts
    items: Counts
    ticked: int = 0


# --------------------------------------------------------------------------- small writes


class ProjectUpdate(_In):
    name: Name | None = None
    description: Text | None = None
    repo: Link | None = None
    next: Line | None = None
    archived: bool | None = None
    by: Who | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.model_fields_set - {"by"}:
            raise ValueError("nothing to change")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        if "archived" in self.model_fields_set and self.archived is None:
            raise ValueError("archived cannot be null")
        return self


class ItemsTick(_In):
    keys: list[Key] = Field(min_length=1, max_length=500)
    by: Who | None = None
    link: Link | None = None


class ItemsResult(BaseModel):
    changed: list[str]
    unchanged: list[str]


class PartUpdate(PartState):
    by: Who | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.model_fields_set - {"by"}:
            raise ValueError("nothing to change")
        return self


class MilestoneUpdate(MilestoneState):
    by: Who | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.model_fields_set - {"by"}:
            raise ValueError("nothing to change")
        return self


class DecisionUpsert(_In):
    question: Text
    context: Text | None = None
    # Plain labels, or structured options (label, one-line trade-off, price, recommended).
    options: list[Line | asks.Option] = Field(default_factory=list, max_length=asks.MAX_OPTIONS)
    default: int = Field(default=0, ge=0)
    kind: asks.Kind | None = None  # default: "choice"
    steps: list[asks.Step] = Field(default_factory=list, max_length=asks.MAX_STEPS)
    price: asks.Price | None = None
    meanwhile: Text | None = None
    chat_url: Annotated[str, StringConstraints(max_length=500, pattern=CHAT_URL_PATTERN)] | None = (
        None
    )
    # The part that cannot go on until this is answered (shown as blocked).
    part: Key | None = None
    by: Who | None = None

    @model_validator(mode="after")
    def _default_in_range(self) -> Self:
        if self.kind in (None, "choice") and len(self.options) < 2:
            raise ValueError("a choice needs at least 2 options")
        labels = self.labels()
        if self.options and self.default >= len(labels):
            raise ValueError("default must be the index of one of the options")
        if len({o.casefold() for o in labels}) != len(labels):
            raise ValueError("options must differ")
        rich = [o for o in self.options if isinstance(o, asks.Option)]
        asks.check_options(rich)
        recommended = [
            i for i, o in enumerate(self.options) if isinstance(o, asks.Option) and o.recommended
        ]
        if recommended:
            self.default = recommended[0]
        return self

    def labels(self) -> list[str]:
        return [o.label if isinstance(o, asks.Option) else o for o in self.options]

    def details(self) -> list[dict[str, str | None]]:
        return [
            {"detail": o.detail, "price": o.price}
            if isinstance(o, asks.Option)
            else {"detail": None, "price": None}
            for o in self.options
        ]


DecisionAction = Literal["answer", "not_needed", "done"]


class DecisionAnswer(_In):
    """An option (index) or the owner's own text; or, with ``action``, "Not needed" / "Done".

    Old clients send ``{"text": "Not needed"}``; that still works (``action`` defaults to answer).
    """

    action: DecisionAction = "answer"
    option: int | None = Field(default=None, ge=0)
    text: Text | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if self.action != "answer":
            if self.option is not None or self.text is not None:
                raise ValueError("not_needed and done take no option or text")
            return self
        if (self.option is None) == (self.text is None):
            raise ValueError("give either option (an index) or text")
        return self


class SeenBody(_In):
    ids: list[int] = Field(min_length=1, max_length=500)


class SeenResult(BaseModel):
    seen: int


# --------------------------------------------------------------------------- responses


class Progress(BaseModel):
    done: int
    total: int
    unit: Unit
    percent: int


class ProofImageOut(BaseModel):
    id: int
    label: str | None
    url: str | None  # null once expired
    created_at: datetime
    expires_at: datetime
    expired: bool


class ProofOut(BaseModel):
    text: str | None
    images: list[ProofImageOut]


class ItemOut(BaseModel):
    key: str
    title: str
    status: ItemStatus
    link: str | None
    done_at: datetime | None
    done_by: str | None


class PartOut(BaseModel):
    key: str
    name: str
    milestone: str
    status: PartStatus
    needs_proof: bool
    waiting_on: str | None
    note: str | None
    lane: str | None
    lane_state: LaneState | None
    done_at: datetime | None
    proof: ProofOut
    progress: Progress
    items: list[ItemOut]
    needs: list[str] = Field(default_factory=list)
    blocked: bool = False  # stuck or waiting on an open decision
    held_back_by: list[str] = Field(default_factory=list)  # keys of the blocked parts


class MilestoneOut(BaseModel):
    code: str
    name: str
    exit: str | None
    status: MilestoneStatus
    exit_met_at: datetime | None
    proof: ProofOut
    progress: Progress
    parts: list[PartOut]
    needs: list[str] = Field(default_factory=list)
    breakdown: "Breakdown | None" = None


class OptionDetail(BaseModel):
    detail: str | None = None
    price: str | None = None


class DecisionOut(BaseModel):
    id: int
    project: str
    key: str
    question: str
    context: str | None
    options: list[str]
    default: int
    meanwhile: str | None
    asked_by: str
    created_at: datetime
    answered_at: datetime | None
    answer: str | None
    answer_option: int | None
    answered_by: str | None
    seen_at: datetime | None
    chat_url: str | None = None
    part: str | None = None
    media: MediaOut | None = None
    kind: str = "choice"
    option_details: list[OptionDetail] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    price: str | None = None
    snoozed_until: datetime | None = None
    # How much of the roadmap waits for this answer (the blocker of its part), when it is open.
    held_percent: int | None = None


class DecisionsOut(BaseModel):
    open: list[DecisionOut]
    answered: list[DecisionOut]


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    by: str
    kind: str
    ref_kind: str
    ref: str
    detail: str | None


class ProjectSummary(BaseModel):
    slug: str
    name: str
    description: str | None
    repo: str | None
    next: str | None
    archived: bool
    updated_at: datetime
    progress: Progress
    needs_you: int
    blocked: int = 0  # parts that are stuck or wait for an open question


class MilestoneBrief(BaseModel):
    """A milestone without its items: what a list row or a Home widget needs."""

    code: str
    name: str
    status: MilestoneStatus
    exit_met_at: datetime | None
    progress: Progress


class Breakdown(BaseModel):
    """Items by state; the four parts add up to ``total`` and the percents to 100."""

    total: int
    done: int
    blocked: int
    held_back: int
    free: int
    done_percent: int
    blocked_percent: int
    held_back_percent: int
    free_percent: int


class BlockerOut(BaseModel):
    part: str
    name: str
    milestone: str
    reason: str  # what it waits on, or the open question
    decision: str | None  # key of the open decision, when that is the reason
    decision_id: int | None
    held_parts: list[str]
    held_milestones: list[str]
    held_items: int
    held_percent: int  # of all the roadmap's items


class ProjectDetail(ProjectSummary):
    milestones: list[MilestoneOut]
    breakdown: Breakdown
    blockers: list[BlockerOut]
    decisions: DecisionsOut
    events: list[EventOut]


MilestoneOut.model_rebuild()
