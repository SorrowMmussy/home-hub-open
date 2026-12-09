"""IBKR provider and pacing queue against a fake IB (no network, no Gateway). Data is synthetic."""

import math
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from ib_async import (
    BarData,
    Contract,
    ContractDetails,
    RequestError,
    StartupFetch,
    StartupFetchNONE,
    Stock,
    Ticker,
)

from homehub_trading.data import ibkr
from homehub_trading.data.ibkr import (
    IBKRProvider,
    PacingError,
    PacingQueue,
    check_contracts,
    duration_for,
)
from homehub_trading.data.protocol import DataError, Instrument
from tests.helpers import FakeClock

Answer = list[BarData] | Exception
PACING = "Historical Market Data Service error message:Historical data request pacing violation"
NO_DATA = "Historical Market Data Service error message:HMDS query returned no data"


def bar(day: date | datetime, close: float = 100.0, volume: float = 1000.0) -> BarData:
    return BarData(date=day, open=close, high=close + 1, low=close - 1, close=close, volume=volume)


def ticker(**fields: object) -> Ticker:
    """``Ticker.__post_init__`` resets prices to unset (NaN), so fields are set afterwards."""
    t = Ticker()
    for name, value in fields.items():
        setattr(t, name, value)
    return t


class FakeIB:
    """Just enough of ``ib_async.IB``. History answers are queued per (symbol, whatToShow)."""

    def __init__(self, fail_connect: bool = False) -> None:
        self.RaiseRequestErrors = False
        self.fail_connect = fail_connect
        self.connected = False
        self.connects: list[dict[str, object]] = []
        self.disconnects = 0
        self.qualified: list[str] = []
        self.unknown: set[str] = set()
        self.answers: dict[tuple[str, str], list[Answer]] = {}
        self.calls: list[dict[str, object]] = []
        self.details: dict[str, list[ContractDetails] | Exception] = {}
        self.tickers: dict[str, Ticker] = {}
        self.ticker_batches: list[int] = []

    def connect(
        self,
        host: str,
        port: int,
        *,
        clientId: int,
        readonly: bool,
        timeout: float,
        fetchFields: StartupFetch,
    ) -> None:
        self.connects.append(
            {
                "host": host,
                "port": port,
                "clientId": clientId,
                "readonly": readonly,
                "timeout": timeout,
                "fetchFields": fetchFields,
            }
        )
        if self.fail_connect:
            raise ConnectionRefusedError(111, "Connect call failed")
        self.connected = True

    def disconnect(self) -> None:
        self.disconnects += 1
        self.connected = False

    def isConnected(self) -> bool:
        return self.connected

    def qualifyContracts(self, *contracts: Contract) -> list[Contract | None]:
        out: list[Contract | None] = []
        for c in contracts:
            self.qualified.append(c.symbol)
            if c.symbol in self.unknown:
                out.append(None)
                continue
            c.conId = 1000 + len(self.qualified)
            out.append(c)
        return out

    def reqContractDetails(self, contract: Contract) -> list[ContractDetails]:
        found = self.details.get(contract.symbol, [])
        if isinstance(found, Exception):
            raise found
        return found

    def answer(self, symbol: str, what: str, *answers: Answer) -> None:
        self.answers[(symbol, what)] = list(answers)

    def reqHistoricalData(
        self,
        contract: Contract,
        endDateTime: str,
        durationStr: str,
        barSizeSetting: str,
        whatToShow: str,
        useRTH: bool,
        formatDate: int = 1,
    ) -> list[BarData]:
        self.calls.append(
            {
                "symbol": contract.symbol,
                "secType": contract.secType,
                "currency": contract.currency,
                "endDateTime": endDateTime,
                "durationStr": durationStr,
                "barSizeSetting": barSizeSetting,
                "whatToShow": whatToShow,
                "useRTH": useRTH,
                "formatDate": formatDate,
            }
        )
        queue = self.answers.get((contract.symbol, whatToShow), [[]])
        got = queue[0] if len(queue) == 1 else queue.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    def reqTickers(self, *contracts: Contract) -> list[Ticker]:
        self.ticker_batches.append(len(contracts))
        return [self.tickers.get(c.symbol, Ticker(contract=c)) for c in contracts]

    def whats(self) -> list[object]:
        return [c["whatToShow"] for c in self.calls]


def make(
    fake: FakeIB | None = None, clock: FakeClock | None = None, **kwargs: object
) -> tuple[IBKRProvider, FakeIB, FakeClock]:
    fake, clock = fake or FakeIB(), clock or FakeClock()
    provider = IBKRProvider(ib_factory=lambda: fake, clock=clock, **kwargs)  # type: ignore[arg-type]
    return provider, fake, clock


