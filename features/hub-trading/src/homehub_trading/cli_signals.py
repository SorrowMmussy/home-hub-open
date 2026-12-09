"""CLI for the signals side (paper only; IBKR market data only, read-only):

collect daily [--symbols A,B] [--since 2005-01-01]   bars into the cache (+ EUR/USD)
collect intraday                                     Opportunity Hunter live check (US hours)
collect fundamentals [--symbols A,B]                 SEC EDGAR companyfacts (needs contact)
universe update                                      S&P 500 snapshot from Wikipedia
signals run A|B|C|C_ALT|OH|daily|all [--dry-run] [--force] [--day YYYY-MM-DD]
alerts send [--dry-run]                              outbox -> HUB_TRADING_ALERT_CMD
alerts summary [--weekly]
paper status
risk reset SLEEVE                                    (D: sleeve D's pause, in the Hub database)
check-contracts
backtest A|B|C|C_ALT|OH|all [--source proxy|cache|synthetic] [--start] [--end]
"""

import argparse
import logging
import os
from datetime import UTC, date, datetime, timedelta
from typing import Any

from homehub_trading.alerts import weekly_scorecard
from homehub_trading.contrarian import cli as contrarian_cli
from homehub_trading.data.cache import BarCache
from homehub_trading.data.calendar import last_closed_session
from homehub_trading.data.csvfile import CSVProvider, StooqProvider
from homehub_trading.data.edgar import (
    EdgarFundamentals,
    parse_companyfacts,
    parse_earnings_reaction_days,
)
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.data.protocol import DataError, MarketData
from homehub_trading.data.universe import (
    WIKIPEDIA_HOST,
    WIKIPEDIA_URL,
    MissingBotContact,
    Universe,
    load_universe,
    parse_wikipedia_sp500,
    wikipedia_user_agent,
    write_snapshot,
)
from homehub_trading.engine import Live
from homehub_trading.http import FetchError, MemoryCache, PoliteClient
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals.types import SLEEVES, Sleeve, parse_sleeve

log = logging.getLogger(__name__)
COMMANDS = (
    "collect",
    "universe",
    "signals",
    "alerts",
    "paper",
    "risk",
    "check-contracts",
    "backtest",
)
DAILY: tuple[Sleeve, ...] = ("B", "C", "C_ALT", "OH")  # B: daily -30 % review, rebalance quarterly


def add_parsers(sub: Any) -> None:
    collect = sub.add_parser("collect", help="market data into the cache")
    csub = collect.add_subparsers(dest="action", required=True)
    daily = csub.add_parser("daily", help="daily bars (adjusted) for the universe and ETFs")
    daily.add_argument("--symbols", help="comma list instead of the whole universe")
    daily.add_argument("--since", default="2005-01-01")
    csub.add_parser("intraday", help="Opportunity Hunter during US hours (snapshot quotes)")
    funda = csub.add_parser("fundamentals", help="SEC EDGAR companyfacts for the universe")
    funda.add_argument("--symbols")
    uni = sub.add_parser("universe", help="the S&P 500 snapshot")
    uni.add_subparsers(dest="action", required=True).add_parser("update")
    sig = sub.add_parser("signals", help="run the signal engines")
    ssub = sig.add_subparsers(dest="action", required=True)
    run = ssub.add_parser("run")
    run.add_argument("sleeve", help="A, B, C, C_ALT, OH, daily or all")
    run.add_argument("--dry-run", action="store_true", help="compute, save nothing, alert nothing")
    run.add_argument("--force", action="store_true", help="ignore the monthly/quarterly schedule")
    run.add_argument("--day", help="decision day (default: the last closed US session)")
    al = sub.add_parser("alerts", help="the alert outbox")
    asub = al.add_subparsers(dest="action", required=True)
    send = asub.add_parser("send")
    send.add_argument("--dry-run", action="store_true")
    summ = asub.add_parser("summary")
    summ.add_argument("--weekly", action="store_true")
    paper = sub.add_parser("paper", help="the paper ledger")
    paper.add_subparsers(dest="action", required=True).add_parser("status")
    risk = sub.add_parser("risk", help="risk switches")
    rsub = risk.add_subparsers(dest="action", required=True)
    reset = rsub.add_parser("reset", help="resume BUY alerts of a paused sleeve")
    reset.add_argument("sleeve")
    sub.add_parser("check-contracts", help="verify the IBKR contracts (UCITS ETFs, proxies)")
    bt = sub.add_parser("backtest", help="backtest a sleeve or all")
    bt.add_argument("sleeve", help="A, B, C, C_ALT, OH or all")
    bt.add_argument("--source", choices=("proxy", "cache", "synthetic"), default="proxy")
    bt.add_argument("--start", default="2005-01-01")
    bt.add_argument("--end", default="")


