"""Sleeve D's jobs: ``backfill``, ``daily``, ``weekly`` and ``events``, the alert
sender that ends each of them, and the scanner status.

A job is one :class:`Scanner` call. Rules every job keeps:

- **One at a time:** a file lock in the data dir; a job that finds it taken says so and exits.
- **Idempotent:** a run has a key (the session date, the ISO week) in ``runs``; a key that
  finished ``ok`` is skipped unless forced. Writes are upserts on natural keys and valuation
  versions go by their inputs hash, so running a job twice changes nothing the second time.
- **Dry run:** all the work in one transaction that is rolled back at the end. It prints what
  would change, writes no run row and sends nothing. (The data dir's caches may be filled:
  they are copies of the sources and can be rebuilt.)
- **Budgets:** requests per host and day; a job that spends one stops asking and ends
  ``partial``. What it could not fetch stays queued. A dry run's requests count too: they
  are kept in a small file of the data dir, as a dry run leaves no run row.
- One company's failure never stops a run: its changes are rolled back and it is counted
  (each company is its own transaction).
- **Short writes:** the Hub database is shared with the web app and the spider (SQLite, one
  writer at a time). A job writes in short transactions (a company, a task, a batch), takes the
  write lock up front and retries while another writer holds it (:mod:`homehub_trading.dbwrite`),
  and never makes a request while it holds the lock (``_gate`` checks before every GET).
- **No run "running" forever:** a run row still ``running`` when no process holds the job
  lock was killed or crashed: ``status`` shows it ``stale`` and the next job closes it as
  failed.

The engines are pure; this file fetches, loads, calls them and stores the results.
"""

import fcntl
import logging
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading import dbwrite
from homehub_trading.alerts import Outbox, run_command
from homehub_trading.contrarian import (
    book,
    events,
    follow,
    health,
    lifecycle,
    newsroom,
    outbox,
    screen,
    shiller,
    sources,
    store,
    universe,
    views,
)
from homehub_trading.contrarian import gauge as gauge_rules
from homehub_trading.contrarian import valuation as val
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.facts import Facts, company_facts, financial_history
from homehub_trading.contrarian.filings import SEC_HOSTS, FundamentalsStore, Sec
from homehub_trading.contrarian.follow import Notes
from homehub_trading.contrarian.fx import FxRates
from homehub_trading.contrarian.models import Company, Snapshot, Task, ValuationVersion
from homehub_trading.contrarian.net import (
    DRY_RUN_REQUESTS,
    PROVIDER,
    Budget,
    BudgetSpent,
    Fetcher,
    add_dry_run_requests,
    dry_run_requests,
    make_client,
)
from homehub_trading.contrarian.params import in_ranges, params_version, versioned
from homehub_trading.contrarian.prices import (
    PROVIDER_HOSTS,
    US,
    EodProvider,
    make_provider,
    market_of,
    overlay_typed,
)
from homehub_trading.contrarian.technicals import weekly_closes
from homehub_trading.data.bars import BarSeries, DailyBar, Split, split_adjusted
from homehub_trading.data.cache import BarCache
from homehub_trading.data.calendar import NY, last_closed_session, session_close, trading_days
from homehub_trading.data.edgar import write_atomic
from homehub_trading.data.fundamentals import Fundamentals, FundamentalsView
from homehub_trading.data.protocol import DataError
from homehub_trading.http import FetchError, PoliteClient, host_of
from homehub_trading.models import utcnow
from homehub_trading.parsers import ParseError
from homehub_trading.settings import ContrarianSettings, SignalsSettings
from homehub_trading.sources.edgar import EdgarSource, MissingContact

log = logging.getLogger(__name__)
REPORTING = "USD"  # v1 values US-GAAP filers that report in dollars
CATCH_UP = 10  # sessions a daily run walks back at most
BY_DAY_MIN = 50  # with more symbols than this to fill, a day-by-day history is cheaper
PRICES = "prices"  # the task kind of a price-history backfill
ASSETS = "Assets"  # the balance tag every filer reports: who filed a newer period?
STALE_SESSIONS = 3
DEFAULT_SINCE = date(2000, 1, 3)
REGISTER_BATCH = 200  # companies written per transaction when the universe is rebuilt
LOCK_FILE = ".contrarian.lock"
LOCK_GRACE = 0.5  # seconds a job waits for the job lock (a status probe holds it a moment)
STALE_RUN = "the run stopped without finishing (killed or crashed)"


class Busy(Exception):
    """Another contrarian job holds the lock."""


class WriteLockHeld(Exception):
    """A request was about to go out while the job held the database's write lock (raised in
    strict mode, which the tests use; a live run logs it)."""


@contextmanager
def lock(folder: Path, grace: float = LOCK_GRACE) -> Iterator[None]:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / LOCK_FILE).open("w") as f:
        deadline = time.monotonic() + grace
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise Busy from None
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def job_running(folder: Path) -> bool | None:
    """Whether a contrarian job holds the lock now; ``None`` when this data dir has no lock
    file (no job ran with it: a web process may have another one), so nobody can tell. The
    probe takes a shared lock for a moment, so it never blocks a job for longer than
    :data:`LOCK_GRACE`."""
    path = folder / LOCK_FILE
    if not path.exists():
        return None
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
        return False


@dataclass
class Outcome:
    """What one job run did. ``status``: ok, partial, waiting, failed, skipped or busy."""

    job: str
    key: str
    status: str = "ok"
    counts: dict[str, Any] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)  # what is missing, what was skipped
    changes: list[str] = field(default_factory=list)  # versions and tier changes written
    error: str = ""
    sent: dict[str, int] = field(default_factory=dict)  # alert lines by what became of them

    def count(self, name: str, n: int = 1) -> None:
        self.counts[name] = self.counts.get(name, 0) + n

    def partial(self, why: str) -> None:
        if self.status == "ok":
            self.status = "partial"
        if why not in self.lines:
            self.lines.append(why)


def iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def sessions_to_do(done: set[str], last: date, limit: int = CATCH_UP) -> list[date]:
    """The sessions a daily run still owes, oldest first: everything after the newest finished
    one up to ``last``, at most ``limit`` back. With nothing finished yet: only ``last``."""
    if last.isoformat() in done:
        return []
    finished = [date.fromisoformat(k) for k in done if k < last.isoformat()]
    if not finished:
        return [last]
    days = trading_days(max(finished) + timedelta(days=1), last)
    return days[-limit:]


