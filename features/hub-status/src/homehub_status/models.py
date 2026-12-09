"""The ingest contract (``POST /api/status/report``) and the read model (``GET /api/status``)."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

ReportedState = Literal["operational", "degraded", "outage"]
State = Literal["operational", "degraded", "outage", "unknown"]

MAX_COMPONENTS = 30
MAX_METRICS = 8


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_utc)]


def _strip(lo: int, hi: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=lo, max_length=hi)


ComponentId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,31}$")]
Label = Annotated[str, _strip(1, 24)]
Value = Annotated[str, _strip(0, 60)]
Short = Annotated[str, _strip(1, 40)]
Summary = Annotated[str, _strip(0, 200)]


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Label
    value: Value


class ReportedComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: ComponentId
    group: Short
    name: Short
    state: ReportedState
    summary: Summary = ""
    metrics: list[Metric] = Field(default_factory=list, max_length=MAX_METRICS)
    checked_at: UtcDatetime


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Short
    generated_at: UtcDatetime
    components: list[ReportedComponent] = Field(min_length=1, max_length=MAX_COMPONENTS)

    @model_validator(mode="after")
    def _unique_ids(self) -> "Report":
        ids = [c.id for c in self.components]
        if len(ids) != len(set(ids)):
            raise ValueError("component ids must be unique within a report")
        return self


class Component(BaseModel):
    id: str
    group: str
    name: str
    state: State
    summary: str
    metrics: list[Metric]
    checked_at: datetime


class StatusResponse(BaseModel):
    overall: State
    message: str | None
    reported_at: datetime | None
    source: str | None
    components: list[Component]