def _client(settings: SignalsSettings) -> PoliteClient:
    return PoliteClient(MemoryCache(), host_interval=1.0, max_body=60_000_000)


def provider_factory(settings: SignalsSettings, universe: Universe) -> MarketData:
    if settings.provider == "ibkr":
        from homehub_trading.data.ibkr import IBKRProvider

        return IBKRProvider(
            settings.ibkr_host,
            settings.ibkr_port,
            settings.ibkr_client_id,
            instruments=universe.config.instruments,
        )
    if settings.provider == "stooq":
        return StooqProvider(_client(settings))
    return CSVProvider(settings.data_dir / "csv")


def _edgar(settings: SignalsSettings, max_age: timedelta) -> EdgarFundamentals | None:
    if not settings.sec_contact:
        return None
    return EdgarFundamentals(
        _client(settings), settings.sec_contact, settings.cache_dir, max_age=max_age
    )


def _catalysts() -> set[str]:
    """Tickers with medium/high importance news in the spider's DB in the last 36 hours.

    Only when ``HUB_DATABASE_URL`` points at the spider's database; otherwise none.
    """
    if not os.environ.get("HUB_DATABASE_URL"):
        return set()
    from homehub.core.config import Settings
    from homehub.core.db import make_engine, make_session_factory
    from sqlalchemy import inspect, select

    from homehub_trading.models import MEDIUM, NewsItem, utcnow

    engine = make_engine(Settings())
    try:
        if "trading_news_items" not in inspect(engine).get_table_names():
            return set()
        with make_session_factory(engine)() as db:
            rows = db.scalars(
                select(NewsItem).where(
                    NewsItem.published_at >= utcnow() - timedelta(hours=36),
                    NewsItem.importance >= MEDIUM,
                )
            )
            return {t for n in rows for t in (n.tickers or [])}
    finally:
        engine.dispose()


def make_live(settings: SignalsSettings, edgar_age: timedelta = timedelta(days=120)) -> Live:
    universe = load_universe(settings.data_dir)
    cache = BarCache(settings.cache_dir / "bars.sqlite")
    edgar = _edgar(settings, edgar_age)
    ciks = {m.symbol: m.cik for m in universe.members if m.cik}

    paths = EdgarFundamentals(_client(settings), "", settings.cache_dir)  # cache paths only

    def fundamentals(sym: str) -> Fundamentals | None:
        if sym not in ciks:
            return None
        try:
            if edgar is not None:
                return edgar.get(sym, ciks[sym])
            cached = paths.path("companyfacts", ciks[sym])  # no SEC contact: cache only
            return parse_companyfacts(cached.read_bytes(), sym) if cached.is_file() else None
        except Exception:  # one company's bad filing never stops a run
            log.warning("no fundamentals for %s", sym, exc_info=True)
            return None

    earnings_edgar = _edgar(settings, timedelta(hours=12))

    def earnings(sym: str) -> list[date]:
        if sym not in ciks:
            return []
        if earnings_edgar is not None:
            return earnings_edgar.earnings_days(sym, ciks[sym])
        cached = paths.path("submissions", ciks[sym])
        return parse_earnings_reaction_days(cached.read_bytes()) if cached.is_file() else []

    return Live(
        settings,
        universe,
        cache,
        provider=lambda: provider_factory(settings, universe),
        fundamentals=fundamentals,
        catalysts=_catalysts,
        earnings=earnings,
    )


def _sleeves(value: str, live: Live) -> list[Sleeve]:
    v = value.strip().lower()
    if v == "all":
        return list(SLEEVES)
    if v == "daily":
        return list(DAILY)
    return [parse_sleeve(value)]


def run(args: argparse.Namespace) -> int:
    try:
        return _run_command(args)
    except DataError as e:  # a short, safe message (no secrets), not a traceback
        print(f"error: {e}")
        return 2


