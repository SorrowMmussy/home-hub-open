"""IBKR market data through IB Gateway (``ib_async``). Market data only, read-only API.

- The connection is opened with ``readonly=True`` and ``StartupFetchNONE`` (``ib_async`` still
  reads positions at startup; nothing is changed). This module only asks for contracts, bars and
  quotes.
- Historical pacing (IBKR rules, kept with a margin): at most 50 historical requests per rolling
  10 minutes, no two identical requests (same contract, size, span, source) within 15 s. A pacing
  violation (error 162 or 420 saying "pacing") backs off 10, 20, 40, 80 s (cap 300 s), then gives
  up with :class:`PacingError`. Snapshots use market-data lines (about 100), not historical
  pacing, so they are sent in chunks of at most 80.
- Daily stock bars use ``ADJUSTED_LAST`` (split- and dividend-adjusted, needs
  ``endDateTime=""``). Adjusted history changes after every dividend, so a bar cache must
  re-check its overlap with fresh bars (the cache does that, not this module). Non-US listings
  that give no adjusted bars fall back to ``TRADES`` once. Forex uses ``MIDPOINT``.
- Volume units: depending on the API version, US stock volume may be reported in round lots of
  100 shares. ``check_contracts`` prints a sample so you can compare it with a public quote.
"""

import math
import re
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Protocol, Self, TypeVar

from ib_async import (
    IB,
    BarData,
    Contract,
    ContractDetails,
    Forex,
    Index,
    RequestError,
    StartupFetch,
    StartupFetchNONE,
    Stock,
    Ticker,
)

from homehub_trading.data.bars import DailyBar, IntradayBar, clean_bars
from homehub_trading.data.protocol import ContractInfo, DataError, Instrument
from homehub_trading.http import Clock, SystemClock

T = TypeVar("T")

PACING_CODES = frozenset({162, 420})
SNAPSHOT_CHUNK = 80
INTRADAY_MINUTES = (1, 2, 3, 5, 10, 15, 20, 30)


class PacingError(DataError):
    """IBKR kept refusing a historical request for pacing; try again in a few minutes."""


class RequestFailed(DataError):
    """IBKR answered a request with an error (no data, no permission, bad request)."""


def is_pacing_error(exc: BaseException) -> bool:
    message = str(getattr(exc, "message", "")).lower()
    return getattr(exc, "code", None) in PACING_CODES and "pacing" in message


class PacingQueue:
    """Waits until a historical request may go out, and retries it on a pacing violation.

    Single-threaded, like ``ib_async``. Every attempt counts as a request, and the identical
    request rule also applies to retries.
    """

    def __init__(
        self,
        clock: Clock | None = None,
        max_requests: int = 50,
        window: float = 600.0,
        same_key_gap: float = 15.0,
        backoff_base: float = 10.0,
        backoff_cap: float = 300.0,
        max_retries: int = 4,
    ) -> None:
        self.clock = clock or SystemClock()
        self.max_requests, self.window, self.same_key_gap = max_requests, window, same_key_gap
        self.backoff_base, self.backoff_cap = backoff_base, backoff_cap
        self.max_retries = max_retries
        self._sent: deque[float] = deque()
        self._last: dict[str, float] = {}

    def wait(self, key: str) -> None:
        """Sleep until a request with this key is allowed, then count it as sent."""
        while True:
            now = self.clock.monotonic()
            while self._sent and now - self._sent[0] >= self.window:
                self._sent.popleft()
            delay = self._sent[0] + self.window - now if len(self._sent) >= self.max_requests else 0
            if key in self._last:
                delay = max(delay, self._last[key] + self.same_key_gap - now)
            if delay <= 0:
                break
            self.clock.sleep(delay)
        self._sent.append(now)
        self._last = {k: t for k, t in self._last.items() if now - t < self.same_key_gap}
        self._last[key] = now

    def run(self, key: str, fn: Callable[[], T]) -> T:
        for attempt in range(self.max_retries + 1):
            self.wait(key)
            try:
                return fn()
            except Exception as exc:
                if not is_pacing_error(exc):
                    raise
                if attempt == self.max_retries:
                    raise PacingError(
                        f"IBKR pacing violation, gave up after {self.max_retries} retries: {key}"
                    ) from exc
                self.clock.sleep(min(self.backoff_cap, self.backoff_base * 2**attempt))
        raise AssertionError("unreachable")