class Scanner:
    """The jobs. Tests pass a fake web (``client``), a provider and a clock."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        signals: SignalsSettings,
        settings: ContrarianSettings,
        *,
        now: Callable[[], datetime] = utcnow,
        client: PoliteClient | None = None,
        provider: EodProvider | None = None,
        dry_run: bool = False,
        held: Callable[[Session], frozenset[int]] = book.held_company_ids,
        distress: Callable[[Session, Company], Sequence[str]] = newsroom.distress,
        alert_runner: Callable[[str, str], bool] = run_command,
        sleep: Callable[[float], None] = time.sleep,
        strict: bool = False,
    ) -> None:
        self.session_factory = session_factory
        self.sleep = sleep  # the backoff while another writer holds the database (tests: fake)
        self.strict = strict  # a request under the write lock raises instead of being logged
        self.lock_warned: set[str] = set()
        self.signals = signals
        self.settings = settings
        self.params = settings.params
        self.now = now
        self.dry_run = dry_run
        # Who is held (an unusual move never holds a held company back) and which open thesis
        # checks are distress (criterion C12): read from the Hub database; tests replace them.
        self.held = held
        self.distress = distress
        self.alert_runner = alert_runner
        self._offline = False  # a session caught up after downtime: its alerts are collapsed
        self._client = client
        self._own_client = client is None
        self._provider = provider
        self.provider_name: str
        self.provider_name, self.provider_note = settings.provider_in_use()
        if provider is not None:
            self.provider_name, self.provider_note = provider.name, ""
        self.cache = BarCache(signals.cache_dir / "bars.sqlite")
        self.funds = FundamentalsStore(signals.cache_dir / "fundamentals.sqlite")
        self.fx = FxRates(signals.cache_dir / "ecb-rates.json", signals.eurusd_fallback)
        self.params_version = params_version(self.params)
        self.budget = Budget(settings.request_budgets, provider_hosts=PROVIDER_HOSTS)
        self._fetcher: Fetcher | None = None
        self._sec: Sec | None = None
        self._db: Session | None = None
        self._typed: dict[int, dict[date, float]] = {}
        self._mode = "us-wide"  # the universe mode of this run (set when the list is rebuilt)
        self._listed: set[int] | None = None  # company ids of an index or the owner's list
        # us-wide: the CIKs the SEC's ticker file lists on the wanted exchanges (None = the
        # file was not read in this run, so nobody is taken for delisted)
        self._on_exchange: set[int] | None = None

    def close(self) -> None:
        self.cache.close()
        self.funds.close()
        if self._client is not None and self._own_client:
            self._client.close()

    # ------------------------------------------------------------------ plumbing

    def ctx(self) -> Context:
        """The settings and the time, as the stores and the stage rules take them."""
        return Context(self.signals, self.settings, self.now())

    def commit(self, db: Session) -> None:
        """End the open write transaction (a dry run keeps its one transaction to the end)."""
        if not self.dry_run:
            db.commit()

    def open(self) -> Session:
        """A session of the Hub database that takes the write lock before its first write of
        each transaction and retries while another writer holds it."""
        return dbwrite.retry_writes(self.session_factory(), sleep=self.sleep)

    def no_write_lock(self, what: str) -> None:
        """Called before every request: the job must not hold the database's write lock while
        it waits for the network (the web app and the spider would wait too). A dry run is
        one transaction by design and is not checked."""
        db = self._db
        if db is None or self.dry_run or not dbwrite.holds_write_lock(db):
            return
        if self.strict:
            raise WriteLockHeld(f"request to {what} inside a write transaction")
        if what not in self.lock_warned:
            self.lock_warned.add(what)
            log.warning("contrarian: request to %s inside a write transaction", what)

    def _gate(self, url: str) -> None:
        """Refuse a GET once the host's budget for the day is spent: the company sources call
        the client themselves, so the budget stands in front of every request. One more is
        kept in hand while the host's robots.txt may still have to be read, and retries are
        cut to what is left. First of all: no request inside a write transaction."""
        self.no_write_lock(host_of(url))
        if self._client is None:
            return
        host = host_of(url)
        left = self.budget.left(host)
        if left is None:
            return
        need = 1 if self._client.robots_loaded(host) else 2
        if left < need:
            self.budget.exhausted.add(self.budget.key(host))
            raise BudgetSpent(f"today's request budget for {self.budget.key(host)} is spent")
        self._client.retries = max(0, min(self._client.retries, left - need))

    def _prepare(self, client: PoliteClient) -> PoliteClient:
        """Every SEC request, robots.txt too, carries the contact User-Agent; the hosts of the
        company sources keep their intervals; the request budget gates every GET."""
        try:
            agent = {"User-Agent": EdgarSource(contact=self.signals.sec_contact).user_agent()}
        except MissingContact:
            agent = {}
        if agent:
            client.host_headers.update({host: agent for host in SEC_HOSTS})
        for host, seconds in sources.HOST_INTERVALS.items():
            client.host_intervals[host] = max(seconds, client.host_intervals.get(host, 0.0))
        if self._gate not in client.gates:
            client.gates.append(self._gate)
        return client

    @property
    def fetcher(self) -> Fetcher:
        if self._fetcher is None:
            if self._client is None:
                self._client = make_client()
            self._fetcher = Fetcher(self._prepare(self._client), self.budget)
        return self._fetcher

    @property
    def provider(self) -> EodProvider:
        if self._provider is None:
            self._provider = make_provider(
                self.provider_name,
                fetcher=self.fetcher,
                cache=self.cache,
                data_dir=self.signals.data_dir,
                typed=self._typed_for,
                massive_api_key=self.settings.massive_api_key,
                eodhd_api_key=self.settings.eodhd_api_key,
            )
        return self._provider

    def _typed_for(self, symbol: str, exchange: str) -> dict[date, float]:
        if self._db is None:
            return {}
        company = store.find_company(self._db, symbol=symbol, exchange=exchange)
        return self._typed.get(company.id, {}) if company else {}

    def sec(self, out: Outcome) -> Sec | None:
        """The SEC client, or ``None`` (and a line saying so) without the contact."""
        if self._sec is None:
            try:
                self._sec = Sec(self.fetcher, self.signals.sec_contact)
            except MissingContact:
                out.partial("SEC contact not set: no filings (HUB_TRADING_SEC_CONTACT)")
                return None
        return self._sec

    def _cache_key(self, company: Company) -> str:
        if self.provider.name == "ibkr" and "-" in company.symbol:
            dotted = company.symbol.replace("-", ".")
            if self.cache.span("ibkr", dotted) is not None:
                return dotted
        return company.symbol

    def _run(
        self,
        job: str,
        key: str,
        body: Callable[[Session, Outcome], None],
        force: bool = False,
    ) -> Outcome:
        """Lock, run row, the body, the end of the transaction. See the module doc."""
        out = Outcome(job, key)
        try:
            with lock(self.signals.data_dir), self.open() as db:
                now = self.now()
                run = None
                dry_file = self.signals.cache_dir / DRY_RUN_REQUESTS
                used = store.requests_on(db, now.date())
                for host, n in dry_run_requests(dry_file, now.date()).items():
                    used[host] = used.get(host, 0) + n  # dry runs leave no run row
                again = store.find_run(db, job, key)  # a key that is run again keeps its count
                carried: dict[str, int] = (
                    dict(again.counts.get("requests", {}))
                    if again is not None and again.started_at.date() == now.date()
                    else {}
                )
                if not self.dry_run:
                    run = store.begin_run(db, job, key, now, force, STALE_RUN)
                    db.commit()
                    if run is None:
                        out.status = "skipped"
                        out.lines.append(f"{job} {key} is done already (use --force to redo)")
                        return out
                self.budget = Budget(
                    self.settings.request_budgets, used=used, provider_hosts=PROVIDER_HOSTS
                )
                if self._fetcher is not None:
                    self._fetcher.budget = self.budget
                self._db, self._typed = db, store.manual_prices(db)
                try:
                    body(db, out)
                except Exception as e:  # a job never dies with a traceback in the timer log
                    log.warning("contrarian %s failed", job, exc_info=True)
                    db.rollback()
                    out.status, out.error = "failed", f"{type(e).__name__}: {e}"
                finally:
                    self._db = None
                out.counts["requests"] = {
                    host: carried.get(host, 0) + self.budget.spent.get(host, 0)
                    for host in sorted({*carried, *self.budget.spent})
                }
                for host in sorted(self.budget.exhausted):
                    out.partial(f"request budget for {host} spent: the rest stays queued")
                if self.dry_run:
                    db.rollback()
                    add_dry_run_requests(dry_file, now.date(), self.budget.spent)
                elif run is not None:
                    self._finish(db, run, out)
        except Busy:
            out.status = "busy"
            out.lines.append("another contrarian job is running: nothing done")
        except Exception as e:  # the run row could not be written: the next job closes it
            log.warning("contrarian %s: the run row was not written", job, exc_info=True)
            out.status, out.error = "failed", out.error or f"{type(e).__name__}: {e}"
        return out

    def _finish(self, db: Session, run: Any, out: Outcome) -> None:
        """Write the run's end. The body's own work is committed already (or rolled back): a
        failure here leaves only the row ``running``, which reads as ``stale`` once the lock
        is free and is closed as failed by the next job."""
        if db.is_active:
            db.commit()  # the body's last writes (the body may end inside a transaction)
        else:
            db.rollback()
        run = db.merge(run)
        store.finish_run(db, run, out.status, self.now(), out.counts, out.error)
        db.commit()

    # ------------------------------------------------------------------ one company

    def _bars(
        self, company: Company, day: date
    ) -> tuple[list[DailyBar], list[Split], dict[date, float]]:
        """(as-stored bars with typed prices laid over, provider splits, typed prices)."""
        source, key = self.provider.name, self._cache_key(company)
        typed = {d: p for d, p in self._typed.get(company.id, {}).items() if d <= day}
        bars = overlay_typed(self.cache.load(source, key, end=day), typed)
        return bars, self.cache.load_splits(source, key), typed

    def _fx(self, company: Company, day: date) -> float | None:
        return self.fx.rate(REPORTING, company.currency or REPORTING, day)

    def scan(
        self,
        db: Session,
        company: Company,
        day: date,
        out: Outcome,
        members: bool,
        known: date | None = None,
    ) -> None:
        """Value and screen one company and store the result: prices up to the session ``day``,
        filings filed up to ``known`` (default: ``day``; a live run passes today). ``members``
        also judges the universe floors (the weekly job and the backfill)."""
        p = self.params
        known = known or day
        fund = self.funds.get(company.cik) if company.cik else None
        bars, provider_splits, typed = self._bars(company, day)
        before = db.get(Snapshot, company.id)
        if (before is not None and before.tier) or company.tracking != "none":
            for s in provider_splits:  # holdings and plans depend on a listed company's splits
                store.add_split(db, company.id, s.day, s.ratio, source=self.provider.name)
        found = {s.day: s for s in provider_splits}
        found.update({s.day: s for s in store.splits_for(db, company)})  # the owner's win
        # Only splits known by then: a later one would put the price and the share count
        # (which counts splits up to ``known``) on different bases.
        splits = [found[d] for d in sorted(found) if d <= known]
        ctx, notes = self.ctx(), Notes()
        follow.split_plans(db, ctx, company, known, notes)
        as_traded = self.provider.as_traded
        adjusted = split_adjusted(bars, splits) if as_traded else bars
        series = BarSeries(company.symbol, adjusted) if adjusted else None
        caution = screen.caution_flag(company.sic, company.country, p.screen)
        if members:
            first = screen.evaluate(day, fund, series, splits, None, p, known=known)
            self._membership(company, day, first)
        if not company.in_universe and company.tracking == "none":
            return
        fresh: val.Valuation | None = None
        version = store.current_version(db, company.id)
        annual = (
            [
                f.filed
                for f in fund.filings
                if f.form.startswith(("10-K", "20-F", "40-F")) and f.filed <= known
            ]
            if fund
            else []
        )
        overrides = store.active_overrides(db, company.id, max(annual, default=None))
        # the owner's caution switch (2.9) wins over the industry and country rule for the
        # screen's points and the half-size rule too, not only for the margin of safety; the
        # valuation keeps the rule's own value in its inputs and applies the switch itself
        effective = val.is_caution(val.ValuationInputs(caution=caution, overrides=tuple(overrides)))
        if fund is None and overrides:
            # No filings to value (a company outside EDGAR): the owner's fair values stand alone.
            typed_in = val.ValuationInputs(
                missing=("no filings",), caution=caution, overrides=tuple(overrides)
            )
            fresh = val.value(typed_in, p.valuation)
            written = store.record_valuation(
                db,
                company,
                typed_in,
                fresh,
                params=versioned(p)["valuation"],
                params_version=self.params_version,
                now=self.now(),
            )
            if written is not None:
                self._wrote(db, ctx, company, written, version, before, out, notes)
                version = written
        if fund is not None:
            rate = self._fx(company, known)
            appraisal = val.appraise(
                fund,
                bars,
                splits,
                known,
                p.valuation,
                p.band,
                as_traded=as_traded,
                caution=caution,
                overrides=overrides,
                fx=rate or 1.0,
            )
            fresh = appraisal.valuation
            if rate is None:
                fresh = val.Valuation(
                    "not_valued", "data", (f"no exchange rate for {company.currency}",)
                )
            filing = appraisal.facts.filing
            cause = source = None
            if (
                version is not None
                and filing is not None
                and version.accession == filing.accession
                and version.inputs.get("shares_split_factor")
                != appraisal.inputs.shares_split_factor
            ):
                last = max((s for s in splits if s.day <= known), default=None)
                cause = "split"
                source = f"{last.ratio:g} for 1 on {val.day_text(last.day)}" if last else ""
            written = store.record_valuation(
                db,
                company,
                appraisal.inputs,
                fresh,
                params=versioned(p)["valuation"],
                params_version=self.params_version,
                accession=filing.accession if filing else "",
                filing_date=filing.filed if filing else None,
                form=filing.form if filing else "",
                period_end=filing.period_end if filing else None,
                cause=cause,
                source=source,
                now=self.now(),
            )
            if written is not None:
                self._wrote(db, ctx, company, written, version, before, out, notes)
                version = written
        shown = fresh if fresh is not None and fresh.status != "not_valued" else None
        if shown is None and version is not None:
            shown = store.version_valuation(version)  # the version before stays current
        e = screen.evaluate(
            day,
            fund,
            series,
            splits,
            fresh if fresh is not None else shown,
            p,
            caution=effective,
            distress=self.distress(db, company),
            known=known,
        )
        if before is not None and before.as_of > day:
            self.take_notes(out, notes)
            return  # an older session run again: the snapshot of the newer one stands
        view = fund.asof(known, max_years=12) if fund is not None else None
        tier_before = before.tier if before is not None else None
        criteria_before = list(before.criteria or []) if before is not None else []
        held = company.id in self.held(db)
        breaks = (
            self._breaks(db, company, fund, bars, splits, known, fresh, e.facts, caution, overrides)
            if held and fund is not None
            else []
        )
        self._save(db, company, day, e, fresh, shown, version, before, series, typed, view, out)
        follow.after_scan(
            db,
            ctx,
            company,
            day=day,
            price=e.inputs.price,
            tier_before=tier_before,
            criteria_before=criteria_before,
            breaks=breaks,
            series=series,
            unusual=e.unusual_move,
            offline=self._offline,
            notes=notes,
        )
        self.take_notes(out, notes)

    def take_notes(self, out: Outcome, notes: Notes) -> None:
        """Move what the follow-ups did into the job's outcome (counts, and the lines a dry
        run prints)."""
        for name, n in notes.counts.items():
            out.count(name, n)
        out.changes += notes.changes
        notes.counts.clear()
        notes.changes.clear()

    def _wrote(
        self,
        db: Session,
        ctx: Context,
        company: Company,
        written: ValuationVersion,
        previous: ValuationVersion | None,
        before: Snapshot | None,
        out: Outcome,
        notes: Notes,
    ) -> None:
        out.count("versions")
        out.changes.append(
            f"{company.symbol}: valuation v{written.version_no} "
            f"({written.trigger}): {written.reason}"
        )
        follow.on_version(
            db,
            ctx,
            company,
            written,
            previous,
            before.sell_point if before is not None else None,
            before.price if before is not None else None,
            notes,
            offline=self._offline,
        )

    def _breaks(
        self,
        db: Session,
        company: Company,
        fund: Fundamentals,
        bars: Sequence[DailyBar],
        splits: Sequence[Split],
        known: date,
        fresh: val.Valuation | None,
        facts: Facts | None,
        caution: bool,
        overrides: Sequence[val.Override],
    ) -> list[lifecycle.Break]:
        """The thesis-break rules TB2 to TB5 for a held company: this filing against the one
        before it, the day the position was opened and a year ago (point in time)."""
        position = book.open_position(db, company.id)
        if position is None or facts is None:
            return []
        p = self.params
        filed = [d for d in fund.filed_days() if d <= known]
        prior: Facts | None = None
        earnings_before: float | None = None
        if len(filed) > 1:
            appraisal = val.appraise(
                fund,
                bars,
                splits,
                filed[-1] - timedelta(days=1),
                p.valuation,
                p.band,
                as_traded=self.provider.as_traded,
                caution=caution,
                overrides=overrides,
            )
            prior, earnings_before = appraisal.facts, appraisal.valuation.e_base
        entry = company_facts(fund.asof(position.opened_at, max_years=12), splits, p.valuation)
        return lifecycle.thesis_breaks(
            fcf=facts.fcf,
            fcf_before=prior.fcf if prior is not None else None,
            fcf_at_entry=entry.fcf,
            net_debt=facts.net_debt,
            ebitda=facts.ebitda,
            revenue=facts.revenue,
            revenue_year_ago=screen.revenue_known_on(fund, known - timedelta(days=365), splits, p),
            earnings=fresh.e_base if fresh is not None else None,
            earnings_before=earnings_before,
            p=p.lifecycle,
        )

    def _delisted(self, company: Company) -> bool:
        """``us-wide``: the ticker file was read and no longer lists the company on the wanted
        exchanges (delisted, or moved off them)."""
        return (
            self._on_exchange is not None
            and company.cik is not None
            and company.cik not in self._on_exchange
        )

    def _membership(self, company: Company, day: date, e: screen.Evaluation) -> None:
        """Is the company in the universe? The floors (and their 52 weeks of grace) are for
        ``us-wide``; an index or the owner's own list is taken as it is. Banks, insurers and
        REITs are left out in every mode, and so is a delisted company (no grace: it is gone,
        not under a floor)."""
        p = self.params.universe
        if self._mode == "us-wide" and self._delisted(company):
            member, since = False, None
        elif self._mode == "us-wide":
            check = screen.floors(
                e.facts,
                e.inputs.price,
                e.market_value,
                e.tech.turnover if e.tech else None,
                company.sic,
                p,
            )
            member, since = screen.membership(
                check, company.in_universe, company.below_floor_since, day, p.grace_days
            )
        else:
            listed = company.in_universe if self._listed is None else company.id in self._listed
            member, since = listed and not in_ranges(company.sic, p.exclude_sic), None
        if (member, since) != (company.in_universe, company.below_floor_since):
            company.in_universe, company.below_floor_since = member, since
            company.updated_at = self.now()

    def _save(
        self,
        db: Session,
        company: Company,
        day: date,
        e: screen.Evaluation,
        fresh: val.Valuation | None,
        shown: val.Valuation | None,
        version: Any,
        before: Snapshot | None,
        series: BarSeries | None,
        typed: dict[date, float],
        view: FundamentalsView | None,
        out: Outcome,
    ) -> None:
        result, tech = e.result, e.tech
        tier, score = result.tier, result.score
        old_tier = before.tier if before is not None else None
        flags = list(tech.flags) if tech else []
        waiting = e.unusual_move and company.id not in self.held(db)
        if e.unusual_move:
            flags.append("unusual_move")
        if waiting:  # a bad tick or a missed split: wait one session for the next price
            tier, score = (before.tier, before.score) if before is not None else (None, 0.0)
        price_day = tech.day if tech else None
        stale = price_day is not None and len(trading_days(price_day, day)) - 1 > STALE_SESSIONS
        status = "no_filings" if fresh is None else fresh.status
        if fresh is not None and fresh.status == "not_valued":
            status = f"not_valued:{fresh.reason}"
        listed = tier is not None or company.tracking != "none"
        facts = e.facts
        extras = {
            "pe": e.pe,
            "forward_pe": e.forward_pe,
            "missing": list(fresh.missing) if fresh is not None else [],
            "newer_filing_not_valued": bool(
                version is not None and fresh is not None and fresh.status == "not_valued"
            ),
            "valuation_flags": list(shown.flags) if shown else [],
            "failed_hard": list(result.failed_hard),
            "parts": dict(result.parts),
            "penalties": list(result.penalties),
            "old_price_day": tech.old_price_day.isoformat()
            if tech and tech.old_price_day
            else None,
            "old_price_text": screen.old_price_text(tech, e.inputs.revenue_multiple),
            "since_start": bool(tech and tech.since_start),
            "price_day": price_day.isoformat() if price_day else None,
            "price_stale": stale,
            "waiting_for_confirmation": waiting,
            "net_cash": bool(facts and facts.net_debt is not None and facts.net_debt <= 0),
            "caution": e.inputs.caution,
            "growth_3y": facts.growth_3y if facts else None,
            "roic": facts.roic if facts else None,
            "implied_sentence": val.implied_sentence(e.implied_growth),
            "high_day": tech.high_day.isoformat() if tech and tech.high_day else None,
            "fx_per_eur": self.fx.per_eur(company.currency or REPORTING, day),
            **follow.kept_extras(before),
            "tierless_since": follow.tierless_since(before, tier, day),
        }
        source = "manual" if price_day is not None and price_day in typed else self.provider.name
        store.save_snapshot(
            db,
            company.id,
            as_of=day,
            price=e.inputs.price,
            price_source=source if e.inputs.price is not None else "",
            market_value=e.market_value,
            drawdown=tech.drawdown if tech else None,
            high_5y=tech.high_5y if tech else None,
            sma200=tech.sma200 if tech else None,
            flags=flags,
            years_back=tech.years_back if tech else None,
            revenue_multiple=e.inputs.revenue_multiple,
            criteria=[c.to_json() for c in result.criteria],
            tier=tier,
            score=score,
            valuation_status=status,
            fair_cons=shown.fair_cons if shown else None,
            fair_base=shown.fair_base if shown else None,
            buy_price=shown.buy_price if shown else None,
            sell_point=shown.sell_point if shown else None,
            implied_growth=e.implied_growth,
            financials=financial_history(view, facts, self.params.valuation)
            if view is not None and facts is not None
            else {},
            price_history=[[d.isoformat(), c] for d, c in weekly_closes(series)]
            if listed and series is not None
            else None,
            extras=extras,
            valuation_version_id=version.id if version is not None else None,
        )
        out.count("scanned")
        if tier != old_tier:
            out.changes.append(f"{company.symbol}: tier {old_tier or '-'} -> {tier or '-'}")

    def _scan_all(
        self,
        db: Session,
        companies: Sequence[Company],
        day: date,
        out: Outcome,
        members: bool,
        known: date | None = None,
    ) -> None:
        for company in companies:
            try:
                self.scan(db, company, day, out, members, known)
                db.flush()
            except Exception as e:
                # In a real run everything before this company is committed, so the rollback
                # drops this company's changes only. (No savepoints: SQLite would commit the
                # outer transaction when the first one is released.)
                log.warning("contrarian: %s failed", company.symbol, exc_info=True)
                if not (self.dry_run and db.is_active):
                    # A dry run commits nothing: a rollback would drop every company before
                    # this one too, so it is skipped while the transaction is still usable.
                    db.rollback()
                out.count("failed")
                out.partial(f"{company.symbol} failed: {type(e).__name__}")
                continue
            if not self.dry_run:
                db.commit()
        self._rerank(db, out)

    def _rerank(self, db: Session, out: Outcome) -> None:
        rows = store.snapshots(db)
        placed = screen.ranks((c.id, s.tier, s.score, s.market_value, c.symbol) for c, s in rows)
        for company, snapshot in rows:
            if snapshot.rank != placed[company.id]:
                snapshot.rank = placed[company.id]
        db.flush()
        for tier in screen.TIERS:
            out.counts[tier] = sum(1 for _, s in rows if s.tier == tier)
        out.counts["valued"] = sum(1 for _, s in rows if s.valuation_status == "valued")
        self.commit(db)

    # ------------------------------------------------------------------ fetching

    def refresh(self, db: Session, company: Company, sec: Sec) -> None:
        """One company's facts (and, the first time, its profile) from the SEC into the cache."""
        if not company.cik:
            return
        if company.sic is None or not company.core_name:
            profile = sec.profile(company.cik)
            company.sic = profile.sic if profile.sic is not None else company.sic
            company.country = profile.country or company.country
            company.name = company.name or profile.name
            company.former_names = list(profile.former_names)
            company.core_name = universe.core_name(company.name)
            company.updated_at = self.now()
        facts, body = sec.companyfacts(company.cik, company.symbol)
        self.funds.put(company.cik, facts, self.now())
        if company.tracking != "none":  # raw filings of tracked companies only
            path = self.signals.cache_dir / "edgar" / "companyfacts" / f"CIK{company.cik:010d}.json"
            write_atomic(path, body)

    def _work_refresh(self, db: Session, out: Outcome) -> None:
        self.commit(db)  # what was queued, before the first request
        tasks = store.due_tasks(db, self.now())
        if not tasks:
            return
        sec = self.sec(out)
        if sec is None:
            return
        for task in tasks:
            company = db.get(Company, task.company_id)
            if company is None:
                continue
            try:
                self.refresh(db, company, sec)
                store.task_done(task, self.now())
                out.count("refreshed")
            except BudgetSpent:
                break
            except (FetchError, ParseError) as e:
                store.task_failed(task, str(e), self.now())
                out.count("refresh_failed")
            self.commit(db)
        left = store.queue_length(db)
        if left:
            out.partial(f"{left} companies still wait for their filings")

    def _register(self, db: Session, out: Outcome) -> None:
        """Rebuild the list of candidate companies for the universe mode in force."""
        p = self.params.universe
        mode = self._mode = universe.resolve_mode(p.mode, self.provider.whole_market)
        out.counts["universe_mode"] = mode
        today = self.now().date()
        try:
            if mode == "sp500":
                # the snapshot has no exchanges: they come from the SEC's ticker file (one
                # request); without the contact the stored ones stay
                sec = self.sec(out) if self.signals.sec_contact else None
                listings = universe.sp500(self.signals.data_dir, sec)
                if not listings:
                    out.lines.append(
                        "no S&P 500 snapshot yet: run `universe update` first (it needs "
                        "HUB_TRADING_BOT_CONTACT; the us-wide mode needs no list)"
                    )
            elif mode == "custom":
                listings, unknown = universe.custom(self.signals.data_dir, self.sec(out))
                if unknown:
                    out.lines.append("not found in the SEC's ticker file: " + ", ".join(unknown))
            else:
                sec = self.sec(out)
                if sec is None:
                    return
                listings, failed, self._on_exchange = universe.us_wide(sec, p, today)
                if failed and not listings:
                    out.partial("universe not rebuilt: no revenue frame could be read")
                out.lines += [f"revenue frame not read: {line}" for line in failed]
        except BudgetSpent:
            return
        except (FetchError, ParseError, DataError) as e:
            out.partial(f"universe not rebuilt: {e}")
            return
        listed = set()
        for n, item in enumerate(listings, 1):
            if n % REGISTER_BATCH == 0:
                self.commit(db)  # short write transactions: the web app and the spider write too
            exchange = item.exchange
            if not exchange:  # not in the ticker file (or it was not read): what is stored stays
                known = store.find_company(db, cik=item.cik)
                exchange = known.exchange if known is not None else "NYSE"
            company = store.upsert_company(
                db,
                cik=item.cik,
                symbol=item.symbol,
                exchange=exchange,
                name=item.name or None,
            )
            if company.exchange != exchange and (
                store.find_company(db, symbol=company.symbol, exchange=exchange) is None
            ):  # the listing moved (the pair symbol + exchange is unique: a taken one stays)
                company.exchange, company.updated_at = exchange, self.now()
            listed.add(company.id)
            if company.cik and company.cik not in self.funds:
                store.enqueue(db, company.id)
        if mode != "us-wide" and listings:
            self._listed = listed  # an index or the owner's own list: no floors
        if mode == "us-wide":
            # A company that left the exchanges leaves the universe at once: the 52 weeks of
            # grace are for a member under a floor. Tracked companies are scanned anyway.
            for company in db.scalars(select(Company).where(Company.in_universe.is_(True))).all():
                if self._delisted(company):
                    company.in_universe, company.below_floor_since = False, None
                    company.updated_at = self.now()
                    out.count("delisted")
                    out.changes.append(f"{company.symbol}: out of the universe (not listed)")
        out.counts["candidates"] = len(listings)
        if not self.dry_run:
            db.commit()

    def _reconcile(self, db: Session, out: Outcome) -> None:
        """Queue a refresh for every company the SEC's frames show a newer period for."""
        sec = self.sec(out)
        if sec is None:
            return
        today = self.now().date()
        newest: dict[int, date] = {}
        quarter = (today.month - 1) // 3 + 1
        year = today.year
        for _ in range(3):  # the running calendar quarter and the two before
            try:
                frame = sec.frame(ASSETS, f"CY{year}Q{quarter}I")
            except BudgetSpent:
                return
            except (FetchError, ParseError) as e:
                out.lines.append(f"frames CY{year}Q{quarter}I not read: {e}")
            else:
                for cik, (end, _) in frame.items():
                    newest[cik] = max(end, newest.get(cik, end))
            quarter, year = (quarter - 1, year) if quarter > 1 else (4, year - 1)
        have = self.funds.newest_ends()
        for company in db.scalars(select(Company).where(Company.cik.is_not(None))):
            filed_to = newest.get(company.cik or 0)
            stored_to = have.get(company.cik or 0)
            behind = stored_to is None or (filed_to is not None and filed_to > stored_to)
            if behind and store.enqueue(db, company.id):
                out.count("queued")

    def _collect_day(self, db: Session, day: date, out: Outcome) -> bool:
        """Bring the cache up to ``day``. ``False`` = the US day could not be had: the provider
        does not have it yet, or its request budget is spent (``budget.exhausted`` says so). A
        day the cache already holds is not asked for again."""
        provider = self.provider
        if provider.name == "manual":
            return True
        markets: dict[str, list[Company]] = {}
        for company in db.scalars(select(Company)):
            markets.setdefault(market_of(company.exchange), []).append(company)
        for market, members in sorted(markets.items()):
            symbols = {c.symbol for c in members}
            if provider.whole_market and self._day_in_cache(db, members, day):
                continue  # a session run again: the day (and its splits) is there already
            try:
                self.no_write_lock(f"the price provider ({provider.name})")
                if not provider.ready(market, day):
                    if market == US:
                        return False
                    out.lines.append(f"{market}: no prices for {day.isoformat()} yet")
                    continue
                if provider.whole_market:
                    bars = provider.day(market, day)
                    found = [s for s in provider.splits(market, day, day) if s.symbol in symbols]
                    # the splits first: a day in the cache always has its splits next to it
                    out.count("splits", len(self.cache.store_splits(provider.name, found)))
                    wanted = {c.symbol: bars[c.symbol] for c in members if c.symbol in bars}
                    self.cache.store_day(provider.name, day, wanted)
                    out.count("prices", len(wanted))
                elif provider.name == "csv":
                    for company in members:
                        self._history(company, market, DEFAULT_SINCE, day)
            except BudgetSpent:
                if market == US:
                    return False  # the caller ends the run ``partial``, not ``waiting``
                continue
            except (FetchError, DataError) as e:
                if market == US:
                    out.lines.append(f"prices not delivered: {e}")
                    return False
                out.lines.append(f"{market}: {e}")
        return True

    def _day_in_cache(self, db: Session, members: Sequence[Company], day: date) -> bool:
        """Whether an earlier run already stored the whole-market ``day`` of these companies:
        a session that is run again must not ask the provider twice. A company whose own
        price history was fetched after the day's close does not count: that history holds
        the day for this one company, and the others may still lack it."""
        closed = datetime.combine(day, session_close(day), NY).astimezone(UTC).replace(tzinfo=None)
        late = set(
            db.scalars(
                select(Task.company_id).where(Task.kind == PRICES, Task.updated_at >= closed)
            )
        )
        symbols = sorted({c.symbol for c in members if c.id not in late})
        return bool(symbols) and self.cache.has_day(self.provider.name, day, symbols)

    def _history(self, company: Company, market: str, since: date, last: date) -> int:
        provider = self.provider
        self.no_write_lock(f"the price provider ({provider.name})")
        bars = provider.history(company.symbol, market, since, last)
        if bars:
            self.cache.store(provider.name, company.symbol, bars, since, last)
        self.cache.store_splits(
            provider.name, provider.splits(market, since, last, symbol=company.symbol)
        )
        return len(bars)

    def _covered(self, company: Company, since: date) -> bool:
        span = self.cache.span(self.provider.name, self._cache_key(company))
        return span is not None and span[2] <= since

    def _backfill_prices(self, db: Session, since: date, last: date, out: Outcome) -> None:
        """Price history for the companies that lack it: day by day where one call returns the
        whole market and many symbols are missing, else symbol by symbol. Resumable: finished
        symbols are ``prices`` tasks marked done, finished days are in the cache."""
        provider = self.provider
        if provider.name in ("manual", "ibkr"):
            return
        if provider.history_days is not None:
            since = max(since, last - timedelta(days=provider.history_days))
        companies = list(db.scalars(select(Company)))
        missing = [c for c in companies if not self._covered(c, since)]
        for company in missing:
            store.enqueue(db, company.id, PRICES)
        self.commit(db)  # the queue is written before the first request
        us = [c for c in missing if market_of(c.exchange) == US]
        try:
            if provider.by_day and len(us) > BY_DAY_MIN:
                symbols = {c.symbol: c for c in companies if market_of(c.exchange) == US}
                wanted = sorted(c.symbol for c in us)
                for day in trading_days(since, last):
                    # a day counts as fetched only if it has bars of the symbols that lack
                    # history (bars of the others come from the daily runs)
                    if self.cache.has_day(provider.name, day, wanted):
                        continue
                    self.no_write_lock(f"the price provider ({provider.name})")
                    bars = provider.day(US, day)
                    self.cache.store_day(
                        provider.name, day, {s: bars[s] for s in symbols if s in bars}
                    )
                    out.count("price_days")
                found = [s for s in provider.splits(US, since, last) if s.symbol in symbols]
                self.cache.store_splits(provider.name, found)
                for symbol in symbols:  # mark the span as asked for from ``since``
                    self.cache.store(provider.name, symbol, [], since, last)
                for task in store.due_tasks(db, self.now(), PRICES):
                    if task.company_id in {c.id for c in symbols.values()}:
                        store.task_done(task, self.now())
            for task in store.due_tasks(db, self.now(), PRICES):
                owner = db.get(Company, task.company_id)
                if owner is None:
                    continue
                try:
                    self._history(owner, market_of(owner.exchange), since, last)
                    store.task_done(task, self.now())
                    out.count("price_histories")
                except (DataError, FetchError) as e:
                    if isinstance(e, BudgetSpent):
                        raise
                    store.task_failed(task, str(e), self.now())
                if not self.dry_run:
                    db.commit()
        except BudgetSpent:
            pass  # reported with the budgets at the end of the run
        except (FetchError, DataError) as e:
            out.partial(f"price history stopped: {e}")
        left = store.queue_length(db, PRICES)
        if left:
            out.partial(f"{left} companies still wait for their price history")
        if not self.dry_run:
            db.commit()

    def _update_fx(self, db: Session, out: Outcome) -> None:
        """The ECB's rates of the day (one request): a listing in another currency is valued
        with them, and every holding is shown in EUR."""
        self.commit(db)
        if db.scalar(select(Company.id).limit(1)) is not None:
            with suppress(BudgetSpent):
                out.counts["fx"] = self.fx.update(self.fetcher, self.now().date())

    # ------------------------------------------------------------------ the jobs

    def _preamble(self, out: Outcome) -> None:
        self._mode = universe.resolve_mode(self.params.universe.mode, self.provider.whole_market)
        if self.provider_note:
            out.lines.append(self.provider_note)
        if self.provider.name == "manual":
            out.lines.append(
                "no price source: prices are typed in and the scan ranks on fundamentals only"
            )

    def daily(self, force: bool = False, day: date | None = None) -> list[Outcome]:
        """Every session not yet done, oldest first; stops at the first one the provider does
        not have (``waiting``: the next timer slot tries again) and at a spent provider budget
        (``partial``: the session stays to do)."""
        with self.open() as db:
            done = store.done_keys(db, "daily")
        last = last_closed_session(self.now().replace(tzinfo=UTC))
        days = [day] if day else sessions_to_do(set() if force else done, last)
        outcomes: list[Outcome] = []
        for session_day in days:

            def body(db: Session, out: Outcome, d: date = session_day) -> None:
                self._preamble(out)
                companies = store.scan_list(db)
                if not companies:
                    out.lines.append("nothing to scan yet: run `contrarian backfill` first")
                    return
                if not self._collect_day(db, d, out):
                    if PROVIDER in self.budget.exhausted:
                        return  # ends ``partial`` with the budget line (see ``_run``)
                    out.status = "waiting"
                    out.lines.append(f"prices for {d.isoformat()} are not there yet: waiting")
                    return
                self._update_fx(db, out)
                # the newest session is screened with everything filed since; a session that
                # is caught up later sees what was known that day, so its history is exact
                known = self.now().date() if d == last else d
                self._offline = d != last  # caught up after downtime: alerts are collapsed
                try:
                    self._scan_all(db, companies, d, out, members=False, known=known)
                    self._sleeve_day(db, d, out, newest=d == last)
                finally:
                    self._offline = False

            outcomes.append(self._run("daily", session_day.isoformat(), body, force))
            if outcomes[-1].status in ("waiting", "failed", "busy"):
                break
            if PROVIDER in self.budget.exhausted:
                break  # no later session can be fetched today either
        if not days:
            outcomes.append(
                Outcome("daily", last.isoformat(), "skipped", lines=["every session is done"])
            )
        self.send_alerts(outcomes[-1])
        return outcomes

    def _sleeve_day(self, db: Session, day: date, out: Outcome, newest: bool) -> None:
        """The sleeve at this close: equity, peak, kill switch and the sleeve-wide alerts."""
        notes = Notes()
        usd = self.fx.per_eur(REPORTING, day) or self.signals.eurusd_fallback
        follow.sleeve_day(
            db, self.ctx(), day, usd, newest=newest, offline=self._offline, notes=notes
        )
        self.take_notes(out, notes)
        if not self.dry_run:
            db.commit()

    def weekly(self, force: bool = False) -> Outcome:
        """Universe, fundamentals, bands, a full re-screen and the gauge."""
        today = self.now().date()

        def body(db: Session, out: Outcome) -> None:
            self._preamble(out)
            self._register(db, out)
            self._reconcile(db, out)
            self._work_refresh(db, out)
            last = last_closed_session(self.now().replace(tzinfo=UTC))
            self._backfill_prices(db, DEFAULT_SINCE, last, out)
            self._update_fx(db, out)
            companies = list(db.scalars(select(Company).order_by(Company.id)))
            self._scan_all(db, companies, last, out, members=True, known=today)
            self._gauge(db, out)
            notes = Notes()
            follow.untrack_stale(db, self.ctx(), notes)
            follow.write_digest(db, self.ctx(), iso_week(today), notes)
            self.take_notes(out, notes)

        done = self._run("weekly", iso_week(today), body, force)
        self.send_alerts(done)
        return done

    def events(self, force: bool = False) -> Outcome:
        """The five-minute job: company news, new filings, the refresh queue, health. It exits
        quietly when another contrarian job holds the lock. ``force``: run every company source
        now, whatever its interval."""
        now = self.now()

        def body(db: Session, out: Outcome) -> None:
            events.run(self, db, out, force)

        done = self._run("events", now.strftime("%Y-%m-%dT%H:%M:%S"), body, force=True)
        if done.status == "failed" and not self.dry_run:
            self._watch_after_failure(done)
        self.send_alerts(done)
        return done

    def _watch_after_failure(self, out: Outcome) -> None:
        """The health check of an ``events`` run that failed before its last step: in
        its own transaction, after the failed run is recorded, so that a crashing job still
        sends its ``scanner`` alert."""
        try:
            with lock(self.signals.data_dir), self.open() as db:
                found = health.watch(db, self.ctx())
                db.commit()
        except Busy:
            return
        except Exception:  # the run's own error is what the log and the run row show
            log.warning("contrarian health check after a failed events run failed", exc_info=True)
            return
        if found:
            out.counts["alerts"] = out.counts.get("alerts", 0) + len(found)

    def news_client(self, db: Session) -> PoliteClient:
        """The polite client for the company sources and the SEC feeds: validators and
        robots.txt live in sleeve D's own cache table, inside the job's transaction."""
        client = self.fetcher.client
        client.cache = store.WebCacheStore(db)
        return client

    def _other_sent(self, ctx: Context) -> int:
        """The lines the module's other outbox sent on this sender's own day (the local day
        of HUB_TRADING_TZ): the daily cap is shared."""
        other = Outbox(self.signals.data_dir / "alerts", self.signals.max_alerts_day)
        zone = ctx.settings.zone
        start, end = outbox.day_bounds(outbox.to_local(ctx.now, zone).date(), zone)
        return other.sent_between(start, end)

    def send_alerts(self, out: Outcome | None = None, dry_run: bool = False) -> list[outbox.Sent]:
        """``alerts send``: what is due goes to ``HUB_TRADING_ALERT_CMD``, one line on stdin
        each. Ends every job; a dry run and a busy lock send nothing. The module's daily cap is
        shared: the lines its other outbox sent today count too."""
        if out is not None and (self.dry_run or out.status in ("busy", "skipped")):
            return []
        ctx = self.ctx()
        with self.open() as db:
            sent = outbox.send(
                db,
                ctx,
                command=self.signals.alert_cmd,
                runner=self.alert_runner,
                other_sent=self._other_sent(ctx),
                dry_run=dry_run or self.dry_run,
            )
            db.commit()
        if out is not None:
            for line in sent:
                out.sent[line.status] = out.sent.get(line.status, 0) + 1
        return sent

    def pull_alerts(self, lease: timedelta = outbox.LEASE) -> list[outbox.Pulled]:
        """``alerts pull``: the due lines for a sender outside the container, under the rules
        of ``alerts send``. The write lock is taken first, so two pulls never hand out the
        same line; nothing is marked sent until :meth:`ack_alerts`."""
        ctx = self.ctx()
        with self.open() as db:
            dbwrite.begin_write(db, sleep=self.sleep)
            pulled = outbox.pull(db, ctx, other_sent=self._other_sent(ctx), lease=lease)
            db.commit()
        return pulled

    def ack_alerts(self, ids: Sequence[int]) -> tuple[list[int], list[int]]:
        """``alerts ack``: the pulled lines that went out are marked sent."""
        with self.open() as db:
            done = outbox.ack(db, ids, self.now())
            db.commit()
        return done

    def backfill(
        self,
        do_universe: bool = True,
        do_fundamentals: bool = True,
        do_prices: bool = True,
        since: date | None = None,
    ) -> Outcome:
        """Universe, fundamentals and price history from nothing. Safe to stop and to re-run:
        it continues with what is still queued."""
        now = self.now()

        def body(db: Session, out: Outcome) -> None:
            self._preamble(out)
            if do_universe:
                self._register(db, out)
            if do_fundamentals:
                for company in db.scalars(select(Company).where(Company.cik.is_not(None))):
                    if company.cik not in self.funds:
                        store.enqueue(db, company.id)
                self._work_refresh(db, out)
            last = last_closed_session(now.replace(tzinfo=UTC))
            if do_prices:
                self._backfill_prices(db, since or DEFAULT_SINCE, last, out)
            self._update_fx(db, out)
            companies = list(db.scalars(select(Company).order_by(Company.id)))
            self._scan_all(db, companies, last, out, members=True, known=now.date())

        return self._run("backfill", now.strftime("%Y-%m-%dT%H:%M:%S"), body, force=True)

    def _gauge(self, db: Session, out: Outcome) -> None:
        self.commit(db)
        try:
            readings = shiller.fetch(self.fetcher)
        except BudgetSpent:
            return
        except (FetchError, DataError) as e:
            out.lines.append(f"Shiller P/E not refreshed ({e}): the old value stays")
            return
        typed = {r.month for r in store.gauge_readings(db) if r.source == "typed"}
        out.counts["gauge_months"] = store.save_gauge(
            db, [r for r in readings if r.month not in typed]
        )


