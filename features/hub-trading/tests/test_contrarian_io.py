"""Sleeve D's adapters: settings, request budgets, price providers, ECB rates, the Shiller
file, the SEC client and the universe builder. Recorded answers are synthetic; no network."""

import io
import itertools
import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import xlwt

from homehub_trading.contrarian import shiller, universe
from homehub_trading.contrarian.filings import (
    FundamentalsStore,
    Sec,
    parse_frame,
    parse_profile,
)
from homehub_trading.contrarian.fx import ECB_DAILY, FxRates, parse_ecb
from homehub_trading.contrarian.net import Budget, BudgetSpent, Fetcher
from homehub_trading.contrarian.params import DEFAULT_CRITERIA, UniverseParams, params_version
from homehub_trading.contrarian.prices import (
    CsvEodProvider,
    EodhdProvider,
    IbkrCacheProvider,
    ManualProvider,
    MassiveProvider,
    canon_symbol,
    eodhd_ratio,
    make_provider,
    market_of,
    overlay_typed,
)
from homehub_trading.data.bars import DailyBar, Split, split_adjusted, split_factor
from homehub_trading.data.cache import BarCache
from homehub_trading.data.edgar import parse_companyfacts
from homehub_trading.data.protocol import DataError
from homehub_trading.http import FetchError, redact
from homehub_trading.parsers import ParseError
from homehub_trading.settings import ContrarianSettings, contrarian_params
from homehub_trading.sources.edgar import MissingContact
from tests.dcompany import Co, build
from tests.dfakes import CONTACT, PathWeb, submissions, to_companyfacts

D = date.fromisoformat
SECRET = "sk-synthetic-0001"


def fetcher(web: PathWeb, limits: dict[str, int] | None = None, **kw: Any) -> Fetcher:
    return Fetcher(
        web.client(**kw), Budget(limits or {}, provider_hosts=("api.massive.com", "eodhd.com"))
    )


def ms(day: str) -> int:
    """Midnight New York of ``day`` as Unix milliseconds: how the provider stamps a daily bar."""
    return int(datetime.fromisoformat(f"{day}T00:00:00-05:00").timestamp() * 1000)


def bar(day: str, close: float, volume: float = 1e6) -> DailyBar:
    return DailyBar(D(day), close, close * 1.01, close * 0.99, close, volume)


# ---------------------------------------------------------------------------- settings


def test_settings_default_to_the_spec_and_need_no_environment() -> None:
    s = ContrarianSettings.from_env({})
    assert s.eod_provider == "manual" and s.provider_in_use() == ("manual", "")
    assert s.params == contrarian_params({}) and s.params.screen.criteria == DEFAULT_CRITERIA
    assert s.request_budgets == {
        "data.sec.gov": 10_000,
        "www.sec.gov": 500,
        "api.gdeltproject.org": 300,
        "provider": 5_000,
    }
    assert s.params.universe.mode == "auto"


def test_settings_read_every_hub_trading_d_variable() -> None:
    env = {
        "HUB_TRADING_D_MOS": "0.20",
        "HUB_TRADING_D_MOS_CAUTION": "0.30",
        "HUB_TRADING_D_REQUIRED_RETURN": "0.09",
        "HUB_TRADING_D_TAX_RATE": "0.25",
        "HUB_TRADING_D_GROWTH_CAP": "0.10",
        "HUB_TRADING_D_GROWTH_CAP_CONS": "0.05",
        "HUB_TRADING_D_GROWTH_FLOOR": "-0.03",
        "HUB_TRADING_D_GUIDANCE_FACTOR": "0.8",
        "HUB_TRADING_D_CONS_FACTOR": "0.4",
        "HUB_TRADING_D_PE_BASE": "9,20",
        "HUB_TRADING_D_PE_CONS": "7,15",
        "HUB_TRADING_D_PE_DEFAULT": "14,11",
        "HUB_TRADING_D_PE_GROWTH_CAP": "8,120",
        "HUB_TRADING_D_NEAR_TARGET": "0.92",
        "HUB_TRADING_D_DRAWDOWN": "0.35,0.75",
        "HUB_TRADING_D_CRITERIA": "C5=3.0, c13=0.12:hard, C9=score, C8=hard:50",
        "HUB_TRADING_D_UNIVERSE": "sp500",
        "HUB_TRADING_D_FLOORS": "200e6,400e6,1e6,2",
        "HUB_TRADING_D_EXCLUDE_SIC": "6000-6799,4911",
        "HUB_TRADING_D_CAUTION_SIC": "2300-2399",
        "HUB_TRADING_D_CAUTION_COUNTRIES": "cn, ru",
        "HUB_TRADING_EOD_PROVIDER": "EODHD",
        "HUB_TRADING_EODHD_API_KEY": SECRET,
        "HUB_TRADING_D_REQUEST_BUDGETS": "data.sec.gov=50,provider=7",
    }
    s = ContrarianSettings.from_env(env)
    v, sc, u = s.params.valuation, s.params.screen, s.params.universe
    assert (v.mos, v.mos_caution, v.required_return, v.tax_rate) == (0.20, 0.30, 0.09, 0.25)
    assert (v.growth_cap, v.growth_cap_cons, v.growth_floor) == (0.10, 0.05, -0.03)
    assert (v.guidance_factor, v.cons_factor, v.near_target) == (0.8, 0.4, 0.92)
    assert (v.pe_base, v.pe_cons, v.pe_default) == ((9, 20), (7, 15), (14, 11))
    assert v.pe_growth_cap == (8, 120)
    assert (sc.criteria["C1"].threshold, sc.drawdown_max, sc.approaching) == (0.35, 0.75, 0.30)
    assert (sc.criteria["C5"].threshold, sc.criteria["C5"].mode) == (3.0, "hard")
    assert (sc.criteria["C13"].threshold, sc.criteria["C13"].mode) == (0.12, "hard")
    assert (sc.criteria["C9"].threshold, sc.criteria["C9"].mode) == (1.5, "score")
    assert (sc.criteria["C8"].threshold, sc.criteria["C8"].mode) == (50.0, "hard")
    assert sc.caution_sic == ((2300, 2399),) and sc.caution_countries == ("CN", "RU")
    assert u.mode == "sp500" and u.exclude_sic == ((6000, 6799), (4911, 4911))
    assert (u.revenue_floor, u.market_value_floor, u.turnover_floor, u.price_floor) == (
        200e6,
        400e6,
        1e6,
        2,
    )
    assert s.provider_in_use() == ("eodhd", "")
    assert s.request_budgets["data.sec.gov"] == 50 and s.request_budgets["provider"] == 7
    assert s.request_budgets["www.sec.gov"] == 500
    assert SECRET not in repr(s)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("HUB_TRADING_D_MOS", "1.5"),
        ("HUB_TRADING_D_MOS", "cheap"),
        ("HUB_TRADING_D_PE_BASE", "8"),
        ("HUB_TRADING_D_PE_BASE", "22,8"),
        ("HUB_TRADING_D_DRAWDOWN", "0.9,0.5"),
        ("HUB_TRADING_D_CRITERIA", "C99=1"),
        ("HUB_TRADING_D_CRITERIA", "C5=soft"),
        ("HUB_TRADING_D_UNIVERSE", "everything"),
        ("HUB_TRADING_D_FLOORS", "1,2,3"),
        ("HUB_TRADING_D_EXCLUDE_SIC", "banks"),
        ("HUB_TRADING_EOD_PROVIDER", "yahoo"),
        ("HUB_TRADING_D_REQUEST_BUDGETS", "data.sec.gov"),
        ("HUB_TRADING_D_GROWTH_CAP", "-0.1"),
    ],
)
def test_bad_settings_say_which_variable(name: str, value: str) -> None:
    with pytest.raises(ValueError, match="HUB_TRADING"):
        ContrarianSettings.from_env({name: value})


