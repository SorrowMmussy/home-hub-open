"""The paper ledger: sleeves as sub-accounts, pending orders, fills, positions and equity.

Paper only: an "order" here is a line in a JSON file, nothing is sent anywhere.

A day runs in three steps, the same in the live run and in the backtests:

1. :meth:`Ledger.open_session`: pending orders fill at the day's open plus slippage and costs
   (sells first, so a switch can use the money). A buy whose open is already at or below its
   stop is cancelled; expired orders are dropped.
2. :meth:`Ledger.intraday`: resting stops (sleeves C and OH) fill when the low reaches them, at
   the stop or at the open if it gapped through; OH's 2R target sells half when the high reaches
   it. If both are touched in one bar, the stop counts first unless the open was already above
   the target (we cannot see the order inside a daily bar, so we assume the worse case).
3. :meth:`Ledger.close_session`: mark to market, count the days held, update each sleeve's peak
   and the drawdown kill switch, remember the day's and the week's starting equity.

Each sleeve starts with its budget as cash and only ever uses its own cash (sleeve A may borrow
up to its leverage setting; borrowed money pays ``margin_rate`` a year).
"""

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from homehub_trading.costs import commission_eur, fill_price
from homehub_trading.data.bars import DailyBar
from homehub_trading.data.protocol import Instrument
from homehub_trading.risk import AccountRisk, SleeveRisk
from homehub_trading.settings import CostModel
from homehub_trading.signals.types import Action, Position, Signal, Sleeve

KEEP_EVENTS = 2000
KEEP_BLOCKED = 2000


@dataclass
class Order:
    id: str
    sleeve: Sleeve
    symbol: str
    action: str  # BUY, SELL, TRIM
    created: date
    valid_until: date
    size_eur: float = 0.0
    fraction: float = 1.0
    stop: float | None = None
    target: float | None = None
    target_r: float | None = None  # resting target in R (OH), re-anchored to the fill price
    setup: str = ""
    signal_symbol: str = ""
    reason: str = ""
    price: float = 0.0  # reference price when decided
    max_risk_eur: float = 0.0  # stop sleeves: risk the risk layer allowed (caps the fill)


@dataclass
class Trade:
    day: date
    sleeve: Sleeve
    symbol: str
    action: str  # BUY, SELL, TRIM, STOP, TARGET
    qty: float
    price: float
    fee_eur: float
    value_eur: float
    pnl_eur: float | None = None
    r: float | None = None
    reason: str = ""
    setup: str = ""


@dataclass
class Event:
    """Something the owner should hear about after the fact (fills, stops, risk pauses)."""

    day: date
    kind: str  # fill, stop, target, cancel, risk
    sleeve: Sleeve
    symbol: str = ""
    text: str = ""
    data: dict[str, float] = field(default_factory=dict)


@dataclass
class SleeveBook:
    sleeve: Sleeve
    budget_eur: float
    cash_eur: float
    peak_eur: float
    paused: bool = False
    paused_reason: str = ""
    paused_since: date | None = None
    realized_eur: float = 0.0
    fees_eur: float = 0.0
    positions: dict[str, Position] = field(default_factory=dict)
    equity_eur: float = 0.0
    halts: int = 0