NOV = [date(2026, 11, d) for d in (2, 3, 4, 5, 6, 9)]


# -- connection ------------------------------------------------------------------------------


def test_connects_lazily_read_only_with_configured_address() -> None:
    provider, fake, _ = make(host="10.0.0.5", port=4001, client_id=23)
    assert fake.connects == []
    fake.answer("NVDA", "ADJUSTED_LAST", [bar(d) for d in NOV])
    provider.daily_bars("NVDA", NOV[0], NOV[-1])
    provider.daily_bars("NVDA", NOV[1], NOV[-1])
    assert fake.connects == [
        {
            "host": "10.0.0.5",
            "port": 4001,
            "clientId": 23,
            "readonly": True,
            "timeout": 20.0,
            "fetchFields": StartupFetchNONE,
        }
    ]
    assert fake.RaiseRequestErrors is True
    assert fake.qualified == ["NVDA"]  # qualified once, conId cached


def test_context_manager_disconnects() -> None:
    provider, fake, _ = make()
    fake.details["NVDA"] = [ContractDetails(contract=Stock("NVDA", "SMART", "USD"))]
    with provider as p:
        p.contract("NVDA")
        assert fake.connected
    assert fake.disconnects == 1 and not fake.connected


def test_connection_failure_is_a_friendly_data_error() -> None:
    provider, _, _ = make(FakeIB(fail_connect=True))
    with pytest.raises(DataError, match=r"not reachable at 127\.0\.0\.1:4002") as err:
        provider.contract("NVDA")
    assert "logged in to the paper account" in str(err.value)


# -- daily bars ------------------------------------------------------------------------------


def test_daily_bars_convert_filter_and_use_adjusted_last() -> None:
    provider, fake, _ = make()
    rows = [bar(d, 100 + i) for i, d in enumerate(NOV)]
    rows[2] = bar(datetime(2026, 11, 4, 0, 0), 102.0)  # a datetime date is fine
    rows.append(BarData(date=date(2026, 11, 10), open=-1, high=-1, low=-1, close=-1, volume=-1))
    fake.answer("NVDA", "ADJUSTED_LAST", rows)
    bars = provider.daily_bars("NVDA", date(2026, 11, 3), date(2026, 11, 10))
    assert [b.day for b in bars] == NOV[1:]  # 2 Nov before start, 10 Nov has bad prices
    assert [b.close for b in bars] == [101.0, 102.0, 103.0, 104.0, 105.0]
    assert bars[0].volume == 1000.0
    call = fake.calls[0]
    assert call["whatToShow"] == "ADJUSTED_LAST" and call["secType"] == "STK"
    assert call["endDateTime"] == "" and call["barSizeSetting"] == "1 day"
    assert call["useRTH"] is True and call["formatDate"] == 1
    assert call["durationStr"] == duration_for(date(2026, 11, 3), date.today())


def test_duration_covers_start() -> None:
    today = date(2026, 11, 25)
    assert duration_for(today - timedelta(days=29), today) == "30 D"
    assert duration_for(today - timedelta(days=364), today) == "365 D"
    assert duration_for(today - timedelta(days=365), today) == "2 Y"
    assert duration_for(date(2016, 11, 25), today) == "11 Y"
    assert duration_for(today + timedelta(days=3), today) == "1 D"


def test_empty_daily_answer_is_a_data_error() -> None:
    provider, _, _ = make()
    with pytest.raises(DataError, match="no daily bars for NVDA"):
        provider.daily_bars("NVDA", NOV[0], NOV[-1])


def test_eurusd_uses_midpoint_on_a_forex_contract() -> None:
    provider, fake, _ = make()
    fake.answer("EUR", "MIDPOINT", [bar(d, 1.08, volume=-1) for d in NOV])
    bars = provider.eurusd_daily(NOV[0], NOV[-1])
    assert len(bars) == 6 and bars[0].close == 1.08 and bars[0].volume == 0.0
    call = fake.calls[0]
    assert (call["secType"], call["symbol"], call["currency"]) == ("CASH", "EUR", "USD")
    assert fake.whats() == ["MIDPOINT"]