def test_a_missing_key_falls_back_to_typed_prices_with_a_clear_line() -> None:
    s = ContrarianSettings.from_env({"HUB_TRADING_EOD_PROVIDER": "massive"})
    assert s.provider_in_use() == (
        "manual",
        "HUB_TRADING_MASSIVE_API_KEY is not set: prices are typed in",
    )
    s = ContrarianSettings.from_env({"HUB_TRADING_EOD_PROVIDER": "eodhd"})
    assert s.provider_in_use()[1].startswith("HUB_TRADING_EODHD_API_KEY is not set")
    assert ContrarianSettings.from_env({"HUB_TRADING_EOD_PROVIDER": "ibkr"}).provider_in_use() == (
        "ibkr",
        "",
    )


def test_params_version_follows_valuation_and_screen_settings_only() -> None:
    base = contrarian_params({})
    assert params_version(base) == params_version(contrarian_params({}))
    assert len(params_version(base)) == 16
    assert params_version(contrarian_params({"HUB_TRADING_D_MOS": "0.20"})) != params_version(base)
    assert params_version(contrarian_params({"HUB_TRADING_D_CRITERIA": "C5=3"})) != params_version(
        base
    )
    # who is scanned is not a valuation setting
    assert params_version(contrarian_params({"HUB_TRADING_D_FLOORS": "1,2,3,4"})) == params_version(
        base
    )
    assert params_version(contrarian_params({"HUB_TRADING_D_UNIVERSE": "sp500"})) == params_version(
        base
    )


# ---------------------------------------------------------------------------- budgets


def test_a_budget_of_five_means_at_most_five_requests() -> None:
    web = PathWeb()
    for n in range(10):
        web.add(f"data.sec.gov/item/{n}", "{}")
    f = fetcher(web, {"data.sec.gov": 5})
    done = 0
    with pytest.raises(BudgetSpent, match=r"data\.sec\.gov"):
        for n in range(10):
            f.get(f"https://data.sec.gov/item/{n}")
            done += 1
    assert done == 4  # robots.txt is a request too
    assert len(web.requests) == 5 and f.budget.left("data.sec.gov") == 0
    assert f.budget.spent == {"data.sec.gov": 5} and f.budget.exhausted == {"data.sec.gov"}


def test_retries_stay_inside_the_budget() -> None:
    web = PathWeb()
    web.add("data.sec.gov/flaky", lambda r: httpx.Response(503))
    f = fetcher(web, {"data.sec.gov": 3})
    with pytest.raises(FetchError):
        f.get("https://data.sec.gov/flaky")  # robots + 2 attempts, not the usual 3
    assert len(web.requests) == 3
    with pytest.raises(BudgetSpent):
        f.get("https://data.sec.gov/flaky")
    assert len(web.requests) == 3


def test_budgets_count_what_earlier_runs_spent_and_leave_other_hosts_alone() -> None:
    budget = Budget({"data.sec.gov": 10, "provider": 300}, used={"data.sec.gov": 8})
    assert budget.left("data.sec.gov") == 2 and budget.left("www.ecb.europa.eu") is None
    web = PathWeb({"www.ecb.europa.eu/x": "ok", "eodhd.com/api/bulk": "[]"})
    f = Fetcher(web.client(), Budget({"provider": 250}, provider_hosts=("eodhd.com",)))
    for _ in range(8):
        f.get("https://www.ecb.europa.eu/x")  # no limit for this host
    f.get("https://eodhd.com/api/bulk", cost=100)  # robots 1 + bulk 100
    assert f.budget.spent["provider"] == 101 and f.budget.left("eodhd.com") == 149
    f.get("https://eodhd.com/api/bulk", cost=100)
    with pytest.raises(BudgetSpent, match="provider"):
        f.get("https://eodhd.com/api/bulk", cost=100)  # 49 left: not asked
    assert len(web.paths("eodhd.com")) == 2


# ---------------------------------------------------------------- bars as traded, splits