def _run_command(args: argparse.Namespace) -> int:
    settings = SignalsSettings.from_env()
    if args.command == "backtest":
        from homehub_trading.cli_backtest import run_backtest

        return run_backtest(args, settings)
    if args.command == "universe":
        try:
            agent = wikipedia_user_agent(settings.bot_contact)
        except MissingBotContact as e:
            print(f"universe update: {e}")
            return 2
        client = _client(settings)
        client.host_headers[WIKIPEDIA_HOST] = {"User-Agent": agent}  # robots.txt too
        try:
            body = client.get(WIKIPEDIA_URL, conditional=False).text()
            members = parse_wikipedia_sp500(body)
        except (FetchError, DataError) as e:
            hint = (
                " (Wikipedia refused the bot: check HUB_TRADING_BOT_CONTACT)"
                if "403" in str(e)
                else ""
            )
            print(f"universe update failed: {e}{hint}")
            return 1
        path = write_snapshot(members, settings.data_dir / "universe", datetime.now(UTC).date())
        print(f"{len(members)} members -> {path}")
        return 0
    if args.command == "risk" and parse_sleeve(args.sleeve) == "D":
        print(contrarian_cli.reset_sleeve())  # D has no JSON book: its pause is in the database
        return 0
    live = make_live(
        settings, timedelta(days=7) if args.command == "collect" else timedelta(days=120)
    )
    if args.command == "collect":
        return _collect(args, live, settings)
    if args.command == "signals":
        day = date.fromisoformat(args.day) if args.day else None
        report = live.run_signals(_sleeves(args.sleeve, live), day, args.dry_run, args.force)
        for line in report.lines:
            print(line)
        for o in report.outcomes:
            s, d = o.signal, o.decision
            flag = "OK " if d.allowed else "NO "
            print(
                f"{flag} {s.sleeve:5} {s.action.value:6} {s.symbol:8} {s.price:10.2f} "
                f"EUR {s.size_eur:8.0f}  {d.rule}: {'; '.join(s.reason)[:110]}"
            )
        if args.dry_run:
            print("dry run: ledger and outbox unchanged")
        return 1 if report.failed else 0
    if args.command == "alerts":
        if args.action == "summary":
            if args.weekly:
                ledger = live.load_ledger()
                day = last_closed_session()
                bench: dict[str, float] = {}
                first = date.fromisoformat(ledger.equity[0]["day"]) if ledger.equity else None
                spy = live.series([live.universe.config.benchmark], day).get(
                    live.universe.config.benchmark
                )
                if first is not None and spy is not None and len(spy):
                    i = spy.index_upto(first)
                    if i >= 0:
                        bench["since_start"] = spy.close[-1] / spy.close[i] - 1
                text = weekly_scorecard(ledger, day, bench)
                live.outbox.add(day, "scorecard", text, key=f"{day}|scorecard")
            else:
                text = live.summary()
            print(text)
            return 0
        # the daily cap is shared with sleeve D's outbox (0 when the database is not reachable)
        sent = live.outbox.send(
            settings.alert_cmd,
            datetime.now(UTC).date(),
            args.dry_run,
            other_sent=contrarian_cli.sent_today(),
        )
        for alert, status in sent:
            print(f"[{status}] {alert.text}")
        if not settings.alert_cmd:
            print("HUB_TRADING_ALERT_CMD is not set: printed only, nothing marked as sent")
        return 1 if any(st == "failed" for _, st in sent) else 0
    if args.command == "paper":
        print(paper_status(live))
        sleeve_d = contrarian_cli.paper_line()
        if sleeve_d:
            print("\n" + sleeve_d)
        return 0
    if args.command == "risk":
        sleeve = parse_sleeve(args.sleeve)
        ledger = live.load_ledger()
        if not ledger.reset(sleeve):
            print(f"sleeve {sleeve} is not paused")
            return 0
        ledger.save(live.ledger_path)
        live.outbox.add(
            last_closed_session(),
            "risk",
            f"✅ RISK: sleeve {sleeve} reset by the owner",
            key=f"{datetime.now(UTC).isoformat()}|reset|{sleeve}",
        )
        print(f"sleeve {sleeve} reset: BUY alerts resume, peak = equity now")
        return 0
    if args.command == "check-contracts":
        from homehub_trading.data.ibkr import IBKRProvider, check_contracts

        provider = live.provider
        if not isinstance(provider, IBKRProvider):
            print("check-contracts needs HUB_TRADING_PROVIDER=ibkr")
            return 2
        u = live.universe
        symbols = [*u.trade_etfs(), *u.etfs(), "EURUSD", "AAPL", "BRK.B"]
        try:
            rows = check_contracts(provider, symbols)
        except DataError as e:
            print(e)
            return 1
        for sym, status in rows:
            print(f"{sym:8} {status}")
        provider.close()
        return 1 if any("MISSING" in st for _, st in rows) else 0
    return 2


