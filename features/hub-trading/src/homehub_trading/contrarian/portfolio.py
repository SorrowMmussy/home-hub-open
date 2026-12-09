"""The arithmetic of holdings and of the journal, on plain records.

Every derived number comes from the records that are not void: a position's quantity, cost and
realized result, the sleeve's cash, the numbers of a holdings row, the journal's statistics.

- **Cost** is average cost in EUR, fees included: a sale takes cost out in proportion to the
  shares it sells, and the realized part of a trim stays on the position.
- **Splits** are applied on read: a record made before a split counts its quantity times the
  ratio and its price divided by it, so value, cost and P/L do not move.
- Money is kept as exact decimals here and rounded only where it is shown.

Pure: no IO, no clock.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

BUYS = ("buy", "add")
SALES = ("trim", "sell")
CASH_KINDS = ("cash_in", "cash_out")
ZERO = Decimal(0)
MIN_TRADES_TO_JUDGE = 10


@dataclass(frozen=True)
class Record:
    """A record of the owner as the arithmetic needs it (void rows are left out by the caller)."""

    id: int
    kind: str
    day: date
    quantity: Decimal = ZERO
    price: Decimal = ZERO  # in the instrument's currency, as traded that day
    fx: Decimal = Decimal(1)  # units of the instrument's currency per EUR that day
    fees_eur: Decimal = ZERO
    amount_eur: Decimal = ZERO  # cash rows and dividends

    @property
    def gross_eur(self) -> Decimal:
        """Quantity x price in EUR at the trade's own exchange rate, before fees."""
        return self.quantity * self.price / self.fx if self.fx else ZERO


@dataclass(frozen=True)
class Fill:
    """One buy on today's share basis: what it cost and the price per share."""

    record_id: int
    day: date
    eur: Decimal  # paid, fees included
    price: Decimal  # per share, divided by the splits since
    quantity: Decimal  # shares, multiplied by the splits since


@dataclass(frozen=True)
class PositionState:
    """Where a position stands after its records."""

    quantity: Decimal = ZERO  # open shares, on today's basis
    cost_eur: Decimal = ZERO  # what the open shares cost, fees included
    cost_ccy: Decimal = ZERO  # the same in the instrument's currency, without fees
    realized_eur: Decimal = ZERO  # result of the shares sold so far
    bought_eur: Decimal = ZERO  # everything paid for buys, fees included
    sold_eur: Decimal = ZERO  # everything received from sales, after fees
    dividends_eur: Decimal = ZERO
    fills: tuple[Fill, ...] = ()
    first_day: date | None = None
    last_buy_day: date | None = None
    last_day: date | None = None  # the newest trade

    @property
    def is_open(self) -> bool:
        return self.quantity > 0

    @property
    def avg_cost(self) -> Decimal | None:
        """Average cost per open share in the instrument's currency (without fees)."""
        return self.cost_ccy / self.quantity if self.quantity > 0 else None

    @property
    def result_pct(self) -> Decimal | None:
        """The realized result as a share of everything paid in (a closed position's result)."""
        return self.realized_eur / self.bought_eur if self.bought_eur > 0 else None


def split_factor(splits: Iterable[tuple[date, Decimal]], after: date) -> Decimal:
    """The product of the ratios of the splits with an ex-date after ``after``."""
    factor = Decimal(1)
    for ex_date, ratio in splits:
        if ex_date > after:
            factor *= ratio
    return factor


def fold(records: Iterable[Record], splits: Sequence[tuple[date, Decimal]] = ()) -> PositionState:
    """A position from its records, oldest first (by day, then by id)."""
    quantity = cost_eur = cost_ccy = realized = bought = sold = dividends = ZERO
    fills: list[Fill] = []
    first = last_buy = last = None
    for r in sorted(records, key=lambda r: (r.day, r.id)):
        factor = split_factor(splits, r.day)
        shares = r.quantity * factor
        if r.kind in BUYS:
            paid = r.gross_eur + r.fees_eur
            quantity += shares
            cost_eur += paid
            cost_ccy += r.quantity * r.price
            bought += paid
            fills.append(Fill(r.id, r.day, paid, r.price / factor, shares))
            first, last_buy, last = first or r.day, r.day, r.day
        elif r.kind in SALES:
            received = r.gross_eur - r.fees_eur
            share = min(Decimal(1), shares / quantity) if quantity > 0 else Decimal(1)
            realized += received - cost_eur * share
            cost_eur -= cost_eur * share
            cost_ccy -= cost_ccy * share
            quantity = max(ZERO, quantity - shares)
            sold += received
            last = r.day
        elif r.kind == "dividend":
            dividends += r.amount_eur
    if quantity == 0:
        cost_eur = cost_ccy = ZERO
    return PositionState(
        quantity, cost_eur, cost_ccy, realized, bought, sold, dividends, tuple(fills), first,
        last_buy, last,
    )  # fmt: skip


def cash(records: Iterable[Record]) -> Decimal:
    """The sleeve's cash: the cash rows, minus buys with fees, plus sales after fees, plus
    dividends."""
    total = ZERO
    for r in records:
        if r.kind == "cash_in" or r.kind == "dividend":
            total += r.amount_eur
        elif r.kind == "cash_out":
            total -= r.amount_eur
        elif r.kind in BUYS:
            total -= r.gross_eur + r.fees_eur
        elif r.kind in SALES:
            total += r.gross_eur - r.fees_eur
    return total


def deposits(records: Iterable[Record]) -> Decimal:
    """Net cash the owner put in: cash in minus cash out. What moves the sleeve's peak."""
    total = ZERO
    for r in records:
        if r.kind == "cash_in":
            total += r.amount_eur
        elif r.kind == "cash_out":
            total -= r.amount_eur
    return total