@pytest.mark.parametrize("adjusted", [[], RequestError(7, 162, NO_DATA)], ids=["empty", "error"])
def test_lse_listing_falls_back_to_trades_once(adjusted: Answer) -> None:
    cspx = Instrument("CSPX", "LSEETF", "USD", "ETF")
    provider, fake, _ = make(instruments={"CSPX": cspx})
    fake.answer("CSPX", "ADJUSTED_LAST", adjusted)
    fake.answer("CSPX", "TRADES", [bar(d, 600.0) for d in NOV])
    bars = provider.daily_bars("CSPX", NOV[0], NOV[-1])
    assert [b.close for b in bars] == [600.0] * 6
    assert fake.whats() == ["ADJUSTED_LAST", "TRADES"]
    assert fake.calls[0]["secType"] == "STK"  # an ETF is a Stock contract for IBKR
    provider.daily_bars("CSPX", NOV[0], NOV[-1])
    assert fake.whats() == ["ADJUSTED_LAST", "TRADES", "TRADES"]  # remembered


def test_us_stock_error_does_not_fall_back() -> None:
    provider, fake, _ = make()
    fake.answer("NVDA", "ADJUSTED_LAST", RequestError(7, 162, NO_DATA))
    with pytest.raises(DataError, match="IBKR error 162 for NVDA"):
        provider.daily_bars("NVDA", NOV[0], NOV[-1])
    assert fake.whats() == ["ADJUSTED_LAST"]


def test_unknown_symbol_is_a_data_error() -> None:
    provider, fake, _ = make()
    fake.unknown.add("NOPE")
    with pytest.raises(DataError, match="could not resolve NOPE"):
        provider.daily_bars("NOPE", NOV[0], NOV[-1])


# -- pacing ----------------------------------------------------------------------------------


def test_51st_request_waits_for_the_window() -> None:
    clock = FakeClock()
    queue = PacingQueue(clock)
    queue.run("r0", lambda: None)
    clock.t += 10
    for i in range(1, 50):
        queue.run(f"r{i}", lambda: None)
    assert clock.sleeps == []
    queue.run("r50", lambda: None)
    assert clock.sleeps == [590.0]  # until the first request is 600 s old
    queue.run("r51", lambda: None)
    assert clock.sleeps == [590.0, 10.0]  # then until the 49 at t+10 age out


def test_identical_request_within_15_s_waits() -> None:
    clock = FakeClock()
    queue = PacingQueue(clock)
    queue.run("a", lambda: 1)
    clock.t += 4
    assert queue.run("a", lambda: 2) == 2
    assert clock.sleeps == [11.0]
    queue.run("b", lambda: 3)
    assert clock.sleeps == [11.0]


def test_provider_requests_go_through_the_queue() -> None:
    provider, fake, clock = make()
    fake.answer("NVDA", "ADJUSTED_LAST", [bar(d) for d in NOV])
    provider.daily_bars("NVDA", NOV[0], NOV[-1])
    provider.daily_bars("NVDA", NOV[0], NOV[-1])
    assert clock.sleeps == [15.0]


def test_pacing_violation_backs_off_then_gives_up() -> None:
    clock, calls = FakeClock(), []

    def refused() -> None:
        calls.append(clock.t)
        raise RequestError(3, 162, PACING)

    with pytest.raises(PacingError, match="gave up after 4 retries"):
        PacingQueue(clock).run("k", refused)
    assert len(calls) == 5
    # back-off 10, 20, 40, 80 s; the first retry also waits out the 15 s identical-request gap
    assert clock.sleeps == [10.0, 5.0, 20.0, 40.0, 80.0]
    assert issubclass(PacingError, DataError)


def test_pacing_backoff_is_capped_and_recovers() -> None:
    clock = FakeClock()
    answers: list[Exception | None] = [RequestError(3, 420, "pacing violation")] * 6 + [None]

    def flaky() -> str:
        if (exc := answers.pop(0)) is not None:
            raise exc
        return "bars"

    assert PacingQueue(clock, max_retries=6).run("k", flaky) == "bars"
    assert clock.sleeps == [10.0, 5.0, 20.0, 40.0, 80.0, 160.0, 300.0]


def test_other_errors_are_not_retried() -> None:
    clock, calls = FakeClock(), []

    def no_data() -> None:
        calls.append(1)
        raise RequestError(3, 162, NO_DATA)

    with pytest.raises(RequestError):
        PacingQueue(clock).run("k", no_data)
    assert calls == [1] and clock.sleeps == []


# -- intraday, snapshot, contract ------------------------------------------------------------