def _collect(args: argparse.Namespace, live: Live, settings: SignalsSettings) -> int:
    if args.action == "intraday":
        try:
            report = live.run_intraday()
        except DataError as e:
            print(e)
            return 1
        print("\n".join(report.lines))
        return 0
    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else None
    if args.action == "fundamentals":
        edgar = _edgar(settings, timedelta(days=7))
        if edgar is None:
            print("HUB_TRADING_SEC_CONTACT is not set: the SEC requires a contact e-mail")
            return 2
        n_ok = n_failed = 0
        for m in live.universe.members:
            if (symbols and m.symbol not in symbols) or not m.cik:
                continue
            try:
                edgar.get(m.symbol, m.cik)
                n_ok += 1
            except Exception as e:
                n_failed += 1
                print(f"{m.symbol}: {e}")
        print(f"fundamentals: {n_ok} ok, {n_failed} failed")
        return 0 if n_ok else 1
    if not live.universe.members and not symbols:
        print("no S&P 500 snapshot yet: run `python -m homehub_trading universe update` first")
    try:
        rows = live.collect_daily(symbols, date.fromisoformat(args.since))
    except DataError as e:
        print(e)
        return 1
    failed = [r for r in rows if r[1].startswith("FAILED")]
    for sym, status in rows:
        if status.startswith("FAILED") or len(rows) <= 20:
            print(f"{sym:8} {status}")
    print(f"collect daily: {len(rows) - len(failed)} ok, {len(failed)} failed")
    return 1 if rows and len(failed) == len(rows) else 0


def paper_status(live: Live) -> str:
    ledger = live.load_ledger()
    lines = [
        f"Paper ledger (last close {ledger.last_day or '-'}), "
        f"total EUR {ledger.total_equity():,.2f}"
    ]
    for s, b in ledger.books.items():
        flag = f"  PAUSED: {b.paused_reason}" if b.paused else ""
        lines.append(
            f"\n[{s}] equity EUR {b.equity_eur:,.2f}  cash EUR {b.cash_eur:,.2f}  "
            f"peak EUR {b.peak_eur:,.2f}  realised EUR {b.realized_eur:+,.2f}{flag}"
        )
        for sym, p in sorted(b.positions.items()):
            pnl = (
                p.market_value(p.last_price, ledger.fx or live.settings.eurusd_fallback)
                - p.cost_eur
            )
            stop = f" stop {p.stop:.2f}" if p.stop else ""
            lines.append(
                f"  {sym:8} qty {p.qty:.4g} entry {p.entry_price:.2f} last "
                f"{p.last_price:.2f}{stop} P&L EUR {pnl:+.2f} ({p.days_held}d)"
            )
    if ledger.pending:
        lines.append("\nOrders waiting for the next open:")
        lines += [
            f"  {o.sleeve} {o.action} {o.symbol} EUR {o.size_eur:.0f} (until {o.valid_until})"
            for o in ledger.pending
        ]
    if ledger.trades:
        lines.append("\nLast trades:")
        for t in ledger.trades[-10:]:
            gain = f" P&L EUR {t.pnl_eur:+.2f}" if t.pnl_eur is not None else ""
            lines.append(
                f"  {t.day} {t.sleeve} {t.action} {t.symbol} {t.qty:.4g} @ {t.price:.2f}{gain}"
            )
    if ledger.blocked:
        lines.append("\nLast blocked signals:")
        lines += [
            f"  {b['day']} {b['sleeve']} {b['action']} {b['symbol']}: {b['rule']} ({b['reason']})"
            for b in ledger.blocked[-10:]
        ]
    lines.append(f"\nAlerts waiting: {len(live.outbox.pending(datetime.now(UTC).date()))}")
    return "\n".join(lines)