class Ledger:
    def __init__(
        self,
        budgets: Mapping[Sleeve, float],
        costs: CostModel,
        instrument: Callable[[str], Instrument] = Instrument,
        kill_drawdown: float | Mapping[Sleeve, float] = 0.10,
        a_leverage: float = 1.0,
        fractional_us: bool = True,
        margin_rate: float = 0.06,
        fractional_all: bool = False,
    ) -> None:
        self.costs = costs
        self.instrument = instrument
        self.kill_drawdown = kill_drawdown  # one threshold, or one per sleeve
        self.a_leverage = a_leverage
        self.fractional_us = fractional_us
        self.fractional_all = fractional_all  # index proxies in backtests have no share size
        self.margin_rate = margin_rate
        self.books: dict[Sleeve, SleeveBook] = {
            s: SleeveBook(s, b, b, b, equity_eur=b) for s, b in budgets.items() if b > 0
        }
        self.pending: list[Order] = []
        self.trades: list[Trade] = []
        self.events: list[Event] = []
        self.blocked: list[dict[str, Any]] = []
        self.equity: list[dict[str, Any]] = []  # one row per close
        self.last_day: date | None = None
        self.last_equity = self.total_equity()
        self.day_start_eur = self.last_equity
        self.week_start_eur = self.last_equity
        self._seq = 0
        self._fx = 1.0  # USD per EUR of the last valuation

    # ------------------------------------------------------------------ state

    def total_equity(self) -> float:
        return sum(b.equity_eur for b in self.books.values())

    def held(self, sleeve: Sleeve) -> dict[str, Position]:
        book = self.books.get(sleeve)
        return book.positions if book else {}

    def account_risk(self, day: date, replacing: tuple[Sleeve, str] | None = None) -> AccountRisk:
        """Risk view now. ``replacing``: a (sleeve, symbol) whose pending order the proposal
        would replace (a re-run on the same day), so it is not counted against itself."""
        sleeves: dict[Sleeve, SleeveRisk] = {}
        pending = [o for o in self.pending if (o.sleeve, o.symbol) != replacing]
        for s, b in self.books.items():
            sells = [o for o in pending if o.sleeve == s and o.action in ("SELL", "TRIM")]
            buys = [o for o in pending if o.sleeve == s and o.action == "BUY"]
            release = 0.0
            for o in sells:
                pos = b.positions.get(o.symbol)
                if pos is not None:
                    release += o.fraction * pos.market_value(pos.last_price, self._fx)
            sleeves[s] = SleeveRisk(
                equity_eur=b.equity_eur,
                cash_eur=b.cash_eur,
                peak_eur=b.peak_eur,
                paused=b.paused,
                paused_reason=b.paused_reason,
                positions=dict(b.positions),
                pending_release_eur=release,
                pending_buys=len(buys),
                pending_buy_eur=sum(o.size_eur for o in buys),
                pending_sells=sum(1 for o in sells if o.fraction >= 0.999),
            )
        return AccountRisk(
            day, self.total_equity(), self.day_start_eur, self.week_start_eur, sleeves
        )

    # ----------------------------------------------------------------- orders

    def submit(self, sig: Signal, size_eur: float, max_risk_eur: float = 0.0) -> Order:
        self._seq += 1
        target_r = None
        if sig.sleeve == "OH" and sig.target and sig.stop and sig.price > sig.stop:
            target_r = (sig.target - sig.price) / (sig.price - sig.stop)
        action = "BUY" if sig.action == Action.BUY else sig.action.value
        order = Order(
            id=f"{sig.asof.isoformat()}-{self._seq}",
            sleeve=sig.sleeve,
            symbol=sig.symbol,
            action=action,
            created=sig.asof,
            valid_until=sig.valid_until,
            size_eur=size_eur,
            fraction=sig.fraction if sig.action == Action.TRIM else 1.0,
            stop=sig.stop if sig.action == Action.BUY else None,
            target=sig.target,
            target_r=target_r,
            setup=sig.setup,
            signal_symbol=sig.signal_symbol or sig.symbol,
            reason="; ".join(sig.reason),
            price=sig.price,
            max_risk_eur=max_risk_eur,
        )
        # a newer order for the same sleeve and symbol replaces an older pending one
        self.pending = [
            o for o in self.pending if not (o.sleeve == sig.sleeve and o.symbol == sig.symbol)
        ]
        self.pending.append(order)
        return order

    def apply_hold(self, sig: Signal) -> bool:
        """A HOLD with a stop raises the stop (never lowers it). True if it changed."""
        pos = self.held(sig.sleeve).get(sig.symbol)
        if pos is None or sig.stop is None or (pos.stop is not None and sig.stop <= pos.stop):
            return False
        pos.stop = sig.stop
        return True

    def mark_reviewed(self, sleeve: Sleeve, symbol: str) -> None:
        pos = self.held(sleeve).get(symbol)
        if pos is not None:
            pos.reviewed = True

    def block(self, sig: Signal, rule: str, reason: str) -> None:
        self.blocked.append(
            {
                "day": sig.asof.isoformat(),
                "sleeve": sig.sleeve,
                "symbol": sig.symbol,
                "action": sig.action.value,
                "rule": rule,
                "reason": reason,
            }
        )
        del self.blocked[:-KEEP_BLOCKED]

    # ----------------------------------------------------------------- fills

    def _rate(self, inst: Instrument, fx: float) -> float:
        return fx if inst.currency == "USD" else 1.0

    def fractional(self, inst: Instrument) -> bool:
        """US stocks: fractional shares (IBKR offers them); ETFs: whole shares."""
        return self.fractional_all or (inst.is_us and inst.sec_type == "STK" and self.fractional_us)

    @property
    def fx(self) -> float:
        """USD per EUR of the last valuation."""
        return self._fx

    def _qty(self, inst: Instrument, value_eur: float, px: float, fx: float) -> float:
        qty = value_eur * self._rate(inst, fx) / px
        if not self.fractional(inst):
            qty = math.floor(qty + 1e-9)
        return max(qty, 0.0)

    def _event(
        self, day: date, kind: str, sleeve: Sleeve, symbol: str, text: str, **data: float
    ) -> None:
        self.events.append(Event(day, kind, sleeve, symbol, text, data))
        del self.events[:-KEEP_EVENTS]

    def _sell(
        self,
        day: date,
        book: SleeveBook,
        pos: Position,
        fraction: float,
        px_ref: float,
        action: str,
        reason: str,
        fx: float,
    ) -> Trade:
        inst = self.instrument(pos.symbol)
        qty = pos.qty if fraction >= 0.999 else pos.qty * fraction
        if not self.fractional(inst) and qty < pos.qty:
            qty = max(1.0, math.floor(qty))
        px = fill_price(px_ref, buy=False, costs=self.costs)
        rate = self._rate(inst, fx)
        fee = commission_eur(inst, qty, px, self.costs, fx)
        proceeds = qty * px / rate - fee
        basis = pos.cost_eur * qty / pos.qty
        pnl = proceeds - basis
        r = (px - pos.entry_price) / pos.risk_per_share if pos.risk_per_share > 0 else None
        book.cash_eur += proceeds
        book.realized_eur += pnl
        book.fees_eur += fee
        pos.cost_eur -= basis
        pos.qty -= qty
        if pos.qty <= 1e-9:
            book.positions.pop(pos.symbol, None)
        trade = Trade(
            day,
            book.sleeve,
            pos.symbol,
            action,
            qty,
            px,
            fee,
            qty * px / rate,
            pnl,
            r,
            reason,
            pos.setup,
        )
        self.trades.append(trade)
        return trade

    def open_session(self, day: date, bars: Mapping[str, DailyBar], fx: float) -> None:
        self._fx = fx
        keep: list[Order] = []
        orders = sorted(self.pending, key=lambda o: (o.action == "BUY", o.id))
        for o in orders:
            book = self.books.get(o.sleeve)
            bar = bars.get(o.symbol)
            if book is None:
                continue
            if day > o.valid_until:
                self._event(day, "cancel", o.sleeve, o.symbol, f"{o.action} expired unfilled")
                continue
            if bar is None or o.created >= day:
                # no bar today (halt, holiday abroad), or decided today (intraday): an order
                # never fills at an open that came before the decision
                keep.append(o)
                continue
            if o.action in ("SELL", "TRIM"):
                pos = book.positions.get(o.symbol)
                if pos is None:
                    continue
                t = self._sell(day, book, pos, o.fraction, bar.open, o.action, o.reason, fx)
                if o.action == "TRIM":
                    pos.trimmed = True
                self._event(
                    day,
                    "fill",
                    o.sleeve,
                    o.symbol,
                    o.action,
                    price=t.price,
                    pnl=t.pnl_eur or 0.0,
                    r=t.r if t.r is not None else math.nan,
                )
                continue
            self._buy(day, book, o, bar, fx)
        self.pending = keep

    def _buy(self, day: date, book: SleeveBook, o: Order, bar: DailyBar, fx: float) -> None:
        if o.symbol in book.positions:
            return
        if o.stop is not None and bar.open <= o.stop:
            self._event(day, "cancel", o.sleeve, o.symbol, "opened at or below the stop")
            return
        inst = self.instrument(o.symbol)
        px = fill_price(bar.open, buy=True, costs=self.costs)
        lev = self.a_leverage if o.sleeve == "A" else 1.0
        room = book.cash_eur + (lev - 1.0) * book.equity_eur
        if room < 0.5 * o.size_eur:
            self._event(day, "cancel", o.sleeve, o.symbol, "not enough sleeve cash at the open")
            return
        value = min(o.size_eur, room)
        rate = self._rate(inst, fx)
        if o.stop is not None and o.max_risk_eur > 0 and px > o.stop:
            # a gap up widens the stop distance: keep the risk the risk layer allowed
            value = min(value, o.max_risk_eur * px / (px - o.stop))
        qty = self._qty(inst, value, px, fx)
        fee = commission_eur(inst, qty, px, self.costs, fx)
        while qty > 0 and qty * px / rate + fee > room + 1e-6:
            qty = self._qty(inst, (room - fee) * 0.999, px, fx)
            fee = commission_eur(inst, qty, px, self.costs, fx)
        if qty <= 0:
            self._event(day, "cancel", o.sleeve, o.symbol, "size below one share")
            return
        cost = qty * px / rate + fee
        book.cash_eur -= cost
        book.fees_eur += fee
        risk_ps = px - o.stop if o.stop is not None else 0.0
        target = o.target
        if o.target_r is not None and o.stop is not None:
            target = px + o.target_r * (px - o.stop)
        book.positions[o.symbol] = Position(
            sleeve=o.sleeve,
            symbol=o.symbol,
            qty=qty,
            entry_price=px,
            entry_day=day,
            cost_eur=cost,
            currency=inst.currency,
            stop=o.stop,
            target=target,
            risk_per_share=risk_ps,
            setup=o.setup,
            signal_symbol=o.signal_symbol,
            last_price=bar.open,
            fx_entry=fx,
        )
        self.trades.append(
            Trade(
                day,
                o.sleeve,
                o.symbol,
                "BUY",
                qty,
                px,
                fee,
                cost - fee,
                reason=o.reason,
                setup=o.setup,
            )
        )
        self._event(day, "fill", o.sleeve, o.symbol, "BUY", price=px, size=cost)

    def fill_quote(self, day: date, symbol: str, price: float, fx: float) -> bool:
        """Fill today's pending intraday BUY for ``symbol`` at a live quote (the next bar)."""
        for o in list(self.pending):
            if o.symbol == symbol and o.action == "BUY" and o.created == day:
                book = self.books.get(o.sleeve)
                self.pending.remove(o)
                if book is not None:
                    self._fx = fx
                    self._buy(day, book, o, DailyBar(day, price, price, price, price), fx)
                    pos = book.positions.get(symbol)
                    if pos is not None:
                        pos.intraday_entry = True
                    return pos is not None
        return False

    def intraday(self, day: date, bars: Mapping[str, DailyBar], fx: float) -> None:
        for book in self.books.values():
            for sym, pos in list(book.positions.items()):
                bar = bars.get(sym)
                if bar is None or (pos.intraday_entry and pos.entry_day == day):
                    # bought at a live quote today: the day's open and low came partly before
                    # the entry, so the stop and target only count from the next session
                    continue
                hit_target = (
                    pos.sleeve == "OH"
                    and pos.target is not None
                    and not pos.target_hit
                    and bar.high >= pos.target
                )
                hit_stop = pos.stop is not None and bar.low <= pos.stop
                target = pos.target or 0.0
                if hit_target and (not hit_stop or bar.open >= target):
                    t = self._sell(
                        day,
                        book,
                        pos,
                        0.5,
                        max(bar.open, target),
                        "TARGET",
                        "2R target: half sold",
                        fx,
                    )
                    pos.target_hit = True
                    self._event(
                        day,
                        "target",
                        pos.sleeve,
                        sym,
                        "2R target hit, half sold",
                        price=t.price,
                        pnl=t.pnl_eur or 0.0,
                    )
                if hit_stop and sym in book.positions and pos.stop is not None:
                    ref = min(bar.open, pos.stop)
                    t = self._sell(day, book, pos, 1.0, ref, "STOP", "stop hit", fx)
                    self._event(
                        day,
                        "stop",
                        pos.sleeve,
                        sym,
                        "stop hit",
                        price=t.price,
                        pnl=t.pnl_eur or 0.0,
                        r=t.r if t.r is not None else math.nan,
                    )

    def close_session(self, day: date, closes: Mapping[str, float], fx: float) -> None:
        self._fx = fx
        for book in self.books.values():
            if book.cash_eur < 0:  # sleeve A on margin
                book.cash_eur -= -book.cash_eur * self.margin_rate / 252
            value = 0.0
            for sym, pos in book.positions.items():
                if sym in closes:  # a session for this symbol: one more day held
                    pos.last_price = closes[sym]
                    pos.days_held += 1
                value += pos.market_value(pos.last_price, fx)
            book.equity_eur = book.cash_eur + value
            book.peak_eur = max(book.peak_eur, book.equity_eur)
            dd = 1 - book.equity_eur / book.peak_eur if book.peak_eur > 0 else 0.0
            kill = (
                self.kill_drawdown.get(book.sleeve, 0.10)
                if isinstance(self.kill_drawdown, Mapping)
                else self.kill_drawdown
            )
            if not book.paused and dd >= kill:
                book.paused = True
                book.paused_since = day
                book.halts += 1
                book.paused_reason = (
                    f"drawdown {dd * 100:.0f}% from peak: no new buys until `risk reset "
                    f"{book.sleeve}`"
                )
                self._event(day, "risk", book.sleeve, "", book.paused_reason, drawdown=dd)
        total = self.total_equity()
        if self.last_day is not None and day.isocalendar()[:2] != self.last_day.isocalendar()[:2]:
            self.week_start_eur = self.last_equity
        self.day_start_eur = self.last_equity
        self.last_equity = total
        self.last_day = day
        row: dict[str, Any] = {"day": day.isoformat(), "total": round(total, 2)}
        for s, b in self.books.items():
            row[s] = round(b.equity_eur, 2)
        self.equity.append(row)

    def reset(self, sleeve: Sleeve) -> bool:
        """Owner's reset after a kill-switch pause: buys allowed again, peak = equity now."""
        book = self.books.get(sleeve)
        if book is None or not book.paused:
            return False
        book.paused, book.paused_reason, book.paused_since = False, "", None
        book.peak_eur = book.equity_eur
        return True

    # ------------------------------------------------------------ persistence

    def to_json(self) -> dict[str, Any]:
        def enc(obj: Any) -> Any:
            return asdict(obj)

        return {
            "version": 1,
            "books": {
                s: {
                    **{k: v for k, v in asdict(b).items() if k != "positions"},
                    "positions": {k: enc(p) for k, p in b.positions.items()},
                }
                for s, b in self.books.items()
            },
            "pending": [enc(o) for o in self.pending],
            "trades": [enc(t) for t in self.trades],
            "events": [enc(e) for e in self.events],
            "blocked": self.blocked,
            "equity": self.equity,
            "last_day": self.last_day,
            "last_equity": self.last_equity,
            "day_start_eur": self.day_start_eur,
            "week_start_eur": self.week_start_eur,
            "seq": self._seq,
            "fx": self._fx,
        }

    def load_json(self, data: Mapping[str, Any]) -> None:
        def d(v: Any) -> date | None:
            return date.fromisoformat(v) if isinstance(v, str) else None

        for s, raw in data.get("books", {}).items():
            positions = {}
            for sym, p in raw.get("positions", {}).items():
                p = dict(p)
                p["entry_day"] = d(p["entry_day"])
                positions[sym] = Position(**p)
            fields = {k: v for k, v in raw.items() if k != "positions"}
            fields["paused_since"] = d(fields.get("paused_since"))
            self.books[s] = SleeveBook(**fields, positions=positions)
        self.pending = [
            Order(**{**o, "created": d(o["created"]), "valid_until": d(o["valid_until"])})
            for o in data.get("pending", [])
        ]
        self.trades = [Trade(**{**t, "day": d(t["day"])}) for t in data.get("trades", [])]
        self.events = [Event(**{**e, "day": d(e["day"])}) for e in data.get("events", [])]
        self.blocked = list(data.get("blocked", []))
        self.equity = list(data.get("equity", []))
        self.last_day = d(data.get("last_day"))
        self.last_equity = float(data.get("last_equity", self.total_equity()))
        self.day_start_eur = float(data.get("day_start_eur", self.last_equity))
        self.week_start_eur = float(data.get("week_start_eur", self.last_equity))
        self._seq = int(data.get("seq", 0))
        self._fx = float(data.get("fx", self._fx))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_json(), default=str, indent=1), encoding="utf-8")
        tmp.replace(path)