class IBLike(Protocol):
    """The read-only part of ``ib_async.IB`` this module uses (tests pass a fake)."""

    RaiseRequestErrors: bool

    def connect(
        self,
        host: str,
        port: int,
        *,
        clientId: int,
        readonly: bool,
        timeout: float,
        fetchFields: StartupFetch,
    ) -> object: ...

    def disconnect(self) -> object: ...

    def isConnected(self) -> bool: ...

    def qualifyContracts(self, *contracts: Contract) -> Sequence[Contract | None]: ...

    def reqContractDetails(self, contract: Contract) -> Sequence[ContractDetails]: ...

    def reqHistoricalData(
        self,
        contract: Contract,
        endDateTime: str,
        durationStr: str,
        barSizeSetting: str,
        whatToShow: str,
        useRTH: bool,
        formatDate: int = ...,
    ) -> Sequence[BarData]: ...

    def reqTickers(self, *contracts: Contract) -> Sequence[Ticker]: ...


@dataclass(frozen=True)
class Quote:
    """A market-data snapshot. Missing fields are None (IBKR sends NaN or -1)."""

    symbol: str
    last: float | None
    open: float | None
    high: float | None
    low: float | None
    prev_close: float | None
    volume: float | None
    time: datetime | None


def duration_for(start: date, today: date) -> str:
    """IBKR ``durationStr`` from today back to ``start``: "N D" up to a year, else "N Y"."""
    days = max((today - start).days + 1, 1)
    return f"{days} D" if days <= 365 else f"{math.ceil(days / 365)} Y"


def _num(value: float | None) -> float | None:
    if value is None or not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _utc(value: date | datetime) -> datetime:
    if not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def to_daily(rows: Iterable[BarData], start: date, end: date) -> list[DailyBar]:
    """IBKR bars to daily bars in ``start..end``; bars with bad prices are dropped."""
    out: list[DailyBar] = []
    for b in rows:
        day = b.date.date() if isinstance(b.date, datetime) else b.date
        if not start <= day <= end:
            continue
        try:  # IBKR sends -1 for missing values (and volume -1 for MIDPOINT bars)
            out.append(DailyBar(day, b.open, b.high, b.low, b.close, max(b.volume, 0.0)))
        except ValueError:
            continue
    return clean_bars(out)


def to_intraday(rows: Iterable[BarData]) -> list[IntradayBar]:
    return [
        IntradayBar(_utc(b.date), b.open, b.high, b.low, b.close, max(b.volume, 0.0))
        for b in rows
        if min(b.open, b.high, b.low, b.close) > 0
    ]