def test_bars_stay_as_traded_and_the_adjusted_series_has_no_gap(tmp_path: Path) -> None:
    cache = BarCache(tmp_path / "bars.sqlite")
    before = [bar("2026-03-05", 100.0), bar("2026-03-06", 102.0), bar("2026-03-09", 104.0)]
    for b in before:
        cache.store_day("eodhd", b.day, {"NWTL": b, "OTHR": b})
    stored = cache.load("eodhd", "NWTL")
    split = Split("NWTL", D("2026-03-10"), 2.0)
    assert cache.store_splits("eodhd", [split]) == [split]
    assert cache.store_splits("eodhd", [split]) == []  # one row, once
    cache.store_day("eodhd", D("2026-03-10"), {"NWTL": bar("2026-03-10", 52.5, 2e6)})
    assert cache.load("eodhd", "NWTL")[:3] == stored  # no earlier bar was rewritten
    assert [b.close for b in cache.load("eodhd", "NWTL")] == [100.0, 102.0, 104.0, 52.5]
    adjusted = split_adjusted(cache.load("eodhd", "NWTL"), cache.load_splits("eodhd", "NWTL"))
    assert [b.close for b in adjusted] == [50.0, 51.0, 52.0, 52.5]  # no -50 % gap
    assert [b.volume for b in adjusted] == [2e6, 2e6, 2e6, 2e6]
    assert max(abs(b.close / a.close - 1) for a, b in itertools.pairwise(adjusted)) < 0.03
    assert cache.load_splits("eodhd", "OTHR") == [] and cache.has_day("eodhd", D("2026-03-10"))
    assert not cache.has_day("eodhd", D("2026-03-11")) and not cache.has_day(
        "ibkr", D("2026-03-10")
    )
    span = cache.span("eodhd", "NWTL")
    assert span is not None and span[:2] == (D("2026-03-05"), D("2026-03-10"))
    cache.close()


def test_split_factor_and_reverse_splits() -> None:
    splits = [Split("X", D("2024-06-03"), 4.0), Split("X", D("2026-01-05"), 0.1)]
    assert split_factor(splits, D("2024-01-01")) == pytest.approx(0.4)
    assert split_factor(splits, D("2024-06-03")) == pytest.approx(0.1)  # the ex-date trades new
    assert split_factor(splits, D("2026-01-05")) == 1.0
    assert split_factor(splits, D("2024-01-01"), upto=D("2025-01-01")) == 4.0
    with pytest.raises(ValueError, match="bad split"):
        Split("X", D("2026-01-05"), 0.0)
    with pytest.raises(ValueError, match="bad split"):
        Split("X", D("2026-01-05"), 1.0)


def test_symbols_and_markets() -> None:
    assert canon_symbol(" brk.b ") == "BRK-B" and canon_symbol("BF/B") == "BF-B"
    assert market_of("NYSE") == market_of("Nasdaq") == market_of("") == "US"
    assert market_of("xetra") == "XETRA"


def test_typed_prices_replace_a_bar_and_add_a_day() -> None:
    out = overlay_typed(
        [bar("2026-03-05", 100.0, 5e5)], {D("2026-03-05"): 98.0, D("2026-03-06"): 97.0}
    )
    assert [(b.close, b.high, b.volume) for b in out] == [(98.0, 98.0, 5e5), (97.0, 97.0, 0.0)]


# ----------------------------------------------------------------------------- massive

GROUPED = {
    "status": "OK",
    "adjusted": False,
    "resultsCount": 3,
    "results": [
        {
            "T": "NWTL",
            "o": 30.0,
            "h": 30.9,
            "l": 29.8,
            "c": 30.1,
            "v": 1200000,
            "t": ms("2026-11-20"),
        },
        {"T": "BRK.B", "o": 500.0, "h": 505.0, "l": 498.0, "c": 501.0, "v": 3000000},
        {"T": "BAD", "o": -1, "h": 1, "l": 1, "c": 1, "v": 1},
        {"o": 1, "h": 1, "l": 1, "c": 1, "v": 1},
    ],
}


def test_massive_reads_the_grouped_day_unadjusted_with_the_key_as_a_secret(
    caplog: pytest.LogCaptureFixture,
) -> None:
    web = PathWeb()
    web.add(
        "api.massive.com/v2/aggs/grouped/locale/us/market/stocks/2026-11-20", json.dumps(GROUPED)
    )
    provider = MassiveProvider(fetcher(web), SECRET)
    with caplog.at_level(logging.DEBUG):
        bars = provider.day("US", D("2026-11-20"))
    assert set(bars) == {"NWTL", "BRK-B"}  # the SEC's ticker form; bad rows dropped
    assert bars["NWTL"] == DailyBar(D("2026-11-20"), 30.0, 30.9, 29.8, 30.1, 1200000.0)
    request = web.requests[-1]
    assert request.url.params["adjusted"] == "false" and request.url.params["apiKey"] == SECRET
    assert SECRET not in caplog.text
    assert not provider.ready("US", D("2026-11-20"))  # 2 rows are not a market day
    assert len(web.paths("api.massive.com")) == 1  # the day is fetched once
    assert (provider.whole_market, provider.as_traded, provider.by_day) == (True, True, True)
    with pytest.raises(DataError, match="US stocks only"):
        provider.day("XETRA", D("2026-11-20"))


def test_massive_is_ready_with_a_full_day_and_not_before_the_plan_serves_it() -> None:
    web = PathWeb()
    full = {"results": [{"T": f"S{k}", "o": 1, "h": 1, "l": 1, "c": 1, "v": 1} for k in range(600)]}
    web.add("api.massive.com/v2/aggs/grouped/locale/us/market/stocks/2026-11-19", json.dumps(full))
    web.add(
        "api.massive.com/v2/aggs/grouped/locale/us/market/stocks/2026-11-20",
        lambda r: httpx.Response(403, json={"status": "NOT_AUTHORIZED"}),
    )
    provider = MassiveProvider(fetcher(web), SECRET)
    assert provider.ready("US", D("2026-11-19"))
    assert not provider.ready("US", D("2026-11-20"))


