"""Daily-bar CSV parsing (plain, Stooq, ib_async export, adjusted close, bad rows), the CSV folder
provider and the Stooq provider against the fake web (robots.txt, bot-check page, real CSV)."""

from datetime import date
from pathlib import Path

import pytest

from homehub_trading.data.bars import DailyBar
from homehub_trading.data.csvfile import (
    STOOQ_URL,
    CSVProvider,
    StooqProvider,
    parse_daily_csv,
    stooq_symbol,
)
from homehub_trading.data.protocol import DataError
from tests.helpers import Web

NOV2, NOV3, NOV4 = date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)
GENERIC = (
    "date,open,high,low,close,volume\n2026-11-02,10,11,9,10.5,1000\n2026-11-03,10.5,12,10,11,2000\n"
)
STOOQ_CSV = (
    "Date,Open,High,Low,Close,Volume\n"
    "2026-11-02,100,102,99,101,5000\n"
    "2026-11-03,101,103,100,102,6000\n"
    "2026-11-04,102,104,101,103,7000\n"
)


def test_generic_csv() -> None:
    assert parse_daily_csv(GENERIC) == [
        DailyBar(NOV2, 10, 11, 9, 10.5, 1000),
        DailyBar(NOV3, 10.5, 12, 10, 11, 2000),
    ]


def test_stooq_header_and_bom() -> None:
    bars = parse_daily_csv("﻿" + STOOQ_CSV)
    assert [b.day for b in bars] == [NOV2, NOV3, NOV4]
    assert bars[0] == DailyBar(NOV2, 100, 102, 99, 101, 5000)


def test_ib_async_util_df_export() -> None:
    text = (
        "date,open,high,low,close,volume,average,barCount\n"
        "2026-11-02,600.1,605.0,598.2,603.4,51234567.0,601.9,250000\n"
    )
    assert parse_daily_csv(text) == [DailyBar(NOV2, 600.1, 605.0, 598.2, 603.4, 51234567.0)]


def test_adjusted_close_scales_the_whole_bar() -> None:
    text = "Date,Open,High,Low,Close,Adj Close,Volume\n2026-11-02,100,110,90,100,50,1000\n"
    (b,) = parse_daily_csv(text)
    assert (b.open, b.high, b.low, b.close, b.volume) == (50, 55, 45, 50, 1000)


def test_compact_dates_timestamps_and_missing_volume() -> None:
    text = "Timestamp,Open,High,Low,Close\n20261102,1,1,1,1\n2026-11-03T00:00:00Z,2,2,2,2\n"
    bars = parse_daily_csv(text)
    assert [(b.day, b.close, b.volume) for b in bars] == [(NOV2, 1, 0.0), (NOV3, 2, 0.0)]


def test_bad_rows_are_skipped_and_high_low_repaired() -> None:
    text = (
        "date,open,high,low,close,volume\n"
        "2026-11-02,abc,11,9,10,1\n"  # not a number
        "2026-11-03,10,11\n"  # too short
        "not-a-date,10,11,9,10,1\n"
        "2026-11-04,-1,1,1,1,1\n"  # price <= 0 fails the bar check
        "2026-11-05,10,9.5,10.5,10.2,-5\n"  # high/low inside the body: repaired, volume >= 0
    )
    (b,) = parse_daily_csv(text)
    assert b == DailyBar(date(2026, 11, 5), 10, 10.2, 10, 10.2, 0.0)


def test_duplicate_days_last_wins_and_rows_are_sorted() -> None:
    text = (
        "date,open,high,low,close,volume\n"
        "2026-11-03,5,5,5,5,1\n"
        "2026-11-02,1,1,1,1,1\n"
        "2026-11-03,7,7,7,7,1\n"
    )
    assert [(b.day, b.close) for b in parse_daily_csv(text)] == [(NOV2, 1), (NOV3, 7)]


@pytest.mark.parametrize("text", ["", "date,open,close\n2026-11-02,1,1\n", "a,b,c\n1,2,3\n"])
def test_missing_columns_or_empty_file_is_an_error(text: str) -> None:
    with pytest.raises(DataError, match="SPY"):
        parse_daily_csv(text, "SPY")


def test_csv_provider_reads_one_file_per_symbol(tmp_path: Path) -> None:
    (tmp_path / "BRK.B.csv").write_text(STOOQ_CSV, encoding="utf-8")
    provider = CSVProvider(tmp_path)
    bars = provider.daily_bars("BRK.B", NOV3, date(2026, 12, 31))
    assert [b.day for b in bars] == [NOV3, NOV4]
    assert provider.contract("BRK.B").currency == "USD"
    with pytest.raises(DataError, match=r"no file NVDA\.csv"):
        provider.daily_bars("NVDA", NOV2, NOV4)
    with pytest.raises(DataError, match="intraday"):
        provider.intraday_bars("BRK.B", 5, 1)


def test_stooq_symbol() -> None:
    assert stooq_symbol("BRK.B") == "brk-b.us"
    assert stooq_symbol("SPY") == "spy.us"


SPY_URL = STOOQ_URL.format(symbol="spy.us")


def test_stooq_refuses_when_robots_disallow() -> None:
    web = Web()
    web.add("https://stooq.com/robots.txt", "User-agent: *\nDisallow: /\n")
    web.add(SPY_URL, STOOQ_CSV)
    with pytest.raises(DataError, match=r"robots\.txt"):
        StooqProvider(web.client()).daily_bars("SPY", NOV2, NOV4)
    assert SPY_URL not in web.urls()


def test_stooq_bot_check_page_is_not_csv() -> None:
    web = Web()
    web.add(SPY_URL, "<!DOCTYPE html><html><script>proof_of_work()</script></html>")
    with pytest.raises(DataError, match="HTML/bot-check page instead of CSV"):
        StooqProvider(web.client()).daily_bars("SPY", NOV2, NOV4)


def test_stooq_other_non_csv_answer() -> None:
    web = Web()
    web.add(SPY_URL, "No data")
    with pytest.raises(DataError, match="instead of CSV for SPY"):
        StooqProvider(web.client()).daily_bars("SPY", NOV2, NOV4)


def test_stooq_http_error_is_a_data_error() -> None:
    web = Web()  # unknown URL: 404
    with pytest.raises(DataError, match="HTTP 404"):
        StooqProvider(web.client()).daily_bars("SPY", NOV2, NOV4)


def test_stooq_csv_answer_parses_and_filters() -> None:
    web = Web()
    web.add(SPY_URL, STOOQ_CSV)
    provider = StooqProvider(web.client())
    bars = provider.daily_bars("SPY", NOV2, NOV3)
    assert [b.close for b in bars] == [101, 102]
    assert web.urls() == ["https://stooq.com/robots.txt", SPY_URL]
    assert provider.contract("SPY").exchange == "SMART"
    with pytest.raises(DataError, match="intraday"):
        provider.intraday_bars("SPY", 5, 1)
