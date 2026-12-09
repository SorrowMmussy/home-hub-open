"""Bar cache: SQLite round trip, and the incremental refresh against a fake provider that counts
its calls (first fetch, cached, tail top-up, re-adjusted history, no new bars, earlier start)."""

from datetime import date, timedelta
from pathlib import Path

import pytest

from homehub_trading.data.bars import DailyBar, IntradayBar
from homehub_trading.data.cache import OVERLAP_DAYS, BarCache, CachedMarketData
from homehub_trading.data.calendar import trading_days
from homehub_trading.data.protocol import ContractInfo, DataError

START = date(2026, 10, 1)
DAYS = trading_days(START, date(2026, 11, 20))
NOV13 = date(2026, 11, 13)
NOV20 = date(2026, 11, 20)


def bar(day: date, close: float) -> DailyBar:
    return DailyBar(day, close, close * 1.01, close * 0.99, close, 1000.0)


def history(scale: float = 1.0) -> list[DailyBar]:
    return [bar(d, scale * (100.0 + i)) for i, d in enumerate(DAYS)]


class FakeProvider:
    """Answers from ``self.bars`` (the provider's current history) and logs every call."""

    name = "fake"

    def __init__(self, bars: list[DailyBar]) -> None:
        self.bars = bars
        self.calls: list[tuple[date, date]] = []

    def daily_bars(self, symbol: str, start: date, end: date) -> list[DailyBar]:
        self.calls.append((start, end))
        return [b for b in self.bars if start <= b.day <= end]

    def intraday_bars(self, symbol: str, minutes: int, days: int) -> list[IntradayBar]:
        return []

    def contract(self, symbol: str) -> ContractInfo:
        return ContractInfo(symbol, "SMART", "USD", "STK")


class Today:
    def __init__(self, day: date) -> None:
        self.day = day

    def __call__(self) -> date:
        return self.day


def make(
    tmp_path: Path, bars: list[DailyBar], latest: date = NOV13
) -> tuple[CachedMarketData, FakeProvider, Today]:
    provider = FakeProvider(bars)
    today = Today(latest)
    return CachedMarketData(provider, BarCache(tmp_path / "bars.sqlite"), today), provider, today


def test_bar_cache_round_trip_and_reopen(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "bars.sqlite"
    cache = BarCache(path)
    bars = history()[:5]
    cache.store("fake", "SPY", bars, START, bars[-1].day)
    cache.store("fake", "AGG", bars[:2], START, bars[1].day)
    assert cache.load("fake", "SPY") == bars
    assert cache.load("fake", "SPY", bars[1].day, bars[3].day) == bars[1:4]
    assert cache.load("other", "SPY") == []
    assert cache.symbols("fake") == ["AGG", "SPY"]
    assert cache.span("fake", "SPY") == (bars[0].day, bars[-1].day, START, bars[-1].day)
    assert cache.span("fake", "NVDA") is None
    cache.close()
    again = BarCache(path)
    assert again.load("fake", "SPY") == bars


def test_first_call_fetches_all_then_same_day_is_cached(tmp_path: Path) -> None:
    md, provider, _ = make(tmp_path, history())
    got = md.daily_bars("SPY", START, NOV13)
    assert got == [b for b in history() if b.day <= NOV13]
    assert provider.calls == [(START, NOV13)]
    assert md.refresh("SPY", START) == "cached"
    assert md.daily_bars("SPY", date(2026, 11, 2), NOV13)[0].day == date(2026, 11, 2)
    assert len(provider.calls) == 1
    assert md.fetches == 1


def test_end_is_capped_at_the_latest_closed_session(tmp_path: Path) -> None:
    md, provider, _ = make(tmp_path, history())
    md.refresh("SPY", START, date(2027, 1, 1))
    assert provider.calls == [(START, NOV13)]


def test_later_session_tops_up_only_the_tail(tmp_path: Path) -> None:
    md, provider, today = make(tmp_path, history())
    md.refresh("SPY", START)
    today.day = NOV20
    assert md.refresh("SPY", START) == "topped up 5 bars"
    start, end = provider.calls[-1]
    assert start == NOV13 - timedelta(days=OVERLAP_DAYS)  # a week of overlap, not START
    assert end == NOV20
    assert md.cached_daily("SPY", START, NOV20) == history()
    assert md.refresh("SPY", START) == "cached"
    assert len(provider.calls) == 2


def test_readjusted_history_is_fetched_again_in_full(tmp_path: Path) -> None:
    md, provider, today = make(tmp_path, history())
    md.refresh("SPY", START)
    provider.bars = history(scale=0.98)  # a dividend: the provider re-scaled every old close
    today.day = NOV20
    assert md.refresh("SPY", START) == f"fetched {len(DAYS)} bars"
    assert provider.calls[-1] == (START, NOV20)
    assert len(provider.calls) == 3  # first, the overlap check, the full refetch
    assert md.cached_daily("SPY", START, NOV20) == history(scale=0.98)
    assert md.cache.span("fake", "SPY") == (DAYS[0], NOV20, START, NOV20)


def test_tiny_rounding_differences_still_count_as_the_same_history(tmp_path: Path) -> None:
    md, provider, today = make(tmp_path, history())
    md.refresh("SPY", START)
    provider.bars = history(scale=1.0001)
    today.day = NOV20
    assert md.refresh("SPY", START) == "topped up 5 bars"


def test_no_new_bars_marks_checked_without_wiping(tmp_path: Path) -> None:
    md, provider, today = make(tmp_path, [b for b in history() if b.day <= NOV13])
    md.refresh("SPY", START)
    before = md.cached_daily("SPY", START, NOV20)
    today.day = date(2026, 11, 16)
    assert md.refresh("SPY", START) == "no new bars"
    assert md.cached_daily("SPY", START, NOV20) == before
    assert md.cache.span("fake", "SPY") == (DAYS[0], NOV13, START, date(2026, 11, 16))
    assert md.refresh("SPY", START) == "cached"
    assert len(provider.calls) == 2


def test_an_earlier_start_than_ever_asked_refetches(tmp_path: Path) -> None:
    md, provider, _ = make(tmp_path, history())
    md.refresh("SPY", date(2026, 10, 15))
    assert md.refresh("SPY", date(2026, 10, 20)) == "cached"  # inside what was asked
    result = md.refresh("SPY", START)
    assert result.startswith("fetched")
    assert provider.calls[-1] == (START, NOV13)
    assert md.cached_daily("SPY", START, NOV13)[0].day == DAYS[0]


def test_head_before_listing_is_remembered_as_asked(tmp_path: Path) -> None:
    md, provider, _ = make(tmp_path, history())
    md.refresh("SPY", date(2020, 1, 1))  # the provider has nothing that old
    assert md.refresh("SPY", date(2020, 1, 1)) == "cached"
    assert len(provider.calls) == 1


def test_first_fetch_with_no_data_is_an_error(tmp_path: Path) -> None:
    md, _, _ = make(tmp_path, [])
    with pytest.raises(DataError, match="no daily bars for SPY"):
        md.refresh("SPY", START)
    assert md.cache.span("fake", "SPY") is None


def test_symbols_are_cached_separately(tmp_path: Path) -> None:
    md, provider, _ = make(tmp_path, history())
    md.refresh("SPY", START)
    md.refresh("AGG", START)
    assert md.cache.symbols("fake") == ["AGG", "SPY"]
    assert len(provider.calls) == 2
    assert md.contract("SPY").exchange == "SMART"
    assert md.intraday_bars("SPY", 5, 1) == []
