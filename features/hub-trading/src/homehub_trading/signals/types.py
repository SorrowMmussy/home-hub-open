"""The signal record every engine returns, and the sleeve names."""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Literal

Sleeve = Literal["A", "B", "C", "C_ALT", "OH", "D"]
# The sleeves of the JSON paper ledger and the backtests. Sleeve D (contrarian) is not one of
# them: its fills are the owner's own records in the Hub database, never a paper book.
SLEEVES: tuple[Sleeve, ...] = ("A", "B", "C", "C_ALT", "OH")
SLEEVE_NAMES: dict[Sleeve, str] = {
    "A": "A dual momentum",
    "B": "B quality",
    "C": "C breakout",
    "C_ALT": "C-alt magic formula",
    "OH": "Opportunity Hunter",
    "D": "D contrarian",
}


def parse_sleeve(value: str) -> Sleeve:
    key = value.strip().upper().replace("-", "_")
    if key in ("CALT", "C_ALT", "MAGIC"):
        return "C_ALT"
    if key in ("D", "CONTRARIAN"):
        return "D"
    if key in SLEEVES:
        return key
    raise ValueError(f"unknown sleeve {value!r}: use one of A, B, C, C_ALT, OH, D")


class Action(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    TRIM = "TRIM"
    REVIEW = "REVIEW"  # sleeve B: a -30 % drop asks the owner to look, it is not a trade


@dataclass(frozen=True)
class Signal:
    """One proposal. ``price`` is the decision close in the instrument's currency.

    ``size_eur`` is the proposed position size (BUY) or the value to sell (SELL/TRIM, an
    estimate at ``price``). ``fraction`` is the share of the position a SELL/TRIM closes.
    ``symbol`` is the instrument to trade; ``signal_symbol`` the one the rule looked at
    (sleeve A: signal SPY, trade CSPX).
    """

    sleeve: Sleeve
    symbol: str
    action: Action
    price: float
    asof: date
    valid_until: date
    stop: float | None = None
    target: float | None = None
    size_eur: float = 0.0
    reason: tuple[str, ...] = ()
    fraction: float = 1.0
    currency: str = "USD"
    signal_symbol: str = ""
    setup: str = ""
    extra: dict[str, float] = field(default_factory=dict)

    @property
    def is_entry(self) -> bool:
        return self.action == Action.BUY

    @property
    def is_exit(self) -> bool:
        return self.action in (Action.SELL, Action.TRIM)

    def stop_pct(self) -> float | None:
        """Distance from price to stop as a share of price (None without a stop)."""
        if self.stop is None or self.price <= 0:
            return None
        return max(0.0, (self.price - self.stop) / self.price)

    def as_dict(self) -> dict[str, object]:
        return {
            "sleeve": self.sleeve,
            "symbol": self.symbol,
            "action": self.action.value,
            "price": round(self.price, 4),
            "stop": None if self.stop is None else round(self.stop, 4),
            "target": None if self.target is None else round(self.target, 4),
            "size_eur": round(self.size_eur, 2),
            "reason": list(self.reason),
            "valid_until": self.valid_until.isoformat(),
            "asof": self.asof.isoformat(),
            "fraction": self.fraction,
            "currency": self.currency,
            "signal_symbol": self.signal_symbol or self.symbol,
            "setup": self.setup,
        }


@dataclass
class Position:
    """An open paper position (one per sleeve and symbol). Engines read it, the ledger owns it.

    ``stop`` only ever moves up (toward profit). ``risk_per_share`` is entry - initial stop
    (1R), 0 for sleeves without a stop. ``days_held`` counts closes since the entry fill.
    """

    sleeve: Sleeve
    symbol: str
    qty: float
    entry_price: float
    entry_day: date
    cost_eur: float
    currency: str = "USD"
    stop: float | None = None
    target: float | None = None
    risk_per_share: float = 0.0
    setup: str = ""
    trimmed: bool = False
    target_hit: bool = False
    reviewed: bool = False
    days_held: int = 0
    signal_symbol: str = ""
    last_price: float = 0.0
    fx_entry: float = 1.0  # USD per EUR at entry (1.0 for EUR instruments)
    intraday_entry: bool = False  # bought at a live quote: the entry day's bar came partly before

    def market_value(self, price: float, usd_per_eur: float) -> float:
        rate = usd_per_eur if self.currency == "USD" else 1.0
        return self.qty * price / rate

    def r_multiple(self, price: float) -> float | None:
        if self.risk_per_share <= 0:
            return None
        return (price - self.entry_price) / self.risk_per_share
