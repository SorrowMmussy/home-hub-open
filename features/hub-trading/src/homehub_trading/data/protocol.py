"""The market data interface every provider implements, and how a symbol maps to an instrument.

A plain symbol (``NVDA``) is a US stock on IBKR's SMART router in USD. ETFs listed elsewhere
(UCITS ETFs on the LSE for sleeve A) are named in the universe file with their exchange and
currency.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol

from homehub_trading.data.bars import DailyBar, IntradayBar

SecType = Literal["STK", "ETF", "IND", "CASH"]


class DataError(Exception):
    """A provider could not deliver (no data, bad answer, not connected). Safe to show."""


@dataclass(frozen=True)
class Instrument:
    symbol: str
    exchange: str = "SMART"
    currency: str = "USD"
    sec_type: SecType = "STK"
    primary_exchange: str = ""
    name: str = ""

    @property
    def is_us(self) -> bool:
        """US-listed (per-share commission); otherwise a European listing (fixed fee)."""
        return self.exchange.upper() in US_EXCHANGES


US_EXCHANGES = frozenset({"SMART", "ARCA", "NYSE", "NASDAQ", "ISLAND", "BATS", "AMEX"})


@dataclass(frozen=True)
class ContractInfo:
    """What the provider found for a symbol (IBKR contract details, or a plain echo)."""

    symbol: str
    exchange: str
    currency: str
    sec_type: str
    con_id: int = 0
    long_name: str = ""
    primary_exchange: str = ""


class MarketData(Protocol):
    """Daily and intraday bars plus a contract lookup. Daily bars are adjusted where possible."""

    name: str

    def daily_bars(self, symbol: str, start: date, end: date) -> list[DailyBar]: ...

    def intraday_bars(self, symbol: str, minutes: int, days: int) -> list[IntradayBar]: ...

    def contract(self, symbol: str) -> ContractInfo: ...