def test_massive_history_follows_next_url_and_reads_new_york_days() -> None:
    web = PathWeb()
    first = {
        "results": [{"t": ms("2026-11-19"), "o": 30, "h": 31, "l": 29, "c": 30.5, "v": 100}],
        "next_url": "https://api.massive.com/v2/aggs/ticker/BRK.B/range/1/day/page2?cursor=abc",
    }
    second = {
        "results": [{"t": ms("2026-11-20"), "o": 30.5, "h": 32, "l": 30, "c": 31.5, "v": 200}]
    }
    web.add(
        "api.massive.com/v2/aggs/ticker/BRK.B/range/1/day/2026-11-01/2026-11-30", json.dumps(first)
    )
    web.add("api.massive.com/v2/aggs/ticker/BRK.B/range/1/day/page2", json.dumps(second))
    bars = MassiveProvider(fetcher(web), SECRET).history(
        "BRK-B", "US", D("2026-11-01"), D("2026-11-30")
    )
    assert [(b.day.isoformat(), b.close) for b in bars] == [
        ("2026-11-19", 30.5),
        ("2026-11-20", 31.5),
    ]
    assert all(r.url.params.get("apiKey") == SECRET for r in web.requests if "aggs" in r.url.path)
    assert web.requests[1].url.params["adjusted"] == "false"
    # a next_url on another host is never followed (the key goes only to its own host)
    web.add(
        "api.massive.com/v2/aggs/ticker/EVIL/range/1/day/2026-11-01/2026-11-30",
        json.dumps({"results": [], "next_url": "https://evil.example/steal"}),
    )
    MassiveProvider(fetcher(web), SECRET).history("EVIL", "US", D("2026-11-01"), D("2026-11-30"))
    assert "evil.example" not in web.hosts()


def test_massive_splits() -> None:
    web = PathWeb()
    web.add(
        "api.massive.com/stocks/v1/splits",
        json.dumps(
            {
                "results": [
                    {
                        "ticker": "NWTL",
                        "execution_date": "2026-03-10",
                        "split_from": 1,
                        "split_to": 2,
                    },
                    {
                        "ticker": "BRK.B",
                        "execution_date": "2026-04-01",
                        "split_from": 10,
                        "split_to": 1,
                    },
                    {
                        "ticker": "ODD",
                        "execution_date": "2026-04-01",
                        "split_from": 0,
                        "split_to": 1,
                    },
                    {
                        "ticker": "SAME",
                        "execution_date": "2026-04-01",
                        "split_from": 1,
                        "split_to": 1,
                    },
                ]
            }
        ),
    )
    provider = MassiveProvider(fetcher(web), SECRET)
    assert provider.splits("US", D("2026-01-01"), D("2026-12-31")) == [
        Split("BRK-B", D("2026-04-01"), 0.1),
        Split("NWTL", D("2026-03-10"), 2.0),
    ]
    params = web.requests[-1].url.params
    assert (
        params["execution_date.gte"] == "2026-01-01"
        and params["execution_date.lte"] == "2026-12-31"
    )
    provider.splits("US", D("2026-01-01"), D("2026-12-31"), symbol="BRK-B")
    assert web.requests[-1].url.params["ticker"] == "BRK.B"


# ------------------------------------------------------------------------------- eodhd


def test_eodhd_bulk_day_is_as_traded_costs_100_calls_and_checks_the_date() -> None:
    web = PathWeb()
    rows = [
        {
            "code": "NWTL",
            "exchange_short_name": "US",
            "date": "2026-11-20",
            "open": 30,
            "high": 31,
            "low": 29.5,
            "close": 30.1,
            "adjusted_close": 28.7,
            "volume": 900000,
        },
        {
            "code": "BRK-B",
            "date": "2026-11-20",
            "open": 500,
            "high": 505,
            "low": 499,
            "close": 501,
            "adjusted_close": 501,
            "volume": 10,
        },
        {
            "code": "LATE",
            "date": "2026-11-19",
            "open": 1,
            "high": 1,
            "low": 1,
            "close": 1,
            "volume": 1,
        },
    ]
    web.add("eodhd.com/api/eod-bulk-last-day/US", json.dumps(rows))
    f = fetcher(web, {"provider": 500})
    provider = EodhdProvider(f, SECRET)
    bars = provider.day("US", D("2026-11-20"))
    assert set(bars) == {"NWTL", "BRK-B"} and bars["NWTL"].close == 30.1  # not the adjusted close
    request = web.requests[-1]
    assert dict(request.url.params) == {"fmt": "json", "date": "2026-11-20", "api_token": SECRET}
    assert f.budget.spent["provider"] == 101  # robots.txt + one bulk call of 100
    assert not provider.ready("US", D("2026-11-20"))  # 2 rows are not the US market
    assert provider.ready("XETRA", D("2026-11-20")) is False  # 404: not there
    assert (provider.whole_market, provider.as_traded, provider.by_day) == (True, True, False)


def test_eodhd_before_the_day_is_published_answers_the_day_before() -> None:
    web = PathWeb()
    stale = [
        {
            "code": f"S{k}",
            "date": "2026-11-19",
            "open": 1,
            "high": 1,
            "low": 1,
            "close": 1,
            "volume": 1,
        }
        for k in range(700)
    ]
    web.add("eodhd.com/api/eod-bulk-last-day/US", json.dumps(stale))
    provider = EodhdProvider(fetcher(web), SECRET)
    assert not provider.ready("US", D("2026-11-20")) and provider.day("US", D("2026-11-20")) == {}
    assert provider.ready("US", D("2026-11-19"))


