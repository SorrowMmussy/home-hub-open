"""The owner's book: theses, positions and their plans, the records (trades, cash, notes), the
sleeve's cash, value and peak, and the pause switch. Reads and writes of those tables only; the
arithmetic is :mod:`.portfolio` and :mod:`.sizing`.

Nothing here decides anything: :mod:`.planner` asks the risk layer, :mod:`.stages` moves the
stages, :mod:`.actions` is what the owner does. Nothing here commits: the caller owns the
transaction.

Prices and exchange rates come from the snapshots (the jobs write them), so everything here
works with the Hub database alone: no data dir, no network.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import portfolio, sizing
from homehub_trading.contrarian.models import (
    Company,
    EquityDay,
    Position,
    PositionPlan,
    RiskEvent,
    Snapshot,
    SplitEvent,
    Thesis,
    Transaction,
)
from homehub_trading.contrarian.params import ContrarianParams
from homehub_trading.contrarian.portfolio import PositionState, Record
from homehub_trading.contrarian.sizing import Plan, dec
from homehub_trading.data.calendar import trading_days
from homehub_trading.settings import ContrarianSettings, SignalsSettings

SYSTEM = "system"
EUR = "EUR"


@dataclass(frozen=True)
class Context:
    """What every sleeve D action needs to know: the settings in force and the time."""

    signals: SignalsSettings
    settings: ContrarianSettings
    now: datetime  # naive UTC

    @property
    def params(self) -> ContrarianParams:
        return self.settings.params

    @property
    def today(self) -> date:
        return self.now.date()

    @property
    def budget_eur(self) -> float:
        """Sleeve D's configured budget (0 = not set: nothing is sized or checked)."""
        return self.signals.budget("D")


# ----------------------------------------------------------------------------- theses


def current_thesis(db: Session, company_id: int) -> Thesis | None:
    return db.scalars(
        select(Thesis)
        .where(Thesis.company_id == company_id)
        .order_by(Thesis.version_no.desc())
        .limit(1)
    ).first()


def theses(db: Session, company_id: int) -> list[Thesis]:
    return list(
        db.scalars(
            select(Thesis).where(Thesis.company_id == company_id).order_by(Thesis.version_no)
        )
    )


def add_thesis(
    db: Session,
    company_id: int,
    *,
    thesis: str,
    fear_narrative: str = "",
    management_note: str = "",
    created_by: str,
    now: datetime,
) -> Thesis:
    """A new version of the thesis: the versions before stay as they are."""
    current = current_thesis(db, company_id)
    row = Thesis(
        company_id=company_id,
        version_no=(current.version_no + 1) if current else 1,
        thesis=thesis.strip(),
        fear_narrative=fear_narrative.strip(),
        management_note=management_note.strip(),
        created_by=created_by,
        created_at=now,
    )
    db.add(row)
    db.flush()
    return row


# ---------------------------------------------------------------------------- records


def as_record(t: Transaction) -> Record:
    return Record(
        id=t.id,
        kind=t.kind,
        day=t.trade_date,
        quantity=Decimal(t.quantity) if t.quantity else portfolio.ZERO,
        price=dec(t.price) if t.price is not None else portfolio.ZERO,
        fx=dec(t.fx) if t.fx else Decimal(1),
        fees_eur=dec(t.fees_eur or 0.0),
        amount_eur=dec(t.amount_eur) if t.amount_eur is not None else portfolio.ZERO,
    )


def transactions(
    db: Session,
    *,
    company_id: int | None = None,
    position_id: int | None = None,
    kinds: Sequence[str] = (),
    include_void: bool = False,
) -> list[Transaction]:
    """The owner's records, oldest first. Void rows only when asked for (the journal)."""
    query = select(Transaction).order_by(Transaction.trade_date, Transaction.id)
    if company_id is not None:
        query = query.where(Transaction.company_id == company_id)
    if position_id is not None:
        query = query.where(Transaction.position_id == position_id)
    if kinds:
        query = query.where(Transaction.kind.in_(kinds))
    if not include_void:
        query = query.where(Transaction.voided_at.is_(None))
    return list(db.scalars(query))


