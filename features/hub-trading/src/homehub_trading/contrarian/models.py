"""Sleeve D's tables in the Hub database (prefix ``trading_contrarian_``, migrations
``trading0004`` and ``trading0005``). Times are naive UTC, as in the rest of the module.

This is everything that cannot be rebuilt from the sources: the companies the scanner knows,
every valuation version, the owner's inputs (overrides, typed prices, splits) and records
(trades, cash, notes, theses), positions and their plans, stage events, the stories about
tracked companies, thesis checks, proposals, the alert outbox, the gauge, the run log and the
work queue, plus one compact snapshot per company for the readers.

Append-only tables (:data:`AUDIT_TABLES`): rows are inserted and read. Their only updates are
the write-once stamps named there; :mod:`.store` guards it.

UNTRUSTED DATA: company names come from the SEC's files, story titles and summaries in
``company_news`` come from the internet, and error texts may quote third-party text. They are
plain text, never rendered as HTML and never an instruction (see :mod:`homehub_trading.models`).
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from homehub_trading.models import ERROR_MAX, TITLE_MAX, URL_MAX, Base, utcnow

PREFIX = "trading_contrarian_"
TRACKING = ("none", "system", "owner")
RUN_STATES = ("running", "ok", "partial", "waiting", "failed")
TASK_STATES = ("queued", "done", "failed")


class Company(Base):
    """A company the scanner knows. No numbers live here: fair values typed by the owner, the
    ADR ratio and the caution switch are overrides."""

    __tablename__ = PREFIX + "companies"
    __table_args__ = (UniqueConstraint("symbol", "exchange"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cik: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True)
    symbol: Mapped[str] = mapped_column(String(20))
    exchange: Mapped[str] = mapped_column(String(20))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    name: Mapped[str] = mapped_column(String(200), default="")
    core_name: Mapped[str] = mapped_column(String(200), default="")
    former_names: Mapped[list[str]] = mapped_column(default=lambda: [])
    aliases: Mapped[list[str]] = mapped_column(default=lambda: [])
    negative_keywords: Mapped[list[str]] = mapped_column(default=lambda: [])
    sic: Mapped[int | None] = mapped_column(Integer, nullable=True)
    country: Mapped[str] = mapped_column(String(60), default="")
    in_universe: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    below_floor_since: Mapped[date | None] = mapped_column(Date, nullable=True)
    tracking: Mapped[str] = mapped_column(String(8), default="none", index=True)
    # when the owner first opened the company's page (the weekly research pick skips those)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Snapshot(Base):
    """The newest computed state of a company (one row per company, upserted by the jobs)."""

    __tablename__ = PREFIX + "snapshots"
    __table_args__ = (Index("ix_trading_contrarian_snapshots_tier_rank", "tier", "rank"),)

    company_id: Mapped[int] = mapped_column(
        ForeignKey(PREFIX + "companies.id", ondelete="CASCADE"), primary_key=True
    )
    as_of: Mapped[date] = mapped_column(Date)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_source: Mapped[str] = mapped_column(String(20), default="")
    market_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    high_5y: Mapped[float | None] = mapped_column(Float, nullable=True)
    sma200: Mapped[float | None] = mapped_column(Float, nullable=True)
    flags: Mapped[list[str]] = mapped_column(default=lambda: [])
    years_back: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    criteria: Mapped[list[Any]] = mapped_column(JSON, default=lambda: [])
    tier: Mapped[str | None] = mapped_column(String(12), nullable=True)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    valuation_status: Mapped[str] = mapped_column(String(20), default="not_valued")
    fair_cons: Mapped[float | None] = mapped_column(Float, nullable=True)
    fair_base: Mapped[float | None] = mapped_column(Float, nullable=True)
    buy_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    sell_point: Mapped[float | None] = mapped_column(Float, nullable=True)
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    implied_growth: Mapped[float | None] = mapped_column(Float, nullable=True)
    financials: Mapped[dict[str, Any]] = mapped_column(default=lambda: {})
    price_history: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    extras: Mapped[dict[str, Any]] = mapped_column(default=lambda: {})
    valuation_version_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "valuation_versions.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ValuationVersion(Base):
    """One valuation. Append-only: a change is a new version, nothing is overwritten."""

    __tablename__ = PREFIX + "valuation_versions"
    __table_args__ = (UniqueConstraint("company_id", "version_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(String(12))
    source: Mapped[str] = mapped_column(String(80), default="")
    actor: Mapped[str] = mapped_column(String(40), default="system")
    accession: Mapped[str] = mapped_column(String(25), default="")  # the newest filing it saw
    filing_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # when that was filed
    inputs: Mapped[dict[str, Any]] = mapped_column()
    inputs_hash: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column()  # the valuation settings in force
    params_version: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12))
    eps_cons: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_base: Mapped[float | None] = mapped_column(Float, nullable=True)
    growth_cons: Mapped[float | None] = mapped_column(Float, nullable=True)
    growth_base: Mapped[float | None] = mapped_column(Float, nullable=True)
    band: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    pe_cons: Mapped[float | None] = mapped_column(Float, nullable=True)
    pe_base: Mapped[float | None] = mapped_column(Float, nullable=True)
    fair_cons: Mapped[float | None] = mapped_column(Float, nullable=True)
    fair_base: Mapped[float | None] = mapped_column(Float, nullable=True)
    buy_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    sell_point: Mapped[float | None] = mapped_column(Float, nullable=True)
    flags: Mapped[list[str]] = mapped_column(default=lambda: [])
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    fx_rate: Mapped[float] = mapped_column(Float, default=1.0)
    outputs: Mapped[dict[str, Any]] = mapped_column()  # the whole result, as computed
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Override(Base):
    """One owner input. Append-only; clearing stamps ``cleared_at``/``cleared_by``."""

    __tablename__ = PREFIX + "overrides"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    field: Mapped[str] = mapped_column(String(24))
    value: Mapped[Any] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(String(URL_MAX), default="")
    applies_until: Mapped[str] = mapped_column(String(12), default="cleared")  # or next_annual
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cleared_by: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ManualPrice(Base):
    """A price the owner typed. Append-only: the newest row of a company and day counts."""

    __tablename__ = PREFIX + "manual_prices"
    __table_args__ = (
        Index("ix_trading_contrarian_manual_prices_company_day", "company_id", "day"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"))
    day: Mapped[date] = mapped_column(Date)
    price: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    reason: Mapped[str] = mapped_column(Text, default="")
    entered_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SplitEvent(Base):
    """A split of a listed or tracked company (``ratio`` = new shares per old). Append-only."""

    __tablename__ = PREFIX + "splits"
    __table_args__ = (UniqueConstraint("company_id", "ex_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    ex_date: Mapped[date] = mapped_column(Date)
    ratio: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(20))  # the provider's name, or "owner"
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GaugeMonth(Base):
    """One month of the Shiller P/E (``source``: ``shiller`` or ``typed``)."""

    __tablename__ = PREFIX + "market_gauge"

    month: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(12), default="shiller")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Run(Base):
    """One job run. ``run_key`` names what it covers (a session, an ISO week): a key that
    finished ``ok`` is not run again without ``--force``."""

    __tablename__ = PREFIX + "runs"
    __table_args__ = (UniqueConstraint("job", "run_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job: Mapped[str] = mapped_column(String(20), index=True)
    run_key: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(12), default="running")
    counts: Mapped[dict[str, Any]] = mapped_column(default=lambda: {})
    error: Mapped[str | None] = mapped_column(String(ERROR_MAX), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Task(Base):
    """One queued refresh of a company's fundamentals (``dedupe_key``: one per company)."""

    __tablename__ = PREFIX + "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id", ondelete="CASCADE"))
    dedupe_key: Mapped[str] = mapped_column(String(80), unique=True)
    state: Mapped[str] = mapped_column(String(10), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(String(ERROR_MAX), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Cursor(Base):
    """A named position a job continues from."""

    __tablename__ = PREFIX + "cursors"

    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ------------------------------------------------------------------ migration trading0005

TRANSACTION_KINDS = ("buy", "add", "trim", "sell", "dividend", "cash_in", "cash_out", "note")
SALE_REASONS = ("sell_point", "thesis_break", "stop", "take_profit", "other")
NEWS_ORIGINS = ("feed", "filing", "gdelt", "provider")
FLAG_OUTCOMES = ("intact", "changed", "broken")
PROPOSAL_KINDS = ("risk_discount", "remove_discount", "model_target")
ALERT_STATES = ("pending", "sent", "failed", "stale", "suppressed")
NOTE_STATES = ("queued", "done")


class Thesis(Base):
    """One version of the owner's thesis on a company. Append-only: an edit is a new version."""

    __tablename__ = PREFIX + "theses"
    __table_args__ = (UniqueConstraint("company_id", "version_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    thesis: Mapped[str] = mapped_column(Text, default="")
    fear_narrative: Mapped[str] = mapped_column(Text, default="")
    management_note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Position(Base):
    """One position, open or closed. Its numbers are worked out from its transactions and its
    plan is the newest ``position_plans`` row; the closing stamps are written once, with the
    sale that sells the last share."""

    __tablename__ = PREFIX + "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    opened_at: Mapped[date] = mapped_column(Date)
    closed_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    result_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    result_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    lesson: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PositionPlan(Base):
    """One version of a position's plan. Append-only. Prices and EUR amounts are
    exact decimals kept as text; :class:`~.sizing.Plan` reads them back."""

    __tablename__ = PREFIX + "position_plans"
    __table_args__ = (UniqueConstraint("position_id", "version_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "positions.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(String(12))  # first_buy, split, correction
    source: Mapped[str] = mapped_column(String(80), default="")  # the record or split behind it
    size: Mapped[str] = mapped_column(String(4))  # full or half
    first_entry: Mapped[str] = mapped_column(String(40))
    levels: Mapped[list[str]] = mapped_column()
    stop: Mapped[str] = mapped_column(String(40))
    planned_eur: Mapped[str] = mapped_column(String(40))
    tranche_eur: Mapped[str] = mapped_column(String(40))
    risk_budget_eur: Mapped[str] = mapped_column(String(40))
    worst_loss_eur: Mapped[str] = mapped_column(String(40))
    worst_loss_share: Mapped[str] = mapped_column(String(40))
    capped_by: Mapped[str] = mapped_column(String(8))
    settings: Mapped[dict[str, Any]] = mapped_column()
    created_by: Mapped[str] = mapped_column(String(40), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RiskEvent(Base):
    """A pause or a reset of sleeve D. Append-only: the sleeve is paused while its newest row
    is a pause."""

    __tablename__ = PREFIX + "risk_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))  # paused or reset
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    by: Mapped[str] = mapped_column(String(40), default="system")
    reason: Mapped[str] = mapped_column(Text, default="")
    peak_eur: Mapped[float] = mapped_column(Float)
    deposits_eur: Mapped[float] = mapped_column(Float, default=0.0)  # net cash rows by then


class Transaction(Base):
    """One record of the owner: a trade, a cash row, a dividend or a note.
    Append-only: "Correct" stamps the old row void and writes a new one that points to it."""

    __tablename__ = PREFIX + "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "companies.id"), nullable=True, index=True
    )
    position_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "positions.id"), nullable=True, index=True
    )
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    quantity: Mapped[str | None] = mapped_column(String(40), nullable=True)  # a decimal string
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    fx: Mapped[float | None] = mapped_column(Float, nullable=True)  # currency units per EUR
    fees_eur: Mapped[float] = mapped_column(Float, default=0.0)
    amount_eur: Mapped[float | None] = mapped_column(Float, nullable=True)  # cash and dividends
    tranche_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reasoning: Mapped[str] = mapped_column(Text, default="")
    checklist: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    rule_breaks: Mapped[list[str]] = mapped_column(default=lambda: [])
    sale_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    lesson: Mapped[str | None] = mapped_column(Text, nullable=True)
    valuation_version_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "valuation_versions.id"), nullable=True
    )
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "theses.id"), nullable=True
    )
    stage_at_trade: Mapped[str] = mapped_column(String(32), default="")
    risk_check: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    corrects_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "transactions.id"), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    voided_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    voided_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class EquityDay(Base):
    """The sleeve at one close. ``deposits_eur`` is the sum of the cash rows by then: a cash
    row moves the peak by its amount, so a deposit cannot hide a drawdown."""

    __tablename__ = PREFIX + "equity_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    equity_eur: Mapped[float] = mapped_column(Float)
    cash_eur: Mapped[float] = mapped_column(Float)
    peak_eur: Mapped[float] = mapped_column(Float)
    deposits_eur: Mapped[float] = mapped_column(Float, default=0.0)
    fx: Mapped[float] = mapped_column(Float, default=1.0)  # USD per EUR that day
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class StageEvent(Base):
    """One stage change of a company, with its cause. Append-only. ``to_stage`` ""
    = no longer listed; ``reason`` is the reason of a sell signal; ``offline`` marks a change
    found while catching up on missed sessions (its alert is collapsed)."""

    __tablename__ = PREFIX + "stage_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    position_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "positions.id"), nullable=True
    )
    from_stage: Mapped[str] = mapped_column(String(16), default="")
    from_reason: Mapped[str] = mapped_column(String(16), default="")
    to_stage: Mapped[str] = mapped_column(String(16), default="")
    reason: Mapped[str] = mapped_column(String(16), default="")
    cause: Mapped[str] = mapped_column(String(20))
    ref: Mapped[str] = mapped_column(String(120), default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    session: Mapped[date | None] = mapped_column(Date, nullable=True)
    offline: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CompanyNews(Base):
    """A story about a tracked company. ``origin`` ``feed`` links a row of the
    spider's ``trading_news_items`` (which is never changed); the other origins hold the story
    itself. UNTRUSTED DATA: title, summary and url are third-party text."""

    __tablename__ = PREFIX + "company_news"
    __table_args__ = (UniqueConstraint("company_id", "story_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    origin: Mapped[str] = mapped_column(String(10))
    story_key: Mapped[str] = mapped_column(String(80))  # feed:<id>, filing:<accession>, url:<hash>
    news_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    url: Mapped[str] = mapped_column(String(URL_MAX), default="")
    title: Mapped[str] = mapped_column(String(TITLE_MAX), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    title_key: Mapped[str] = mapped_column(String(64), default="", index=True)
    accession: Mapped[str] = mapped_column(String(25), default="")
    form: Mapped[str] = mapped_column(String(20), default="")
    items: Mapped[list[str]] = mapped_column(default=lambda: [])
    relevance: Mapped[int] = mapped_column(Integer, default=0)
    matched_by: Mapped[list[str]] = mapped_column(default=lambda: [])
    tags: Mapped[list[Any]] = mapped_column(JSON, default=lambda: [])  # tag, severity, label
    kind: Mapped[str] = mapped_column(String(8))  # about or mention
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dismissed_by: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Flag(Base):
    """A thesis check: one open check per company and tag. Append-only: the owner's
    answer is stamped once, and a check that opens again is a new row."""

    __tablename__ = PREFIX + "flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    tag: Mapped[str] = mapped_column(String(16))
    severity: Mapped[str] = mapped_column(String(6))  # major or minor
    label: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(120), default="")
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolved_outcome: Mapped[str | None] = mapped_column(String(8), nullable=True)
    resolved_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class FlagEvidence(Base):
    """A story behind a thesis check."""

    __tablename__ = PREFIX + "flag_evidence"
    __table_args__ = (UniqueConstraint("flag_id", "company_news_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    flag_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "flags.id"), index=True)
    company_news_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "company_news.id"), nullable=True
    )
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Proposal(Base):
    """A proposed change of a sell point: applied only when the owner accepts.
    Append-only; its status follows from the stamps."""

    __tablename__ = PREFIX + "proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    flag_id: Mapped[int | None] = mapped_column(ForeignKey(PREFIX + "flags.id"), nullable=True)
    valuation_version_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    proposed_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    basis: Mapped[dict[str, Any]] = mapped_column(default=lambda: {})
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    decided_decision: Mapped[str | None] = mapped_column(String(8), nullable=True)
    decided_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    decided_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Alert(Base):
    """One alert line, written in the transaction of its cause. ``key`` makes a
    cause alert once."""

    __tablename__ = PREFIX + "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    priority: Mapped[int] = mapped_column(Integer)
    essential: Mapped[bool] = mapped_column(Boolean, default=False)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey(PREFIX + "companies.id"), nullable=True
    )
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    not_before: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(String(ERROR_MAX), nullable=True)


class ResearchNote(Base):
    """One request for a research note and, once written, its text. Reading
    material only: no engine reads this table. UNTRUSTED DATA: ``text`` is model output."""

    __tablename__ = PREFIX + "research_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey(PREFIX + "companies.id"), index=True)
    status: Mapped[str] = mapped_column(String(8), default="queued", index=True)
    trigger: Mapped[str] = mapped_column(String(16))  # new_gem, thesis_check or owner
    requested_by: Mapped[str] = mapped_column(String(40), default="system")
    bundle_hash: Mapped[str] = mapped_column(String(64), default="")
    prompt_version: Mapped[str] = mapped_column(String(20), default="")
    model: Mapped[str] = mapped_column(String(60), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Digest(Base):
    """One weekly digest: the body the Scanner dialog shows and its one line."""

    __tablename__ = PREFIX + "digests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    iso_week: Mapped[str] = mapped_column(String(10), unique=True)
    body: Mapped[dict[str, Any]] = mapped_column()
    line: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WebCache(Base):
    """Validators (ETag / Last-Modified) and robots.txt bodies of the company sources and the
    SEC feeds. A cache: it can be emptied at any time. Kept apart from the spider's own cache
    so that neither hides a "not modified" answer from the other."""

    __tablename__ = PREFIX + "http_cache"

    url: Mapped[str] = mapped_column(String(URL_MAX), primary_key=True)
    etag: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(String(100), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)  # robots.txt only
    status: Mapped[int] = mapped_column(Integer, default=200)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# Append-only tables and the write-once columns that may be set on an existing row.
AUDIT_TABLES: dict[type[Base], frozenset[str]] = {
    ValuationVersion: frozenset(),
    Override: frozenset({"cleared_at", "cleared_by"}),
    ManualPrice: frozenset(),
    SplitEvent: frozenset(),
    PositionPlan: frozenset(),
    Thesis: frozenset(),
    Transaction: frozenset({"voided_at", "voided_by", "voided_reason"}),
    StageEvent: frozenset(),
    Proposal: frozenset(
        {
            "decided_at",
            "decided_by",
            "decided_decision",
            "decided_value",
            "decided_note",
            "expired_at",
        }
    ),
    Flag: frozenset({"resolved_at", "resolved_by", "resolved_outcome", "resolved_note"}),
    RiskEvent: frozenset(),
    Position: frozenset({"closed_at", "exit_reason", "result_eur", "result_pct", "lesson"}),
}
STAMPS = frozenset(name for names in AUDIT_TABLES.values() for name in names)