def value_eur(quantity: Decimal, price: Decimal | None, fx: Decimal | None) -> Decimal | None:
    """Quantity x price / (the instrument's currency per EUR today)."""
    if price is None or fx is None or fx <= 0:
        return None
    return quantity * price / fx


@dataclass(frozen=True)
class RowNumbers:
    """The numbers of one holdings row. ``None`` = not known (no price, no target)."""

    value_eur: Decimal | None = None
    pnl_eur: Decimal | None = None
    pnl_pct: Decimal | None = None
    to_sell_pct: Decimal | None = None  # sell point / price - 1
    to_sell_abs: Decimal | None = None  # sell point - price
    progress: Decimal | None = None  # 0..1 from the average cost to the sell point
    sell_under_cost: bool = False  # "sell point under your cost"
    to_stop_pct: Decimal | None = None  # stop / price - 1


def progress(
    price: Decimal, avg_cost: Decimal | None, sell_point: Decimal | None
) -> tuple[Decimal | None, bool]:
    """(the marker on the row's track, sell point at or under the cost).

    ``(price - average cost) / (sell point - average cost)``, clamped to 0..1. With the sell
    point at or under the average cost: 1 once the price has reached it, else 0.
    """
    if avg_cost is None or sell_point is None:
        return None, False
    if sell_point <= avg_cost:
        return (Decimal(1) if price >= sell_point else ZERO), True
    share = (price - avg_cost) / (sell_point - avg_cost)
    return min(Decimal(1), max(ZERO, share)), False


def row_numbers(
    state: PositionState,
    price: Decimal | None,
    fx: Decimal | None,
    sell_point: Decimal | None,
    stop: Decimal | None,
) -> RowNumbers:
    value = value_eur(state.quantity, price, fx)
    if value is None or price is None or price <= 0:
        return RowNumbers()
    pnl = value - state.cost_eur
    track, under = progress(price, state.avg_cost, sell_point)
    return RowNumbers(
        value_eur=value,
        pnl_eur=pnl,
        pnl_pct=pnl / state.cost_eur if state.cost_eur > 0 else None,
        to_sell_pct=sell_point / price - 1 if sell_point is not None else None,
        to_sell_abs=sell_point - price if sell_point is not None else None,
        progress=track,
        sell_under_cost=under,
        to_stop_pct=stop / price - 1 if stop is not None else None,
    )


def weight(value: Decimal | None, total: Decimal | None) -> Decimal | None:
    """A value as a share of the sleeve (or, with no budget set, of the invested value)."""
    if value is None or total is None or total <= 0:
        return None
    return value / total


# ------------------------------------------------------------------------- the journal


@dataclass(frozen=True)
class Closed:
    """A closed position as the statistics need it."""

    result_eur: Decimal
    result_pct: Decimal | None
    days_held: int
    exit_reason: str = "other"
    rule_breaks: bool = False  # bought against the checklist or outside the plan


@dataclass(frozen=True)
class Group:
    count: int = 0
    winners: int = 0
    result_eur: Decimal = ZERO
    average_pct: Decimal | None = None


@dataclass(frozen=True)
class Stats:
    """The journal's statistics over the closed positions."""

    count: int = 0
    winners: int = 0
    win_share: Decimal | None = None
    average_gain_pct: Decimal | None = None
    average_loss_pct: Decimal | None = None
    average_days_held: Decimal | None = None
    realized_eur: Decimal = ZERO
    by_exit_reason: Mapping[str, Group] | None = None
    full_checklist: Group = Group()
    with_rule_breaks: Group = Group()
    note: str = ""  # "Too few trades to judge (3 so far)"


def _mean(values: Sequence[Decimal]) -> Decimal | None:
    return sum(values, ZERO) / len(values) if values else None


def _group(rows: Sequence[Closed]) -> Group:
    return Group(
        count=len(rows),
        winners=sum(1 for r in rows if r.result_eur > 0),
        result_eur=sum((r.result_eur for r in rows), ZERO),
        average_pct=_mean([r.result_pct for r in rows if r.result_pct is not None]),
    )


def statistics(closed: Sequence[Closed]) -> Stats:
    """Count, winners, average gain and loss, days held, realized result, a split by exit
    reason, and the full checklist against rule breaks. Under ten closed positions the note
    says how few trades these numbers rest on (luck is a known risk)."""
    if not closed:
        return Stats(by_exit_reason={})
    gains = [r.result_pct for r in closed if r.result_eur > 0 and r.result_pct is not None]
    losses = [r.result_pct for r in closed if r.result_eur <= 0 and r.result_pct is not None]
    reasons: dict[str, list[Closed]] = {}
    for r in closed:
        reasons.setdefault(r.exit_reason, []).append(r)
    winners = sum(1 for r in closed if r.result_eur > 0)
    few = len(closed) < MIN_TRADES_TO_JUDGE
    return Stats(
        count=len(closed),
        winners=winners,
        win_share=Decimal(winners) / len(closed),
        average_gain_pct=_mean(gains),
        average_loss_pct=_mean(losses),
        average_days_held=_mean([Decimal(r.days_held) for r in closed]),
        realized_eur=sum((r.result_eur for r in closed), ZERO),
        by_exit_reason={name: _group(rows) for name, rows in sorted(reasons.items())},
        full_checklist=_group([r for r in closed if not r.rule_breaks]),
        with_rule_breaks=_group([r for r in closed if r.rule_breaks]),
        note=f"Too few trades to judge ({len(closed)} so far)" if few else "",
    )
