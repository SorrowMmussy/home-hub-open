"""The live (paper) run: collect bars, run the engines, apply the risk layer, update the paper
ledger, write alerts. Run by the CLI from systemd timers. No orders are ever sent anywhere.

State lives in the module data dir: ``cache/bars.sqlite`` (bars), ``cache/edgar`` (filings),
``paper/ledger.json`` (positions, orders, trades, blocked signals, equity), ``alerts/`` (outbox),
``hunter/watchlist.json`` (today's Opportunity Hunter watchlist). One run at a time (file lock).
"""

import fcntl
import json
import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from homehub_trading.alerts import Outbox, alert_events, alert_outcomes, daily_summary
from homehub_trading.data.bars import BarSeries
from homehub_trading.data.cache import BarCache, CachedMarketData
from homehub_trading.data.calendar import (
    NY,
    OPEN,
    is_trading_day,
    last_closed_session,
    session_state,
    trading_days,
)
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.data.protocol import DataError, MarketData
from homehub_trading.data.universe import Universe
from homehub_trading.desk import Desk, Outcome, Params
from homehub_trading.ledger import Ledger
from homehub_trading.risk import RiskLimits
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals.dual_momentum import DualMomentumParams
from homehub_trading.signals.hunter import IntradayQuote, build_watchlist, hunter_intraday
from homehub_trading.signals.types import Sleeve
from homehub_trading.sleeves import Context, signals_for

log = logging.getLogger(__name__)
HISTORY_DAYS = 800  # calendar days of bars the engines need (52 weeks + 200-day SMA + slack)
FX_SYMBOL = "EURUSD"


@dataclass
class RunReport:
    day: date
    lines: list[str] = field(default_factory=list)
    outcomes: list[Outcome] = field(default_factory=list)
    alerts_added: int = 0
    failed: bool = False


@contextmanager
def locked(folder: Path) -> Iterator[None]:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".signals.lock").open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


