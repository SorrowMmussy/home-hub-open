"""``backtest SLEEVE|all``: run a suite, save JSON + markdown in ``<data dir>/backtests``.

Sources: ``proxy`` (default; French library + FRED, needs ``HUB_TRADING_FRED_API_KEY`` on the
first run), ``cache`` (the bar cache from ``collect daily`` plus EDGAR fundamentals: every
sleeve rule by rule) and ``synthetic`` (machinery check, numbers mean nothing).
"""

import argparse
from datetime import date, timedelta

from homehub_trading.backtest.runner import proxy_suite, rule_suite, save_suite, suite_markdown
from homehub_trading.backtest.sources import cache_data, synthetic_data
from homehub_trading.config import TradingConfig
from homehub_trading.data.cache import BarCache
from homehub_trading.data.calendar import last_closed_session
from homehub_trading.data.proxies import ProxyData
from homehub_trading.data.universe import load_universe
from homehub_trading.http import MemoryCache, PoliteClient
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals.types import SLEEVES, Sleeve, parse_sleeve


def run_backtest(args: argparse.Namespace, settings: SignalsSettings) -> int:
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else last_closed_session()
    sleeves: list[Sleeve] = (
        list(SLEEVES) if args.sleeve.lower() == "all" else [parse_sleeve(args.sleeve)]
    )
    if args.source == "proxy":
        client = PoliteClient(MemoryCache(), host_interval=1.0, max_body=60_000_000)
        proxies = ProxyData(client, settings.cache_dir, TradingConfig.from_env().fred_api_key)
        suite = proxy_suite(proxies, settings, start, end)
    elif args.source == "synthetic":
        data = synthetic_data()
        end = min(end, data.series[data.calendar].days[-1])
        start = max(start, data.series[data.calendar].days[0] + timedelta(days=400))
        suite = rule_suite(data, settings, sleeves, start, end, "Backtest on SYNTHETIC data")
    else:
        from homehub_trading.cli_signals import make_live

        live = make_live(settings)
        universe = load_universe(settings.data_dir)
        funds = {}
        if any(s in sleeves for s in ("B", "C_ALT")):
            for m in universe.members:
                f = live.fundamentals(m.symbol)
                if f is not None:
                    funds[m.symbol] = f
        data = cache_data(
            BarCache(settings.cache_dir / "bars.sqlite"),
            settings.provider,
            universe,
            funds,
            start - timedelta(days=400),
            end,
            universe.config.instrument,
        )
        if data.benchmark not in data.series:
            print("the bar cache has no benchmark bars: run `collect daily` first")
            return 2
        if any(s in sleeves for s in ("B", "C_ALT")) and not funds:
            data.warnings.append("no EDGAR fundamentals cached: B and C-alt cannot trade")
        suite = rule_suite(data, settings, sleeves, start, end, "Backtest on cached daily bars")
    jpath, mpath = save_suite(suite, settings.data_dir / "backtests")
    print(suite_markdown(suite))
    print(f"saved {jpath} and {mpath}")
    return 0