def split_pairs(db: Session, company_id: int) -> list[tuple[date, Decimal]]:
    """(ex-date, ratio) of every split on record for a company, oldest first."""
    rows = db.execute(
        select(SplitEvent.ex_date, SplitEvent.ratio)
        .where(SplitEvent.company_id == company_id)
        .order_by(SplitEvent.ex_date)
    )
    return [(ex_date, dec(ratio)) for ex_date, ratio in rows]


# -------------------------------------------------------------------------- positions


def open_position(db: Session, company_id: int) -> Position | None:
    return db.scalars(
        select(Position)
        .where(Position.company_id == company_id, Position.closed_at.is_(None))
        .order_by(Position.id.desc())
        .limit(1)
    ).first()


def positions(
    db: Session, *, open_only: bool = True, company_id: int | None = None
) -> list[Position]:
    query = select(Position).order_by(Position.opened_at, Position.id)
    if open_only:
        query = query.where(Position.closed_at.is_(None))
    if company_id is not None:
        query = query.where(Position.company_id == company_id)
    return list(db.scalars(query))


def held_company_ids(db: Session) -> frozenset[int]:
    """The companies with an open position."""
    return frozenset(db.scalars(select(Position.company_id).where(Position.closed_at.is_(None))))


def position_records(db: Session, position: Position) -> list[Transaction]:
    return transactions(db, position_id=position.id)


def position_state(db: Session, position: Position) -> PositionState:
    """A position worked out from its records that are not void, splits applied."""
    rows = [as_record(t) for t in position_records(db, position)]
    return portfolio.fold(rows, split_pairs(db, position.company_id))


def plan_row(db: Session, position_id: int) -> PositionPlan | None:
    """The plan in force: the newest version."""
    return db.scalars(
        select(PositionPlan)
        .where(PositionPlan.position_id == position_id)
        .order_by(PositionPlan.version_no.desc())
        .limit(1)
    ).first()


def plan_rows(db: Session, position_id: int) -> list[PositionPlan]:
    return list(
        db.scalars(
            select(PositionPlan)
            .where(PositionPlan.position_id == position_id)
            .order_by(PositionPlan.version_no)
        )
    )


def as_plan(row: PositionPlan) -> Plan:
    return Plan(
        size=row.size,
        first_entry=Decimal(row.first_entry),
        levels=tuple(Decimal(level) for level in row.levels),
        stop=Decimal(row.stop),
        planned_eur=Decimal(row.planned_eur),
        tranche_eur=Decimal(row.tranche_eur),
        risk_budget_eur=Decimal(row.risk_budget_eur),
        worst_loss_eur=Decimal(row.worst_loss_eur),
        worst_loss_share=Decimal(row.worst_loss_share),
        capped_by=row.capped_by,
        settings=dict(row.settings),
    )


def current_plan(db: Session, position_id: int) -> Plan | None:
    row = plan_row(db, position_id)
    return as_plan(row) if row is not None else None


def add_plan(
    db: Session,
    position: Position,
    plan: Plan,
    *,
    trigger: str,
    source: str = "",
    created_by: str = SYSTEM,
    now: datetime,
) -> PositionPlan:
    """A new version of a position's plan. A plan changes in no other way."""
    if trigger not in sizing.TRIGGERS:
        raise ValueError(f"a plan version's trigger is one of {', '.join(sizing.TRIGGERS)}")
    current = plan_row(db, position.id)
    row = PositionPlan(
        position_id=position.id,
        version_no=(current.version_no + 1) if current else 1,
        trigger=trigger,
        source=source,
        size=plan.size,
        first_entry=str(plan.first_entry),
        levels=[str(level) for level in plan.levels],
        stop=str(plan.stop),
        planned_eur=str(plan.planned_eur),
        tranche_eur=str(plan.tranche_eur),
        risk_budget_eur=str(plan.risk_budget_eur),
        worst_loss_eur=str(plan.worst_loss_eur),
        worst_loss_share=str(plan.worst_loss_share),
        capped_by=plan.capped_by,
        settings=dict(plan.settings),
        created_by=created_by,
        created_at=now,
    )
    db.add(row)
    db.flush()
    return row


