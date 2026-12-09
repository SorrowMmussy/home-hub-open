"""The structured ask shared by chats and roadmap decisions: options, kind and steps.

All of it is optional: an ask without options is answered in free text.
"""

from collections.abc import Sequence
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_LABEL = 160
MAX_DETAIL = 300
MAX_PRICE = 40
MAX_OPTIONS = 9  # keys 1-9 pick one
MAX_STEPS = 12

Kind = Literal["choice", "do_it", "free"]
OptionKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LABEL)]
Detail = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_DETAIL)]
Price = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_PRICE)]
Step = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_DETAIL)]


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: OptionKey
    label: Label
    detail: Detail | None = None  # one-line trade-off
    price: Price | None = None
    recommended: bool = False


def check_options(options: list[Option]) -> list[Option]:
    if len({o.key for o in options}) != len(options):
        raise ValueError("option keys must differ")
    if sum(o.recommended for o in options) > 1:
        raise ValueError("at most one option is recommended")
    return options


class AskFields(BaseModel):
    """Mixed into the chat upsert body."""

    question: Detail | None = None
    context: Detail | None = None
    kind: Kind | None = None
    options: list[Option] = Field(default_factory=list, max_length=MAX_OPTIONS)
    steps: list[Step] = Field(default_factory=list, max_length=MAX_STEPS)
    price: Price | None = None

    @model_validator(mode="after")
    def _options(self) -> Self:
        check_options(self.options)
        return self


def effective_kind(kind: str | None, options: Sequence[object], steps: Sequence[object]) -> Kind:
    if kind in ("choice", "do_it", "free"):
        return kind  # type: ignore[return-value]
    if options:
        return "choice"
    return "do_it" if steps else "free"
