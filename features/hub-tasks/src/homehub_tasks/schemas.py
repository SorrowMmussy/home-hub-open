"""Request and response models."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from homehub_tasks.models import MAX_DETAIL, MAX_SOURCE, MAX_TITLE

Status = Literal["queued", "doing", "done", "failed"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE)]
Source = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=MAX_SOURCE,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
    ),
]
Detail = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_DETAIL)]


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    status: Status = "doing"
    source: Source = "agent"
    detail: Detail | None = None


class TaskUpdate(BaseModel):
    """Progress report. Omitted fields stay as they are; ``detail: null`` clears the detail."""

    model_config = ConfigDict(extra="forbid")

    status: Status | None = None
    detail: Detail | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("status or detail is required")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be null")
        return self


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    status: Status
    source: str
    detail: str | None
    created_at: datetime
    updated_at: datetime