def stop_on(db: Session, position: Position, plan: Plan, day: date) -> Decimal:
    """The plan's stop on the price basis of ``day``: today's stop times the ratio of every
    split after that day (the plan divides by a split when it is recorded)."""
    later = [ratio for ex_date, ratio in split_pairs(db, position.company_id) if ex_date > day]
    return sizing.level_on(plan.stop, later)


def last_exit(db: Session, company_id: int) -> Position | None:
    """The company's newest closed position."""
    return db.scalars(
        select(Position)
        .where(Position.company_id == company_id, Position.closed_at.is_not(None))
        .order_by(Position.closed_at.desc(), Position.id.desc())
        .limit(1)
    ).first()


def sessions_between(start: date, end: date) -> int:
    """Trading days from ``start`` to ``end``: 0 on the same day."""
    return max(0, len(trading_days(start, end)) - 1) if end >= start else 0


# ------------------------------------------------------------------- prices and rates


@dataclass(frozen=True)
class Quote:
    """A company's newest price as the database knows it, on the basis of every split on
    record (the basis of the records' quantities and the plan's levels)."""

    price: Decimal | None = None
    as_of: date | None = None
    source: str = ""
    stale: bool = False
    fx: Decimal | None = None  # units of the company's currency per EUR


def fx_per_eur(
    currency: str, snapshot: Snapshot | None, signals: SignalsSettings
) -> Decimal | None:
    """Units of ``currency`` per EUR: the ECB rate the last scan stored on the snapshot, else
    the module's EUR/USD fallback for a dollar price. ``None`` = not known."""
    if currency.upper() == EUR:
        return Decimal(1)
    stored = (snapshot.extras or {}).get("fx_per_eur") if snapshot is not None else None
    if stored:
        return dec(stored)
    return dec(signals.eurusd_fallback) if currency.upper() == "USD" else None


def quote(db: Session, company: Company, ctx: Context) -> Quote:
    snapshot = db.get(Snapshot, company.id)
    fx = fx_per_eur(company.currency, snapshot, ctx.signals)
    if snapshot is None or snapshot.price is None:
        return Quote(fx=fx)
    extras = snapshot.extras or {}
    day = date.fromisoformat(extras["price_day"]) if extras.get("price_day") else snapshot.as_of
    stale = sessions_between(day, ctx.today) > ctx.params.lifecycle.stale_sessions
    # on today's basis, like the quantities and the plan's levels: a split recorded after the
    # price's session divides it (the next close comes as traded on the new basis)
    price = dec(snapshot.price)
    for ex_date, ratio in split_pairs(db, company.id):
        if ex_date > day:
            price /= ratio
    return Quote(price, day, snapshot.price_source, stale, fx)


# ------------------------------------------------------------------------- the sleeve


@dataclass(frozen=True)
class Holding:
    """One open position with its numbers."""

    position: Position
    company: Company
    state: PositionState
    plan: Plan | None
    plan_version_no: int | None
    quote: Quote
    numbers: portfolio.RowNumbers
    sell_point: Decimal | None

    @property
    def tranches_filled(self) -> int:
        return len(self.state.fills)


