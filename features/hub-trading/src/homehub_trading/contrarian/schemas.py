"""Request bodies of sleeve D's API. A body that does not fit answers 422.

Responses are built in :mod:`.views`: money as numbers with a currency next to them (``*_eur``
is EUR), quantities as decimal strings, dates ``YYYY-MM-DD``, times UTC.
"""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Size = Literal["full", "half"]
Answer = Literal["yes", "no", "not_sure"]
Kind = Literal["buy", "add", "trim", "sell", "dividend", "cash_in", "cash_out"]
TEXT_MAX = 10_000


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TrackIn(Body):
    """Track a company: one from the registry by ``symbol`` or ``cik``, or (with ``exchange``)
    a company the SEC's list does not know, valued with fair values typed by hand."""

    symbol: str | None = Field(default=None, min_length=1, max_length=20)
    cik: int | None = Field(default=None, gt=0)
    exchange: str | None = Field(default=None, min_length=1, max_length=20)
    name: str | None = Field(default=None, max_length=200)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class CompanyPatch(Body):
    watch: bool | None = None
    aliases: list[str] | None = Field(default=None, max_length=30)
    negative_keywords: list[str] | None = Field(default=None, max_length=30)


class ThesisIn(Body):
    thesis: str = Field(min_length=1, max_length=TEXT_MAX)
    fear_narrative: str = Field(default="", max_length=TEXT_MAX)
    management_note: str = Field(default="", max_length=TEXT_MAX)
    version_no: int | None = Field(default=None, ge=0)  # the version the owner was shown


class OverrideIn(Body):
    field: str = Field(min_length=1, max_length=24)
    value: Any
    reason: str = Field(min_length=1, max_length=TEXT_MAX)
    source_url: str = Field(default="", max_length=1000)
    applies_until: Literal["cleared", "next_annual"] = "cleared"
    version_no: int | None = Field(default=None, ge=0)  # the valuation version he was shown


class PriceIn(Body):
    price: float = Field(gt=0)
    day: date
    reason: str = Field(default="", max_length=TEXT_MAX)


class SplitIn(Body):
    ex_date: date
    ratio: float = Field(gt=0)
    reason: str = Field(min_length=1, max_length=TEXT_MAX)


class ResolveIn(Body):
    outcome: Literal["intact", "changed", "broken"]
    note: str = Field(min_length=1, max_length=TEXT_MAX)


class DecideIn(Body):
    value: float | None = Field(default=None, gt=0)
    note: str = Field(default="", max_length=TEXT_MAX)
    version_no: int | None = Field(default=None, ge=0)


class PlanIn(Body):
    company_id: int
    price: float = Field(gt=0)
    size: Size = "full"


class ChecklistAnswer(Body):
    item: int = Field(ge=1, le=7)
    answer: Answer
    evidence: str = Field(default="", max_length=500)


class ThesisText(Body):
    thesis: str = Field(min_length=1, max_length=TEXT_MAX)
    fear_narrative: str = Field(default="", max_length=TEXT_MAX)
    management_note: str = Field(default="", max_length=TEXT_MAX)


class TransactionIn(Body):
    """A record of the owner. Trades need ``company_id``, ``quantity``, ``price``
    and ``reasoning``; cash rows and dividends need ``amount_eur``."""

    kind: Kind
    trade_date: date
    company_id: int | None = None
    quantity: str | None = Field(default=None, max_length=40)
    price: float | None = Field(default=None, gt=0)
    fx: float | None = Field(default=None, gt=0)
    fees_eur: float = Field(default=0.0, ge=0)
    amount_eur: float | None = Field(default=None, gt=0)
    reasoning: str = Field(default="", max_length=TEXT_MAX)
    checklist: list[ChecklistAnswer] | None = Field(default=None, max_length=7)
    sale_reason: Literal["sell_point", "thesis_break", "stop", "take_profit", "other"] | None = None
    lesson: str | None = Field(default=None, max_length=TEXT_MAX)
    size: Size = "full"
    thesis: ThesisText | None = None


class CorrectIn(Body):
    reason: str = Field(min_length=1, max_length=TEXT_MAX)
    record: TransactionIn | None = None  # the right record (a note: use ``text``)
    text: str | None = Field(default=None, max_length=TEXT_MAX)


class NoteIn(Body):
    text: str = Field(min_length=1, max_length=TEXT_MAX)
    company_id: int | None = None
    day: date | None = None


class CapeIn(Body):
    value: float = Field(gt=0, lt=200)