def test_eodhd_history_keeps_prices_as_traded_and_unadjusts_the_volume() -> None:
    web = PathWeb()
    web.add(
        "eodhd.com/api/eod/NWTL.US",
        json.dumps(
            [
                {
                    "date": "2026-03-09",
                    "open": 104,
                    "high": 105,
                    "low": 103,
                    "close": 104,
                    "adjusted_close": 51.2,
                    "volume": 2000000,
                },
                {
                    "date": "2026-03-10",
                    "open": 52,
                    "high": 53,
                    "low": 51.5,
                    "close": 52.5,
                    "adjusted_close": 51.9,
                    "volume": 2100000,
                },
                {"date": "nonsense", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1},
            ]
        ),
    )
    web.add(
        "eodhd.com/api/splits/NWTL.US",
        json.dumps([{"date": "2026-03-10", "split": "2.000000/1.000000"}]),
    )
    provider = EodhdProvider(fetcher(web), SECRET)
    bars = provider.history("NWTL", "US", D("2026-03-01"), D("2026-03-31"))
    assert [(b.close, b.volume) for b in bars] == [(104.0, 1000000.0), (52.5, 2100000.0)]
    assert provider.splits("US", D("2026-01-01"), D("2026-12-31"), symbol="NWTL") == [
        Split("NWTL", D("2026-03-10"), 2.0)
    ]
    assert web.paths("eodhd.com") == ["/api/eod/NWTL.US", "/api/splits/NWTL.US"]  # splits once
    assert all(r.url.params.get("api_token") == SECRET for r in web.requests[1:])
    history = web.requests[1].url.params
    assert (history["from"], history["to"], history["period"]) == ("2026-03-01", "2026-03-31", "d")


def test_eodhd_bulk_splits_per_day() -> None:
    web = PathWeb()
    web.add(
        "eodhd.com/api/eod-bulk-last-day/US",
        lambda r: httpx.Response(
            200,
            json=[
                {
                    "code": "NWTL",
                    "exchange": "US",
                    "date": r.url.params["date"],
                    "split": "3.000000/2.000000",
                }
            ]
            if r.url.params["date"] == "2026-03-10"
            else [{"code": "OLD", "date": "2026-03-10", "split": "2.000000/1.000000"}],
        ),
    )
    provider = EodhdProvider(fetcher(web), SECRET)
    assert provider.splits("US", D("2026-03-09"), D("2026-03-11")) == [
        Split("NWTL", D("2026-03-10"), 1.5)
    ]
    assert [r.url.params["type"] for r in web.requests if "bulk" in r.url.path] == ["splits"] * 3
    assert eodhd_ratio("1.000000/50.000000") == 0.02 and eodhd_ratio("x") is None


# ------------------------------------------------------------- manual, ibkr, csv, factory


def test_the_manual_provider_is_always_ready_and_never_asks_anyone() -> None:
    typed = {D("2026-11-18"): 31.0, D("2026-11-20"): 30.1}
    provider = ManualProvider(lambda symbol, exchange: typed if symbol == "NWTL" else {})
    assert provider.ready("US", D("2030-01-01"))
    assert [
        b.close for b in provider.history("NWTL", "NYSE", D("2026-11-19"), D("2026-11-30"))
    ] == [30.1]
    assert provider.history("OTHR", "NYSE", D("2026-01-01"), D("2026-12-31")) == []
    assert (
        provider.day("US", D("2026-11-20")) == {}
        and provider.splits("US", D("2026-01-01"), D("2026-12-31")) == []
    )


def test_the_ibkr_provider_reads_the_cached_bars_and_makes_no_request(tmp_path: Path) -> None:
    cache = BarCache(tmp_path / "bars.sqlite")
    cache.store(
        "ibkr",
        "BRK.B",
        [bar("2026-11-19", 500.0), bar("2026-11-20", 501.0)],
        D("2020-01-01"),
        D("2026-11-20"),
    )
    provider = IbkrCacheProvider(cache)
    assert provider.ready("US", D("2026-11-20")) and not provider.ready("US", D("2026-11-23"))
    assert [b.close for b in provider.history("BRK-B", "US", D("2026-11-20"), D("2026-11-30"))] == [
        501.0
    ]
    assert provider.history("NONE", "US", D("2026-01-01"), D("2026-12-31")) == []
    assert not provider.as_traded and not provider.whole_market
    assert provider.splits("US", D("2020-01-01"), D("2026-12-31")) == []
    with pytest.raises(DataError):
        provider.day("US", D("2026-11-20"))
    cache.close()


def test_the_csv_provider_reads_bars_and_a_splits_file(tmp_path: Path) -> None:
    (tmp_path / "NWTL.csv").write_text(
        "date,open,high,low,close,volume\n2026-03-09,104,105,103,104,1000\n2026-03-10,52,53,51,52.5,2000\n"
    )
    (tmp_path / "splits.csv").write_text(
        "symbol,day,ratio\nNWTL,2026-03-10,2\nOTHR,2026-03-11,3\nBAD,x,y\n"
    )
    provider = CsvEodProvider(tmp_path)
    assert [b.close for b in provider.history("nwtl", "US", D("2026-03-01"), D("2026-03-31"))] == [
        104.0,
        52.5,
    ]
    assert provider.history("NONE", "US", D("2026-03-01"), D("2026-03-31")) == []
    assert provider.splits("US", D("2026-01-01"), D("2026-12-31"), symbol="NWTL") == [
        Split("NWTL", D("2026-03-10"), 2.0)
    ]
    assert len(provider.splits("US", D("2026-01-01"), D("2026-12-31"))) == 2
    assert provider.ready("US", D("2026-03-10")) and not CsvEodProvider(tmp_path / "none").ready(
        "US", D("2026-03-10")
    )


def test_the_factory_builds_each_adapter(tmp_path: Path) -> None:
    cache = BarCache(tmp_path / "bars.sqlite")
    common: dict[str, Any] = {
        "fetcher": fetcher(PathWeb()),
        "cache": cache,
        "data_dir": tmp_path,
        "typed": lambda s, e: {},
    }
    names = {
        n: make_provider(n, **common).name for n in ("manual", "massive", "eodhd", "ibkr", "csv")
    }
    assert names == {n: n for n in names}
    cache.close()


def test_api_keys_are_redacted_in_any_text() -> None:
    assert redact(f"GET https://eodhd.com/api/eod/X.US?api_token={SECRET}&fmt=json") == (
        "GET https://eodhd.com/api/eod/X.US?api_token=REDACTED&fmt=json"
    )
    assert SECRET not in redact(f"https://api.massive.com/v2/x?apiKey={SECRET}")


# ---------------------------------------------------------------------------------- fx