def test_intraday_bars_are_utc_aware() -> None:
    provider, fake, _ = make()
    est = timezone(timedelta(hours=-5))
    fake.answer(
        "SPY",
        "TRADES",
        [
            bar(datetime(2026, 11, 24, 14, 30, tzinfo=UTC), 600.0),
            bar(datetime(2026, 11, 24, 9, 35, tzinfo=est), 601.0),
            bar(datetime(2026, 11, 24, 14, 40), 602.0),  # naive: taken as UTC
        ],
    )
    bars = provider.intraday_bars("SPY", 5, 3)
    assert [b.ts for b in bars] == [
        datetime(2026, 11, 24, 14, 30, tzinfo=UTC),
        datetime(2026, 11, 24, 14, 35, tzinfo=UTC),
        datetime(2026, 11, 24, 14, 40, tzinfo=UTC),
    ]
    assert all(b.ts.tzinfo is UTC for b in bars)
    call = fake.calls[0]
    assert (call["barSizeSetting"], call["durationStr"]) == ("5 mins", "3 D")
    assert (call["whatToShow"], call["useRTH"], call["formatDate"]) == ("TRADES", True, 2)
    provider.intraday_bars("SPY", 1, 1)
    assert fake.calls[1]["barSizeSetting"] == "1 min"
    with pytest.raises(ValueError):
        provider.intraday_bars("SPY", 7, 1)


def test_snapshot_nan_to_none_fallbacks_and_chunks() -> None:
    provider, fake, _ = make()
    now = datetime(2026, 11, 25, 15, 0, tzinfo=UTC)
    fake.tickers["AAA"] = ticker(
        last=101.5, open=100.0, high=102.0, low=99.0, close=99.5, volume=5e6, time=now
    )
    fake.tickers["BBB"] = ticker(bid=50.0, ask=50.2, bidSize=100, askSize=200, close=49.0)
    fake.tickers["CCC"] = ticker(close=20.0)
    symbols = ["AAA", "BBB", "CCC"] + [f"S{i:03d}" for i in range(167)]
    quotes = provider.snapshot(symbols)
    assert fake.ticker_batches == [80, 80, 10]
    assert len(quotes) == 170
    a, b, c = quotes["AAA"], quotes["BBB"], quotes["CCC"]
    assert (a.last, a.open, a.high, a.low, a.prev_close, a.volume) == (
        101.5,
        100.0,
        102.0,
        99.0,
        99.5,
        5e6,
    )
    assert a.time == now
    assert b.last is not None and math.isclose(b.last, 50.1)  # midpoint when no last
    assert (b.open, b.volume, b.time) == (None, None, None)
    assert c.last == 20.0 and c.prev_close == 20.0  # close when nothing else
    assert quotes["S000"].last is None


def test_contract_details_and_not_found() -> None:
    provider, fake, _ = make(instruments={"SHEL": Instrument("SHEL", primary_exchange="NYSE")})
    fake.details["SHEL"] = [
        ContractDetails(
            contract=Stock("SHEL", "SMART", "USD", conId=1, primaryExchange="LSE"), longName="x"
        ),
        ContractDetails(
            contract=Stock("SHEL", "SMART", "USD", conId=2, primaryExchange="NYSE"),
            longName="Shell PLC",
        ),
    ]
    info = provider.contract("SHEL")
    assert (info.con_id, info.long_name, info.primary_exchange) == (2, "Shell PLC", "NYSE")
    assert (info.exchange, info.currency, info.sec_type) == ("SMART", "USD", "STK")
    with pytest.raises(DataError, match="no contract for NOPE"):
        provider.contract("NOPE")
    fake.details["BAD"] = RequestError(9, 200, "No security definition has been found")
    with pytest.raises(DataError, match="No security definition"):
        provider.contract("BAD")


def test_check_contracts_reports_ok_missing_and_a_volume_sample() -> None:
    provider, fake, _ = make()
    fake.details["NVDA"] = [
        ContractDetails(
            contract=Stock("NVDA", "SMART", "USD", conId=4815747, primaryExchange="NASDAQ"),
            longName="NVIDIA CORP",
        )
    ]
    yesterday = date.today() - timedelta(days=1)
    fake.answer("NVDA", "ADJUSTED_LAST", [bar(yesterday, volume=1_234_567)])
    rows = check_contracts(provider, {"NVDA": Instrument("NVDA"), "NOPE": Instrument("NOPE")})
    assert rows[0] == ("NVDA", "OK conId=4815747 name=NVIDIA CORP NASDAQ/USD")
    assert rows[1][0] == "NOPE" and rows[1][1].startswith("MISSING: ")
    assert rows[2][0] == "volume" and "1,234,567" in rows[2][1]
    assert check_contracts(provider, ["NOPE"], volume_sample=False) == [rows[1]]


def test_module_has_no_order_calls() -> None:
    source = Path(ibkr.__file__).read_text()
    names = ("placeOrder", "cancelOrder", "reqGlobalCancel", "whatIfOrder", "exerciseOptions")
    assert [n for n in names if n in source] == []