@dataclass(frozen=True)
class Sleeve:
    """Sleeve D right now."""

    budget_eur: Decimal  # the configured budget; 0 = not set
    cash_rows: bool  # the owner (or the first use) has written cash rows
    cash_eur: Decimal | None  # None = not set
    deposits_eur: Decimal
    holdings: tuple[Holding, ...] = ()
    paused: bool = False
    paused_reason: str = ""
    peak_eur: Decimal = portfolio.ZERO

    @property
    def has_budget(self) -> bool:
        return self.budget_eur > 0

    @property
    def invested_eur(self) -> Decimal:
        """What the open shares cost."""
        return sum((h.state.cost_eur for h in self.holdings), portfolio.ZERO)

    @property
    def value_eur(self) -> Decimal:
        """The value of the positions that have a price."""
        return sum(
            (h.numbers.value_eur for h in self.holdings if h.numbers.value_eur is not None),
            portfolio.ZERO,
        )

    @property
    def unpriced(self) -> int:
        return sum(1 for h in self.holdings if h.numbers.value_eur is None)

    @property
    def equity_eur(self) -> Decimal:
        """Cash plus the value of the positions (a position without a price counts at cost)."""
        at_cost = sum(
            (h.state.cost_eur for h in self.holdings if h.numbers.value_eur is None),
            portfolio.ZERO,
        )
        return (self.cash_eur or portfolio.ZERO) + self.value_eur + at_cost

    @property
    def weight_base(self) -> Decimal:
        """What a weight is a share of: the sleeve's value, or with no cash set the invested
        value."""
        return self.equity_eur if self.cash_eur is not None else self.value_eur

    @property
    def budget_drift(self) -> Decimal | None:
        """Configured budget minus what the cash rows add up to, when the two differ."""
        if not self.has_budget or not self.cash_rows:
            return None
        drift = self.budget_eur - self.deposits_eur
        return drift if abs(drift) >= Decimal("0.01") else None


def all_records(db: Session) -> list[Record]:
    return [as_record(t) for t in transactions(db)]


def has_cash_rows(db: Session) -> bool:
    count = db.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.kind.in_(portfolio.CASH_KINDS), Transaction.voided_at.is_(None))
    )
    return bool(count)


def is_paused(db: Session) -> tuple[bool, str]:
    """The sleeve is paused while its newest risk event is a pause."""
    newest = db.scalars(select(RiskEvent).order_by(RiskEvent.id.desc()).limit(1)).first()
    if newest is None or newest.kind != "paused":
        return False, ""
    return True, newest.reason


def holding(db: Session, position: Position, ctx: Context) -> Holding:
    company = db.get(Company, position.company_id)
    if company is None:  # a position always has its company (foreign key)
        raise LookupError(f"position {position.id} has no company")
    snapshot = db.get(Snapshot, company.id)
    state = position_state(db, position)
    row = plan_row(db, position.id)
    plan = as_plan(row) if row is not None else None
    q = quote(db, company, ctx)
    sell = dec(snapshot.sell_point) if snapshot is not None and snapshot.sell_point else None
    numbers = portfolio.row_numbers(state, q.price, q.fx, sell, plan.stop if plan else None)
    return Holding(
        position, company, state, plan, row.version_no if row else None, q, numbers, sell
    )


def _peak_base(db: Session, before: date | None = None) -> tuple[Decimal, Decimal] | None:
    """(peak, cash rows by then) to build on: the newest equity day (before ``before`` when
    given), or a reset that came after it. ``None`` = the sleeve has no history yet."""
    query = select(EquityDay).order_by(EquityDay.day.desc()).limit(1)
    if before is not None:
        query = query.where(EquityDay.day < before)
    day = db.scalars(query).first()
    reset = db.scalars(
        select(RiskEvent).where(RiskEvent.kind == "reset").order_by(RiskEvent.id.desc()).limit(1)
    ).first()
    if reset is not None and (day is None or reset.at >= day.updated_at):
        return dec(reset.peak_eur), dec(reset.deposits_eur)
    if day is not None:
        return dec(day.peak_eur), dec(day.deposits_eur)
    return None


def peak(db: Session, equity: Decimal, deposits: Decimal, before: date | None = None) -> Decimal:
    """The sleeve's peak: the newest stored peak (an equity day, or a reset that came after
    it), moved by the cash rows since, and never under the value given. A cash row moves the
    peak by its amount, so a deposit cannot hide a drawdown and a withdrawal cannot cause one."""
    base = _peak_base(db, before)
    if base is None:
        return equity
    high, then = base
    return max(equity, high + (deposits - then))