# ------------------------------------------------------------------------- status


def scanner_status(
    db: Session, settings: ContrarianSettings, signals: SignalsSettings, now: datetime
) -> dict[str, Any]:
    """What the scanner last did and what it found: ``contrarian status [--json]``. Reads the
    Hub database only."""
    provider, note = settings.provider_in_use()
    runs = {}
    alive = job_running(signals.data_dir)  # a "running" row with no job behind it is stale
    for job, run in sorted(store.last_runs(db).items()):
        seconds = (run.finished_at - run.started_at).total_seconds() if run.finished_at else None
        stale = run.status == "running" and alive is False
        runs[job] = {
            "key": run.run_key,
            "status": "stale" if stale else run.status,
            "started_at": run.started_at.isoformat(timespec="seconds"),
            "duration_s": seconds,
            "counts": run.counts,
            "error": STALE_RUN if stale else run.error,
        }
    rows = store.snapshots(db)
    used = store.requests_on(db, now.date())
    g = gauge_rules.gauge(store.gauge_readings(db), now.date())
    ctx = Context(signals, settings, now)
    found = health.checks(db, ctx)
    events_run = store.last_runs(db).get("events")
    tracking: dict[str, int] = {}
    for company in newsroom.tracked(db):
        tracking[company.tracking] = tracking.get(company.tracking, 0) + 1
    return {
        "state": health.overall(found),
        "checks": [c.to_json() for c in found],
        "sources": dict((events_run.counts or {}).get("sources", {})) if events_run else {},
        "alerts": health.alert_rows(db),
        "tracked": {
            "held": len(book.held_company_ids(db)),
            "owner": tracking.get("owner", 0),
            "system": tracking.get("system", 0),
            "max": settings.params.news.max_tracked,
        },
        "as_of": max((s.as_of for _, s in rows), default=None),
        "prices": {
            "provider": provider,
            "note": note or ("Prices: typed in" if provider == "manual" else ""),
        },
        "sec_contact": bool(signals.sec_contact),
        "universe": {
            "mode": settings.params.universe.mode,
            "companies": len(rows),
            "valued": sum(1 for _, s in rows if s.valuation_status == "valued"),
            **{
                tier: sum(1 for c, s in rows if s.tier == tier and views.screened(c, s))
                for tier in screen.TIERS
            },
        },
        "funnel": views.funnel(rows),
        "queue": {
            "filings": store.queue_length(db),
            "prices": store.queue_length(db, PRICES),
        },
        "requests_today": {
            host: {"used": used.get(host, 0), "budget": limit}
            for host, limit in sorted(settings.request_budgets.items())
        },
        "runs": runs,
        "gauge": None
        if g is None
        else {
            "value": g.value,
            "month": g.month.isoformat(),
            "percentile_all": g.percentile_all,
            "percentile_recent": g.percentile_recent,
            "regime": g.regime,
            "stale": g.stale,
            "source": g.source,
            "line": gauge_rules.gauge_line(g),
        },
    }