class IBKRProvider:
    """:class:`~homehub_trading.data.protocol.MarketData` from IB Gateway (paper login)."""

    name = "ibkr"

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 4002,
        client_id: int = 17,
        instruments: Mapping[str, Instrument] | None = None,
        ib_factory: Callable[[], IBLike] | None = None,
        clock: Clock | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.host, self.port, self.client_id, self.timeout = host, port, client_id, timeout
        self.instruments: dict[str, Instrument] = dict(instruments or {})
        self.pacing = PacingQueue(clock)
        self._factory: Callable[[], IBLike] = ib_factory or IB
        self._ib: IBLike | None = None
        self._qualified: dict[Instrument, Contract] = {}
        self._daily_source: dict[Instrument, str] = {}  # remembers the TRADES fallback

    # -- connection ------------------------------------------------------------------------

    def _client(self) -> IBLike:
        if self._ib is not None and self._ib.isConnected():
            return self._ib
        self.close()
        ib = self._factory()
        ib.RaiseRequestErrors = True  # request errors raise RequestError instead of empty data
        try:
            ib.connect(
                self.host,
                self.port,
                clientId=self.client_id,
                readonly=True,
                timeout=self.timeout,
                fetchFields=StartupFetchNONE,
            )
        except Exception as exc:
            raise DataError(
                f"IB Gateway not reachable at {self.host}:{self.port}. Is it running and logged"
                f" in to the paper account? ({type(exc).__name__})"
            ) from exc
        self._ib = ib
        return ib

    def close(self) -> None:
        if self._ib is not None:
            self._ib.disconnect()
            self._ib = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- contracts -------------------------------------------------------------------------

    def instrument(self, symbol: str) -> Instrument:
        return self.instruments.get(symbol) or Instrument(symbol)

    @staticmethod
    def build(inst: Instrument) -> Contract:
        """An unqualified ``ib_async`` contract for an instrument."""
        if inst.sec_type == "CASH":
            pair = re.sub(r"[^A-Z]", "", inst.symbol.upper())
            if len(pair) != 6:
                raise DataError(f"not a currency pair: {inst.symbol} (use e.g. EURUSD)")
            return Forex(pair)
        if inst.sec_type == "IND":
            return Index(inst.symbol, inst.exchange, inst.currency)
        symbol = inst.symbol.replace(".", " ") if inst.is_us else inst.symbol  # BRK.B -> BRK B
        return Stock(symbol, inst.exchange, inst.currency, primaryExchange=inst.primary_exchange)

    def _qualify(self, inst: Instrument) -> Contract:
        if inst in self._qualified:
            return self._qualified[inst]
        contract = self.build(inst)
        try:
            found = self._client().qualifyContracts(contract)
        except RequestError as exc:
            raise DataError(f"IBKR has no contract for {inst.symbol}: {exc.message}") from exc
        qualified = found[0] if found else None
        if qualified is None or not qualified.conId:
            raise DataError(
                f"IBKR could not resolve {inst.symbol} (unknown or ambiguous: set exchange,"
                " currency or primary_exchange in the universe)"
            )
        self._qualified[inst] = qualified
        return qualified

    def contract(self, symbol: str) -> ContractInfo:
        inst = self.instrument(symbol)
        try:
            details = self._client().reqContractDetails(self.build(inst))
        except RequestError as exc:
            raise DataError(f"IBKR has no contract for {symbol}: {exc.message}") from exc
        matches = [d for d in details if d.contract is not None]
        if inst.primary_exchange:  # prefer the listing the universe names
            wanted = inst.primary_exchange.upper()
            preferred = [d for d in matches if d.contract and d.contract.primaryExchange == wanted]
            matches = preferred or matches
        if not matches or (c := matches[0].contract) is None:
            raise DataError(f"IBKR has no contract for {symbol}")
        return ContractInfo(
            symbol=symbol,
            exchange=c.exchange,
            currency=c.currency,
            sec_type=c.secType,
            con_id=c.conId,
            long_name=matches[0].longName,
            primary_exchange=c.primaryExchange,
        )

    # -- bars ------------------------------------------------------------------------------

    def _history(
        self, inst: Instrument, duration: str, size: str, what: str, fmt: int
    ) -> Sequence[BarData]:
        contract = self._qualify(inst)
        ib = self._client()
        key = f"{contract.conId}|{duration}|{size}|{what}"
        try:
            return self.pacing.run(
                key,
                lambda: ib.reqHistoricalData(
                    contract,
                    endDateTime="",
                    durationStr=duration,
                    barSizeSetting=size,
                    whatToShow=what,
                    useRTH=True,
                    formatDate=fmt,
                ),
            )
        except RequestError as exc:
            raise RequestFailed(
                f"IBKR error {exc.code} for {inst.symbol} ({what}): {exc.message}"
            ) from exc

    def _daily(self, inst: Instrument, start: date, end: date) -> list[DailyBar]:
        duration = duration_for(start, date.today())
        if inst.sec_type == "CASH":
            what = "MIDPOINT"
        else:
            what = self._daily_source.get(inst, "ADJUSTED_LAST")
        can_fall_back = what == "ADJUSTED_LAST" and not inst.is_us
        try:
            rows = self._history(inst, duration, "1 day", what, 1)
        except RequestFailed:
            if not can_fall_back:
                raise
            rows = []
        if not rows and can_fall_back:
            self._daily_source[inst] = "TRADES"
            rows = self._history(inst, duration, "1 day", "TRADES", 1)
        bars = to_daily(rows, start, end)
        if not bars:
            raise DataError(f"no daily bars for {inst.symbol} from {start} to {end}")
        return bars

    def daily_bars(self, symbol: str, start: date, end: date) -> list[DailyBar]:
        return self._daily(self.instrument(symbol), start, end)

    def eurusd_daily(self, start: date, end: date) -> list[DailyBar]:
        """Daily EUR/USD midpoints; ``close`` is USD per EUR."""
        return self._daily(Instrument("EURUSD", "IDEALPRO", "USD", "CASH"), start, end)

    def intraday_bars(self, symbol: str, minutes: int, days: int) -> list[IntradayBar]:
        if minutes not in INTRADAY_MINUTES or days < 1:
            raise ValueError(f"IBKR intraday bars: minutes in {INTRADAY_MINUTES}, days >= 1")
        inst = self.instrument(symbol)
        size = "1 min" if minutes == 1 else f"{minutes} mins"
        what = "MIDPOINT" if inst.sec_type == "CASH" else "TRADES"
        bars = to_intraday(self._history(inst, f"{days} D", size, what, 2))
        if not bars:
            raise DataError(f"no intraday bars for {symbol}")
        return bars

    # -- quotes ----------------------------------------------------------------------------

    def snapshot(self, symbols: Iterable[str]) -> dict[str, Quote]:
        """One snapshot quote per symbol (needs market-data permissions for live prices)."""
        wanted, out = list(symbols), dict[str, Quote]()
        for i in range(0, len(wanted), SNAPSHOT_CHUNK):
            chunk = wanted[i : i + SNAPSHOT_CHUNK]
            contracts = [self._qualify(self.instrument(s)) for s in chunk]
            try:
                tickers = self._client().reqTickers(*contracts)
            except RequestError as exc:
                raise DataError(f"IBKR snapshot failed: {exc.message}") from exc
            for symbol, t in zip(chunk, tickers, strict=True):
                out[symbol] = Quote(
                    symbol=symbol,
                    last=_num(t.last) or _num(t.marketPrice()) or _num(t.close),
                    open=_num(t.open),
                    high=_num(t.high),
                    low=_num(t.low),
                    prev_close=_num(t.close),
                    volume=_num(t.volume),
                    time=_utc(t.time) if t.time else None,
                )
        return out