class Live:
    def __init__(
        self,
        settings: SignalsSettings,
        universe: Universe,
        cache: BarCache,
        provider: Callable[[], MarketData] | None = None,
        fundamentals: Callable[[str], Fundamentals | None] = lambda s: None,
        catalysts: Callable[[], set[str]] = set,
        earnings: Callable[[str], list[date]] = lambda s: [],
        params: Params | None = None,
    ) -> None:
        self.settings = settings
        self.universe = universe
        self.cache = cache
        self._provider_factory = provider
        self._provider: MarketData | None = None
        self.fundamentals = fundamentals
        self.catalysts = catalysts
        self.earnings = earnings
        a = universe.config.sleeve_a
        self.params = params or Params(
            a=DualMomentumParams(
                us=a.us[0],
                ex_us=a.ex_us[0],
                tbills=a.tbills[0],
                bonds=a.bonds[0],
                trend_filter=settings.a_trend_filter,
                leverage=settings.a_leverage,
            )
        )
        self.ledger_path = settings.data_dir / "paper" / "ledger.json"
        self.outbox = Outbox(settings.data_dir / "alerts", settings.max_alerts_day)
        self.watchlist_path = settings.data_dir / "hunter" / "watchlist.json"
        self.source = settings.provider

    # ------------------------------------------------------------------ data

    @property
    def provider(self) -> MarketData:
        if self._provider is None:
            if self._provider_factory is None:
                raise DataError("no market data provider configured")
            self._provider = self._provider_factory()
        return self._provider

    def symbols(self) -> list[str]:
        u = self.universe
        syms = [*u.stocks, *u.etfs(), *u.trade_etfs(), u.config.benchmark, u.config.market_filter]
        return list(dict.fromkeys(syms))

    def collect_daily(
        self, symbols: Sequence[str] | None = None, since: date = date(2005, 1, 1)
    ) -> list[tuple[str, str]]:
        """Top up the bar cache. One bad symbol never stops the rest."""
        cached = CachedMarketData(self.provider, self.cache)
        out = []
        for sym in [*(symbols or self.symbols()), FX_SYMBOL]:
            try:
                out.append((sym, cached.refresh(sym, since)))
            except DataError as e:
                out.append((sym, f"FAILED: {e}"))
        return out

    def usd_per_eur(self, day: date) -> float:
        bars = self.cache.load(self.source, FX_SYMBOL, day - timedelta(days=10), day)
        return bars[-1].close if bars else self.settings.eurusd_fallback

    def series(self, symbols: Sequence[str], day: date) -> dict[str, BarSeries]:
        start = day - timedelta(days=HISTORY_DAYS)
        out = {}
        for sym in symbols:
            bars = self.cache.load(self.source, sym, start, day)
            if bars:
                out[sym] = BarSeries(sym, bars)
        return out

    # ---------------------------------------------------------------- ledger

    def live_sleeves(self) -> list[Sleeve]:
        c: Sleeve = "C_ALT" if self.settings.c_strategy == "magic" else "C"
        return ["A", "B", c, "OH"]

    def load_ledger(self) -> Ledger:
        s = self.settings
        ledger = Ledger(
            {k: s.budget(k) for k in self.live_sleeves()},
            s.costs,
            self.universe.config.instrument,
            kill_drawdown={k: s.kill_for(k) for k in self.live_sleeves()},
            a_leverage=s.a_leverage,
        )
        if self.ledger_path.is_file():
            ledger.load_json(json.loads(self.ledger_path.read_text(encoding="utf-8")))
        for sleeve in [k for k in ledger.books if k not in self.live_sleeves()]:
            # HUB_TRADING_C_STRATEGY changed: the old sleeve C book may only go when it is flat
            book = ledger.books[sleeve]
            if book.positions or any(o.sleeve == sleeve for o in ledger.pending):
                raise DataError(
                    f"sleeve {sleeve} still has positions or orders: close them before switching "
                    "HUB_TRADING_C_STRATEGY (or switch back)"
                )
            del ledger.books[sleeve]
        return ledger

    def context(self, day: date) -> Context:
        u = self.universe
        stocks = [s for s in u.stocks if s not in u.etfs()]
        syms = [*stocks, *u.etfs(), *u.trade_etfs(), u.config.market_filter, u.config.benchmark]
        series = self.series(list(dict.fromkeys(syms)), day)
        funds = {}
        for sym in stocks:
            f = self.fundamentals(sym)
            if f is not None:
                funds[sym] = f
        return Context(
            series=series,
            stocks=[s for s in stocks if s in series],
            params=self.params,
            market=u.config.market_filter,
            fundamentals=funds,
            sectors={m.symbol: m.sector for m in u.members},
            trade_symbol=u.config.sleeve_a.trade_for,
            watchlist=lambda d: self.read_watchlist(d)[0],
        )

    def catch_up(self, ledger: Ledger, desk: Desk, day: date, ctx: Context) -> list[str]:
        """Run every session since the ledger's last close: fills, stops, marks.

        Raises :class:`DataError` (and processes nothing of that day) when a held or pending
        symbol has no bar for the decision day yet: a late bar must not be skipped for good.
        Older days run anyway (a halted symbol must not freeze the ledger).
        """
        start = (ledger.last_day + timedelta(days=1)) if ledger.last_day else day
        done = []
        for d in trading_days(start, day):
            symbols = set().union(*(b.positions for b in ledger.books.values()))
            symbols |= {o.symbol for o in ledger.pending}
            bars = {}
            for sym in symbols:
                s = ctx.series.get(sym)
                if s is not None and (i := s.index_of(d)) is not None:
                    bars[sym] = s.bar(i)
            missing = sorted(symbols - set(bars))
            if d == day and missing:
                raise DataError(
                    f"no {d} bar yet for {', '.join(missing)}: run `collect daily` again; "
                    "nothing was processed for that day"
                )
            desk.run_bars(d, bars, self.usd_per_eur(d))
            done.append(d.isoformat())
        return done

    # --------------------------------------------------------------- signals

    def run_signals(
        self,
        sleeves: Sequence[Sleeve],
        day: date | None = None,
        dry_run: bool = False,
        force: bool = False,
    ) -> RunReport:
        day = day or last_closed_session()
        report = RunReport(day)
        if not is_trading_day(day):
            report.lines.append(f"{day} is not a US trading day: nothing to do")
            return report
        with locked(self.settings.data_dir):
            ledger = self.load_ledger()
            limits = RiskLimits.from_settings(self.settings)
            desk = Desk(ledger, limits)
            ctx = self.context(day)
            before = ledger.last_day
            try:
                done = self.catch_up(ledger, desk, day, ctx)
            except DataError as e:
                report.lines.append(f"stopped: {e}")
                report.failed = True
                if not dry_run:
                    ledger.save(self.ledger_path)  # the older sessions that did run
                return report
            if done:
                report.lines.append(f"sessions processed: {', '.join(done)}")
            report.alerts_added += (
                0 if dry_run else alert_events(self.outbox, ledger.events, before)
            )
            for sleeve in sleeves:
                if sleeve not in ledger.books:
                    report.lines.append(f"{sleeve}: not live (HUB_TRADING_C_STRATEGY), skipped")
                    continue
                sigs = signals_for(sleeve, day, ctx, ledger, force=force)
                outcomes = desk.apply(day, sigs)
                report.outcomes += outcomes
                allowed = [o for o in outcomes if o.decision.allowed]
                report.lines.append(
                    f"{sleeve}: {len(sigs)} signals, {len(allowed)} allowed, "
                    f"{len(outcomes) - len(allowed)} blocked"
                )
            if "OH" in sleeves and "OH" in ledger.books:
                self.write_watchlist(ctx, ledger, day)
            if not dry_run:
                report.alerts_added += alert_outcomes(self.outbox, day, report.outcomes)
                ledger.save(self.ledger_path)
        return report

    def summary(self, day: date | None = None) -> str:
        day = day or last_closed_session()
        ledger = self.load_ledger()
        blocked = sum(1 for b in ledger.blocked if b["day"] == day.isoformat())
        text = daily_summary(ledger, day, self.settings.capital_eur, blocked)
        self.outbox.add(day, "summary", text, key=f"{day}|summary")
        return text

    # --------------------------------------------------------- hunter: lists

    def write_watchlist(self, ctx: Context, ledger: Ledger, day: date) -> list[str]:
        held = list(ledger.held("OH"))
        try:
            catalysts = self.catalysts()
        except Exception:  # the spider DB is optional
            log.warning("catalysts unavailable", exc_info=True)
            catalysts = set()
        inds = ctx.inds(ctx.stocks)
        cfg = self.universe.config
        names = build_watchlist(
            inds,
            day,
            held,
            sorted(catalysts),
            cfg.watchlist_extra,
            min(cfg.watchlist_max, self.params.oh.watchlist_max),
        )
        earnings = {}
        for sym in names:
            try:
                days = self.earnings(sym)
            except Exception:
                log.warning("earnings dates for %s unavailable", sym, exc_info=True)
                continue
            soon = [d.isoformat() for d in days if day < d <= day + timedelta(days=7)]
            if soon:
                earnings[sym] = soon
        self.watchlist_path.parent.mkdir(parents=True, exist_ok=True)
        self.watchlist_path.write_text(
            json.dumps({"day": day.isoformat(), "symbols": names, "earnings": earnings}),
            encoding="utf-8",
        )
        return names

    def read_watchlist(self, day: date) -> tuple[list[str], dict[str, list[str]]]:
        if not self.watchlist_path.is_file():
            return list(self.universe.stocks[:80]), {}
        raw = json.loads(self.watchlist_path.read_text(encoding="utf-8"))
        return list(raw.get("symbols", [])), dict(raw.get("earnings", {}))

    # -------------------------------------------------------------- intraday

    def run_intraday(self, now: datetime | None = None, dry_run: bool = False) -> RunReport:
        now = now or datetime.now(UTC)
        today = now.astimezone(NY).date()
        report = RunReport(today)
        if session_state(now) != "open":
            report.lines.append("US market is not open: nothing to do")
            return report
        provider = self.provider
        snapshot = getattr(provider, "snapshot", None)
        if snapshot is None:
            report.lines.append(f"provider {provider.name} has no live quotes")
            return report
        names, earnings = self.read_watchlist(today)
        quotes = snapshot(names)
        minutes = int(
            (now.astimezone(NY) - datetime.combine(today, OPEN, NY)).total_seconds() // 60
        )
        with locked(self.settings.data_dir):
            ledger = self.load_ledger()
            if "OH" not in ledger.books:
                return report
            fx = self.usd_per_eur(today)
            desk = Desk(ledger, RiskLimits.from_settings(self.settings))
            for sym, q in quotes.items():
                if q.last and ledger.fill_quote(today, sym, q.last, fx):
                    report.lines.append(f"paper BUY {sym} filled at ~{q.last:.2f}")
            series = self.series(names, today - timedelta(days=1))
            ctx = Context(series=series, stocks=list(series), params=self.params)
            sigs = []
            for sym, q in sorted(quotes.items()):
                ind = ctx.ind(sym)
                if ind is None or not len(ind.s) or q.last is None or q.open is None:
                    continue
                iq = IntradayQuote(
                    sym,
                    today,
                    q.last,
                    q.open,
                    q.high or q.last,
                    q.low or q.last,
                    q.volume or 0.0,
                    minutes,
                )
                # held, or bought by an order still waiting (e.g. filled at today's open but
                # only booked tonight): never signal the same symbol twice
                held = sym in ledger.held("OH") or any(
                    o.symbol == sym and o.sleeve == "OH" for o in ledger.pending
                )
                reacts = today.isoformat() in earnings.get(sym, [])
                sig = (
                    None
                    if held
                    else hunter_intraday(ind, len(ind.s) - 1, iq, reacts, self.params.oh)
                )
                if sig is not None:
                    sigs.append(sig)
            outcomes = desk.apply(today, sigs)
            report.outcomes = outcomes
            report.lines.append(f"OH intraday: {len(quotes)} quotes, {len(sigs)} setups")
            if not dry_run:
                report.alerts_added = alert_outcomes(self.outbox, today, outcomes)
                ledger.save(self.ledger_path)
        return report