def sleeve(db: Session, ctx: Context) -> Sleeve:
    records = all_records(db)
    rows = has_cash_rows(db)
    budget = dec(ctx.budget_eur)
    cash: Decimal | None = None
    if rows:
        cash = portfolio.cash(records)
    elif budget > 0:
        cash = budget + portfolio.cash(records)  # the budget's cash row is written at first use
    deposits = portfolio.deposits(records) if rows else budget
    held = tuple(holding(db, p, ctx) for p in positions(db))
    paused, reason = is_paused(db)
    view = Sleeve(budget, rows, cash, deposits, held, paused, reason)
    return Sleeve(
        budget, rows, cash, deposits, held, paused, reason, peak(db, view.equity_eur, deposits)
    )


# ---------------------------------------------------------------- equity and the switch


@dataclass(frozen=True)
class Starts:
    """The sleeve's value at the last close before today and at the end of last week, moved
    by the cash rows since (a deposit is not a gain, a withdrawal not a loss)."""

    day_start_eur: Decimal
    week_start_eur: Decimal


def starts(db: Session, view: Sleeve, today: date) -> Starts:
    def before(day: date) -> Decimal:
        row = db.scalars(
            select(EquityDay).where(EquityDay.day < day).order_by(EquityDay.day.desc()).limit(1)
        ).first()
        if row is None:
            return view.equity_eur
        return dec(row.equity_eur) + (view.deposits_eur - dec(row.deposits_eur))

    monday = date.fromordinal(today.toordinal() - today.weekday())
    return Starts(before(today), before(monday))


def save_equity_day(
    db: Session, day: date, view: Sleeve, usd_per_eur: float, now: datetime
) -> EquityDay:
    """Insert or replace the sleeve's row for one close. The peak follows the cash rows."""
    equity, deposits = view.equity_eur, view.deposits_eur
    high = peak(db, equity, deposits, before=day)
    values = {
        "equity_eur": float(equity),
        "cash_eur": float(view.cash_eur or portfolio.ZERO),
        "peak_eur": float(high),
        "deposits_eur": float(deposits),
        "fx": float(usd_per_eur),
    }
    row = db.get(EquityDay, day)
    if row is None:
        row = EquityDay(day=day, updated_at=now, **values)
        db.add(row)
    elif any(getattr(row, name) != value for name, value in values.items()):
        for name, value in values.items():
            setattr(row, name, value)
        row.updated_at = now
    db.flush()
    return row


def equity_days(db: Session, limit: int | None = None) -> list[EquityDay]:
    query = select(EquityDay).order_by(EquityDay.day.desc())
    rows = list(db.scalars(query.limit(limit) if limit else query))
    return rows[::-1]


def add_risk_event(
    db: Session,
    kind: str,
    *,
    by: str,
    reason: str,
    peak_eur: Decimal,
    deposits_eur: Decimal,
    now: datetime,
) -> RiskEvent:
    if kind not in ("paused", "reset"):
        raise ValueError("a risk event is a pause or a reset")
    row = RiskEvent(
        kind=kind,
        at=now,
        by=by,
        reason=reason,
        peak_eur=float(peak_eur),
        deposits_eur=float(deposits_eur),
    )
    db.add(row)
    db.flush()
    return row


def risk_events(db: Session) -> list[RiskEvent]:
    return list(db.scalars(select(RiskEvent).order_by(RiskEvent.id)))


def drawdown(view: Sleeve) -> Decimal:
    """How far the sleeve stands under its peak, as a share of the peak."""
    if view.peak_eur <= 0:
        return portfolio.ZERO
    return max(portfolio.ZERO, Decimal(1) - view.equity_eur / view.peak_eur)


# ------------------------------------------------------------------------ small reads


def company_of(db: Session, company_id: int | None) -> Company | None:
    return db.get(Company, company_id) if company_id is not None else None


def closed_positions(db: Session) -> list[Position]:
    return list(
        db.scalars(
            select(Position)
            .where(Position.closed_at.is_not(None))
            .order_by(Position.closed_at.desc(), Position.id.desc())
        )
    )


def companies_by_id(db: Session, ids: Iterable[int]) -> dict[int, Company]:
    wanted = set(ids)
    if not wanted:
        return {}
    return {c.id: c for c in db.scalars(select(Company).where(Company.id.in_(wanted)))}