def check_contracts(
    provider: IBKRProvider,
    instruments: Mapping[str, Instrument] | Iterable[str],
    volume_sample: bool = True,
) -> list[tuple[str, str]]:
    """``(symbol, "OK conId=... name=... exchange/currency")`` or ``(symbol, "MISSING: why")``.

    Instruments given as a mapping are added to the provider's map first. With
    ``volume_sample`` the last line shows one US stock's latest daily volume (lots or shares?).
    """
    if isinstance(instruments, Mapping):
        provider.instruments.update(instruments)
    rows: list[tuple[str, str]] = []
    sample: str | None = None
    for symbol in instruments:
        try:
            info = provider.contract(symbol)
        except DataError as exc:
            rows.append((symbol, f"MISSING: {exc}"))
            continue
        where = info.primary_exchange or info.exchange
        rows.append(
            (symbol, f"OK conId={info.con_id} name={info.long_name} {where}/{info.currency}")
        )
        inst = provider.instrument(symbol)
        if sample is None and inst.is_us and inst.sec_type in ("STK", "ETF"):
            sample = symbol
    if volume_sample and sample is not None:
        today = date.today()
        try:
            last = provider.daily_bars(sample, today - timedelta(days=10), today)[-1]
            text = (
                f"{sample} {last.day}: {last.volume:,.0f} (compare with a public quote;"
                " 100x smaller means round lots)"
            )
        except DataError as exc:
            text = f"sample failed: {exc}"
        rows.append(("volume", text))
    return rows