ECB_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
 xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
 <gesmes:subject>Reference rates</gesmes:subject>
 <Cube><Cube time="2026-11-20"><Cube currency="USD" rate="1.0800"/>
 <Cube currency="GBP" rate="0.8640"/><Cube currency="XXX" rate="oops"/></Cube></Cube>
</gesmes:Envelope>"""


def test_ecb_rates_are_parsed_stored_and_fetched_once_a_day(tmp_path: Path) -> None:
    assert parse_ecb(ECB_XML) == (D("2026-11-20"), {"USD": 1.08, "GBP": 0.864})
    web = PathWeb({"www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml": ECB_XML})
    rates = FxRates(tmp_path / "ecb-rates.json", eurusd_fallback=1.10)
    assert rates.per_eur("USD", D("2026-11-20")) == 1.10  # nothing stored: the setting
    assert rates.rate("USD", "GBP", D("2026-11-20")) is None
    f = fetcher(web)
    assert rates.update(f, D("2026-11-20")) == "rates of 2026-11-20"
    assert rates.update(f, D("2026-11-20")) == "cached"
    assert rates.update(f, D("2026-11-21")) == "no new rates"  # a weekend: the file is the same
    assert web.paths("www.ecb.europa.eu").count("/stats/eurofxref/eurofxref-daily.xml") == 2
    again = FxRates(tmp_path / "ecb-rates.json", eurusd_fallback=1.10)  # read back from disk
    assert (
        again.per_eur("USD", D("2026-11-23")) == 1.08
        and again.per_eur("EUR", D("2026-11-23")) == 1.0
    )
    assert again.per_eur("USD", D("2026-11-19")) == 1.10  # before the first stored day
    assert again.rate("USD", "EUR", D("2026-11-20")) == pytest.approx(1 / 1.08)
    assert again.rate("USD", "GBP", D("2026-11-20")) == pytest.approx(0.864 / 1.08)
    assert (
        again.rate("USD", "USD", D("2026-11-20")) == 1.0
        and again.rate("USD", "JPY", D("2026-11-20")) is None
    )
    assert ECB_DAILY.startswith("https://www.ecb.europa.eu/")


def test_a_failed_ecb_fetch_keeps_what_is_stored(tmp_path: Path) -> None:
    rates = FxRates(tmp_path / "ecb-rates.json", eurusd_fallback=1.10)
    rates.store(D("2026-11-19"), {"USD": 1.07})
    assert rates.update(fetcher(PathWeb()), D("2026-11-20")).startswith("failed: HTTP 404")
    assert rates.per_eur("USD", D("2026-11-20")) == 1.07
    for bad in (b"not xml", b"<Envelope/>", b'<Cube><Cube time="soon"/></Cube>'):
        with pytest.raises(DataError):
            parse_ecb(bad)


# ----------------------------------------------------------------------------- shiller


def ie_data(months: int = 1750, cape_from: int = 120) -> bytes:
    """A synthetic ``ie_data.xls`` in the real file's shape: stacked headers, the date as a
    number (1871.1 is October), "NA" until ten years of earnings exist, notes under the table."""
    book = xlwt.Workbook()
    book.add_sheet("Notes").write(0, 0, "made-up numbers")
    sheet = book.add_sheet("Data")
    sheet.write(0, 0, "Stock market data in the shape of the public file (synthetic)")
    for column, words in {
        0: ["Date"],
        1: ["S&P", "Comp.", "P"],
        2: ["Dividend", "D"],
        3: ["Cyclically", "Adjusted", "Price", "Earnings", "Ratio", "P/E10 or", "CAPE"],
        4: [
            "Cyclically",
            "Adjusted",
            "Total Return",
            "Price",
            "Earnings",
            "Ratio",
            "TR P/E10 or",
            "TR CAPE",
        ],
        5: ["Excess", "CAPE", "Yield"],
    }.items():
        for row, word in enumerate(words, start=8 - len(words)):
            sheet.write(row, column, word)
    for k in range(months):
        year, month = 1871 + k // 12, k % 12 + 1
        row = 8 + k
        sheet.write(row, 0, float(f"{year}.{month:02d}"))
        sheet.write(row, 1, 4.0 + k * 0.01)
        sheet.write(row, 2, 0.26)
        sheet.write(row, 3, "NA" if k < cape_from else 10.0 + (k % 300) / 10.0)
        sheet.write(row, 4, "NA" if k < cape_from else 99.0)
        sheet.write(row, 5, 0.01)
    sheet.write(8 + months + 1, 0, "Sources: synthetic")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_the_shiller_parser_reads_the_cape_column_of_a_synthetic_file() -> None:
    readings = shiller.parse_ie_data(ie_data())
    assert len(readings) == 1750 - 120
    assert readings[0].month == D("1881-01-01") and readings[0].value == 22.0  # after the NAs
    assert readings[9].month == D("1881-10-01")  # 1881.1 is October, not January
    assert readings[-1].month == D("2016-10-01") and readings[-1].source == "shiller"
    assert all(r.value != 99.0 for r in readings)  # not the total-return column
    with pytest.raises(DataError, match="not a readable"):
        shiller.parse_ie_data(b"<html>moved</html>")
    with pytest.raises(DataError, match="only 30 monthly values"):
        shiller.parse_ie_data(ie_data(months=150))


def test_the_shiller_link_is_found_on_the_home_page_and_followed() -> None:
    link = '<A HREF="//cdn.example.net/files/ie_data.xls?ver=17&amp;x=1">Data</A>'
    html = f'<a href="/about">About</a> {link}'
    assert shiller.find_link(html) == "https://cdn.example.net/files/ie_data.xls?ver=17&x=1"
    assert (
        shiller.find_link('<a href="downloads/ie_data.xls">x</a>')
        == "https://shillerdata.com/downloads/ie_data.xls"
    )
    assert shiller.find_link('<a href="ie_data.xlsx.zip">x</a>') is None
    web = PathWeb({"shillerdata.com/": html, "cdn.example.net/files/ie_data.xls": ie_data()})
    assert len(shiller.fetch(fetcher(web))) == 1630
    assert web.paths() == ["/", "/files/ie_data.xls"]  # two requests a week
    with pytest.raises(DataError, match="no link"):
        shiller.fetch(fetcher(PathWeb({"shillerdata.com/": "<p>nothing</p>"})))


# --------------------------------------------------------------------------------- SEC


def test_every_sec_request_carries_the_contact_and_without_it_none_is_made() -> None:
    web = PathWeb(
        {
            "data.sec.gov/api/xbrl/companyfacts/CIK0000004242.json": to_companyfacts(build(Co())),
            "data.sec.gov/submissions/CIK0000004242.json": submissions("Northwind Tools, Inc."),
            "www.sec.gov/files/company_tickers_exchange.json": "{}",
            "data.sec.gov/api/xbrl/frames/us-gaap/Assets/USD/CY2026Q3I.json": '{"data": []}',
        }
    )
    sec = Sec(fetcher(web), CONTACT)
    facts, body = sec.companyfacts(4242, "NWTL")
    assert facts.cik == 4242 and len(facts.year_versions) == 10 and body.startswith(b"{")
    sec.profile(4242), sec.tickers(), sec.frame("Assets", "CY2026Q3I")
    asked = [r for r in web.requests if r.url.path != "/robots.txt"]
    assert len(asked) == 4
    assert all(r.headers["User-Agent"] == f"HomeHub-Spider/0.1 {CONTACT}" for r in asked)
    assert not any("/cgi-bin/" in r.url.path for r in web.requests)
    quiet = PathWeb()
    for contact in ("", "not an address"):
        with pytest.raises(MissingContact):
            Sec(fetcher(quiet), contact)
    assert quiet.requests == []


def test_the_fixture_company_survives_the_companyfacts_round_trip() -> None:
    co = Co(quarters=2, one_offs={2025: {"GoodwillImpairmentLoss": 5e6}})
    original = build(co)
    parsed = parse_companyfacts(to_companyfacts(original), co.symbol)
    day = D("2026-09-01")
    a, b = original.asof(day, max_years=12), parsed.asof(day, max_years=12)
    assert [y.revenue for y in a.years] == [y.revenue for y in b.years]
    assert [(q.start, q.end, q.net_income) for q in a.interims] == [
        (q.start, q.end, q.net_income) for q in b.interims
    ]
    assert b.years[-1].one_offs == (("GoodwillImpairmentLoss", 5e6),)
    assert [f.accession for f in a.filings] == [f.accession for f in b.filings]


def test_profiles() -> None:
    home = parse_profile(submissions("Northwind Tools, Inc.", sic=3559, former=("Northwind Corp",)))
    assert (home.name, home.sic, home.country, home.files_annual) == (
        "Northwind Tools, Inc.",
        3559,
        "US",
        True,
    )
    assert home.former_names == ("Northwind Corp",)
    assert parse_profile(submissions("Lotus Trading", country="Hong Kong")).country == "HK"
    assert parse_profile(submissions("Dragon", country="China")).country == "CN"
    assert parse_profile(submissions("Elsewhere", country="Atlantis")).country == "Atlantis"
    assert not parse_profile(submissions("Fund", form="N-CSR")).files_annual
    assert parse_profile(submissions("Foreign", form="20-F")).files_annual
    with pytest.raises(ParseError):
        parse_profile(b"[]")


def test_frames() -> None:
    body = json.dumps(
        {
            "data": [
                {"cik": 4242, "end": "2026-06-30", "val": 5e9},
                {"cik": 4242, "end": "2026-09-30", "val": 6e9},
                {"cik": 7, "end": "2026-09-30", "val": 1},
                {"cik": "x", "end": "2026-09-30", "val": 1},
                {"cik": 8, "end": "soon", "val": 1},
            ]
        }
    ).encode()
    assert parse_frame(body) == {4242: (D("2026-09-30"), 6e9), 7: (D("2026-09-30"), 1.0)}
    with pytest.raises(ParseError):
        parse_frame(b'{"data": 5}')


def test_the_fundamentals_store_keeps_parsed_facts(tmp_path: Path) -> None:
    funds = FundamentalsStore(tmp_path / "cache" / "fundamentals.sqlite")
    assert funds.get(4242) is None and 4242 not in funds and funds.info(4242) is None
    f = build(Co(quarters=1))
    funds.put(4242, f, datetime(2026, 11, 21, 8, 0))
    funds.close()
    again = FundamentalsStore(tmp_path / "cache" / "fundamentals.sqlite")
    assert 4242 in again and again.get(4242) == f
    assert again.newest_ends() == {4242: D("2026-03-31")}
    info = again.info(4242)
    assert info is not None and (info["symbol"], info["newest_filed"]) == ("NWTL", "2026-05-05")
    again.close()


# ---------------------------------------------------------------------------- universe

TICKERS = json.dumps(
    {
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [
            [4242, "Northwind Tools, Inc.", "NWTL", "NYSE"],
            [4243, "Brightwater Holdings Corp", "BWHL", "Nasdaq"],
            [4243, "Brightwater Holdings Corp", "BWHL.B", "Nasdaq"],
            [4244, "Counter Co", "CNTR", "OTC"],
            [4245, "No Exchange Ltd", "NOEX", None],
            [4246, "Smallfry Inc", "SMLL", "NYSE"],
            ["bad", "Row", "X", "NYSE"],
        ],
    }
)


def test_the_ticker_file_gives_one_listing_per_company_on_the_wanted_exchanges() -> None:
    listings = universe.parse_tickers(TICKERS.encode(), ("NYSE", "Nasdaq"))
    assert [(x.cik, x.symbol, x.exchange) for x in listings] == [
        (4242, "NWTL", "NYSE"),
        (4243, "BWHL", "Nasdaq"),  # two share classes: the first row is the company's ticker
        (4246, "SMLL", "NYSE"),
    ]
    with pytest.raises(ParseError):
        universe.parse_tickers(b'{"fields": ["cik"], "data": []}', ("NYSE",))


def test_us_wide_keeps_listed_filers_near_the_revenue_floor_in_about_15_requests() -> None:
    web = PathWeb({"www.sec.gov/files/company_tickers_exchange.json": TICKERS})

    def frame(request: httpx.Request) -> httpx.Response:
        tag, period = request.url.path.split("/")[5], request.url.path.split("/")[7]
        rows = []
        if tag == "Revenues" and period == "CY2025.json":
            rows = [
                {"cik": 4242, "end": "2025-12-31", "val": 4e9},
                {"cik": 4246, "end": "2025-12-31", "val": 100e6},
            ]
        if tag == "SalesRevenueNet" and period == "CY2024.json":
            rows = [
                {"cik": 4243, "end": "2024-12-31", "val": 250e6},
                {"cik": 4244, "end": "2024-12-31", "val": 9e9},
            ]
        return httpx.Response(200, json={"data": rows})

    for tag in ("Revenues", "SalesRevenueNet"):
        for year in (2024, 2025):
            web.add(f"data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{year}.json", frame)
    listings, failed, on_exchange = universe.us_wide(
        Sec(fetcher(web), CONTACT), UniverseParams(), D("2026-11-21")
    )
    # 4 bn and 250 m (within 20 % of the 300 m floor) stay; 100 m and the OTC name do not
    assert [x.symbol for x in listings] == ["NWTL", "BWHL"]
    # every company listed on NYSE or Nasdaq, whatever its revenue: who is missing was delisted
    assert on_exchange == {4242, 4243, 4246}
    assert len(web.paths("data.sec.gov")) == 14 and len(web.paths("www.sec.gov")) == 1
    assert len(failed) == 10  # the revenue tags without a frame are named, not fatal
    assert not any("/cgi-bin/" in p for p in web.paths())
    # a file without one listed company is broken: an error, not "everybody was delisted"
    web.add(
        "www.sec.gov/files/company_tickers_exchange.json",
        json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": []}),
    )
    with pytest.raises(ParseError, match="lists no company"):
        universe.us_wide(Sec(fetcher(web), CONTACT), UniverseParams(), D("2026-11-21"))


def test_core_names() -> None:
    assert universe.core_name("Northwind Tools, Inc.") == "Northwind Tools"
    assert universe.core_name("Brightwater Holdings Corp") == "Brightwater"
    assert universe.core_name("ALDERSHOT GROUP PLC") == "ALDERSHOT"
    assert universe.core_name("Kettle & Pine Co.") == "Kettle & Pine"
    assert universe.core_name("Holdings Inc") == "Holdings Inc"  # never empty
    assert universe.core_name("Target Corp /DE/") == "Target DE"


def test_auto_mode_follows_the_price_feed() -> None:
    assert universe.resolve_mode("auto", whole_market=True) == "us-wide"
    assert universe.resolve_mode("auto", whole_market=False) == "sp500"
    assert universe.resolve_mode("custom", whole_market=True) == "custom"


def test_sp500_and_custom_come_from_the_modules_own_files(tmp_path: Path) -> None:
    from homehub_trading.data.universe import Member, write_snapshot

    members = [
        Member("NWTL", "Northwind Tools", "Industrials", cik=4242),
        Member("BRK.B", "Berk", "Financials", cik=9),
    ]
    write_snapshot(members, tmp_path / "universe", D("2026-11-01"))
    assert [(x.cik, x.symbol) for x in universe.sp500(tmp_path)] == [(4242, "NWTL"), (9, "BRK-B")]
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "universe.yaml").write_text("extra: [nwtl, BWHL, GONE]\n")
    web = PathWeb({"www.sec.gov/files/company_tickers_exchange.json": TICKERS})
    listings, unknown = universe.custom(tmp_path, Sec(fetcher(web), CONTACT))
    assert [(x.cik, x.symbol) for x in listings] == [(4242, "NWTL"), (4243, "BWHL")]
    assert unknown == ["GONE"]
    offline, missing = universe.custom(tmp_path, None)  # no SEC contact: the snapshot only
    assert [x.symbol for x in offline] == ["NWTL"] and missing == ["BWHL", "GONE"]
    assert [x.exchange for x in offline] == [""]  # not known: the job keeps what is stored


def test_the_exchange_of_an_index_member_comes_from_the_secs_ticker_file(tmp_path: Path) -> None:
    from homehub_trading.data.universe import Member, write_snapshot

    members = [
        Member("BWHL", "Brightwater", "Industrials", cik=4243),
        Member("NWTL", "Northwind Tools", "Industrials", cik=4242),
        Member("CNTR", "Counter Co", "Industrials", cik=4244),
        Member("NEWC", "Not In The File Yet", "Industrials", cik=77),
    ]
    write_snapshot(members, tmp_path / "universe", D("2026-11-01"))
    web = PathWeb({"www.sec.gov/files/company_tickers_exchange.json": TICKERS})
    sec = Sec(fetcher(web), CONTACT)
    found = {x.symbol: x.exchange for x in universe.sp500(tmp_path, sec)}
    assert found == {"BWHL": "Nasdaq", "NWTL": "NYSE", "CNTR": "OTC", "NEWC": ""}
    assert len(web.paths("www.sec.gov")) == 1  # one request for the whole list
    assert {x.exchange for x in universe.sp500(tmp_path)} == {""}  # no SEC contact
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "universe.yaml").write_text("extra: [BWHL, SMLL]\n")
    listings, _ = universe.custom(tmp_path, sec)  # one from the snapshot, one from the file
    assert [(x.symbol, x.exchange) for x in listings] == [("BWHL", "Nasdaq"), ("SMLL", "NYSE")]
    assert len(web.paths("www.sec.gov")) == 2
    web.add("www.sec.gov/files/company_tickers_exchange.json", lambda r: httpx.Response(503))
    assert {x.exchange for x in universe.sp500(tmp_path, sec)} == {""}  # the list still stands
    with pytest.raises(FetchError):  # SMLL's CIK is in that file only
        universe.custom(tmp_path, sec)
