"""The ``events`` job, every five minutes after the spider:

1. run the company sources that are due (filings, GDELT, the optional provider) and read the
   spider's new stories since the cursor: match, tag, link, open or extend thesis checks;
2. read the SEC's XBRL feed (every 15 minutes) and, once a day, the daily form index: queue a
   refresh for each scanned company that filed a report;
3. work the queue, at most 20 companies a run: fetch the facts, re-value, re-screen, apply the
   stage changes at the last known price;
4. check the scanner's own health.

News never moves a number: steps 1 and 4 write stories, checks, proposals and alerts only; a
valuation changes in step 3, from a filing.

The spider's tables are read, never written: its stories are linked from ``company_news``, and
its run log tells the GDELT source when to keep out of the way.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from homehub_trading.contrarian import book, filings, health, newsroom, research, sources, store
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.filings import Filed, Sec
from homehub_trading.contrarian.follow import Notes
from homehub_trading.contrarian.models import Company, Snapshot
from homehub_trading.contrarian.net import BudgetSpent
from homehub_trading.data.calendar import last_closed_session, trading_days
from homehub_trading.http import FetchError, PoliteClient, redact
from homehub_trading.parsers import ParseError
from homehub_trading.sources.base import SourceSkipped

if TYPE_CHECKING:
    from homehub_trading.contrarian.jobs import Outcome, Scanner

NEWS_CURSOR = "news:last_id"
XBRL_CURSOR = "sec:xbrl"  # when the feed was last read
XBRL_SEEN = "sec:xbrl:seen"  # the newest feed entry acted on
INDEX_CURSOR = "sec:index"  # the newest day whose form index was read
INDEX_CATCH_UP = 5  # days of form index one run reads at most
FAILURE_RETRY = timedelta(minutes=15)
GDELT_SLOT = "source:company-gdelt:slot"  # the number of the last clock slot asked
GDELT_SLOT_LAG = 2  # slots a late run may still catch up on
ERROR_MAX = 200


def _research(db: Session, ctx: Context, done: Sequence[newsroom.Linked]) -> None:
    """A major thesis check opened on a held company asks for a research note,
    while that step is on. The note is reading material: nothing reads it back."""
    for linked in done:
        for flag in linked.opened:
            if flag.severity == "major" and book.open_position(db, flag.company_id) is not None:
                company = db.get(Company, flag.company_id)
                if company is not None:
                    research.request_quietly(db, ctx, company, "thesis_check")


def _time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _due(db: Session, name: str, every: timedelta, now: datetime) -> bool:
    last = _time(store.get_cursor(db, name))
    return last is None or now - last >= every


def _gdelt_slot(
    db: Session, source: sources.CompanyGdelt, now: datetime, force: bool
) -> int | None:
    """The clock slot whose groups ``company-gdelt`` asks for now, or ``None`` when its slot
    is done (the rotation is a pure function of the slot).

    Once per 15-minute slot, and in order: a run that could not ask (the spider was busy, the
    job did not run) leaves its slot pending, and the next run asks that slot's groups before
    the current one's. At most :data:`GDELT_SLOT_LAG` slots behind, so a group is asked again
    within 75 + 45 minutes, inside the 2-hour lookback; after a longer gap the oldest pending
    slots are given up."""
    current = sources.slot_number(now, source.slot)
    raw = store.get_cursor(db, GDELT_SLOT)
    done = int(raw) if raw.isdigit() else None
    if done is None or done >= current:
        return current if done is None or force else None
    return max(done + 1, current - GDELT_SLOT_LAG)


def _previous_sources(db: Session) -> dict[str, Any]:
    """What the last events run knew about each company source: carried over for the sources
    that are not due in this run."""
    last = store.last_runs(db).get("events")
    return dict((last.counts or {}).get("sources", {})) if last is not None else {}


def run_sources(
    scanner: "Scanner",
    db: Session,
    ctx: Context,
    client: PoliteClient,
    companies: Sequence[Company],
    out: "Outcome",
    notes: Notes,
    force: bool,
) -> None:
    """Step 1, first half: the company sources that are due."""
    report = _previous_sources(db)
    news = ctx.params.news
    found = sources.company_sources(
        [newsroom.as_target(c) for c in companies],
        sec_contact=scanner.signals.sec_contact,
        spider_state=lambda: sources.spider_state(db, ctx.now),
        news_provider=news.company_news,
        news_key=scanner.settings.company_news_key(),
    )
    by_id = {c.id: c for c in companies}
    for source in found:
        scanner.commit(db)  # the last source's writes (a failure's cursor too), before a request
        cursor = f"source:{source.name}"
        if not companies:
            report.pop(source.name, None)
            continue
        slot: int | None = None
        if isinstance(source, sources.CompanyGdelt):
            slot = _gdelt_slot(db, source, ctx.now, force)
            if slot is None:
                continue
            source.ask_slot = slot
        elif not force and not _due(db, cursor, source.min_interval, ctx.now):
            continue
        row: dict[str, Any] = {"at": ctx.now.isoformat(timespec="seconds"), "items": 0, "new": 0}
        try:
            batch = source.fetch(client, ctx.now)
        except SourceSkipped as e:
            row.update(status="skipped", note=str(e)[:ERROR_MAX])
            if str(e) == sources.NO_CONTACT:
                out.partial(str(e))
            report[source.name] = row
            continue
        except BudgetSpent:
            row.update(status="skipped", note="request budget spent")
            report[source.name] = row
            continue
        except (FetchError, ParseError) as e:
            row.update(status="failed", error=redact(str(e))[:ERROR_MAX])
            report[source.name] = row
            retry = ctx.now - max(source.min_interval - FAILURE_RETRY, timedelta(0))
            store.set_cursor(db, cursor, retry.isoformat(timespec="seconds"))
            out.count("sources_failed")
            continue
        stories = batch.stories if isinstance(batch, sources.CompanyBatch) else []
        linked = 0
        for story in stories:
            done = newsroom.store_story(db, ctx, story, companies)
            linked += len(done)
            _research(db, ctx, done)
            for item in done:
                notes.alert(item.alerts)
                notes.count("checks", len(item.opened))
            if story.origin == "filing" and done and story.form in filings.REPORT_FORMS:
                filer = by_id.get(story.company_ids[0])
                if filer is not None and store.enqueue(db, filer.id):
                    out.count("queued")
        row.update(
            status="not-modified" if batch.not_modified else "ok", items=len(stories), new=linked
        )
        if isinstance(batch, sources.CompanyBatch):
            row["requests"] = batch.requests
            if batch.note:
                row["note"] = batch.note[:ERROR_MAX]
            if batch.errors:
                row["errors"] = len(batch.errors)
                row["error"] = next(iter(batch.errors.values()))[:ERROR_MAX]
        report[source.name] = row
        store.set_cursor(db, cursor, ctx.now.isoformat(timespec="seconds"))
        if slot is not None:
            store.set_cursor(db, GDELT_SLOT, str(slot))
        out.count("stories", linked)
        scanner.commit(db)
    out.counts["sources"] = report


def link_spider(
    db: Session, ctx: Context, companies: Sequence[Company], out: "Outcome", notes: Notes
) -> None:
    """Step 1, second half: every new story of the spider is matched against the tracked
    companies and linked. Nothing is fetched and the spider's rows are not changed."""
    raw = store.get_cursor(db, NEWS_CURSOR)
    written, cursor = newsroom.link_feed(db, ctx, int(raw) if raw.isdigit() else None, companies)
    _research(db, ctx, written)
    for done in written:
        notes.alert(done.alerts)
        notes.count("checks", len(done.opened))
    store.set_cursor(db, NEWS_CURSOR, str(cursor))
    out.count("stories", len(written))


def _queue_filers(scanner: "Scanner", db: Session, filed: Sequence[Filed], out: "Outcome") -> None:
    """Queue a refresh for each scanned company that filed a report its stored facts lack."""
    by_cik = {c.cik: c for c in store.scan_list(db) if c.cik}
    for f in filed:
        company = by_cik.get(f.cik)
        if company is None:
            continue
        info = scanner.funds.info(f.cik)
        have = date.fromisoformat(info["newest_filed"]) if info and info["newest_filed"] else None
        if (have is None or f.filed > have) and store.enqueue(db, company.id):
            out.count("queued")


def read_sec(scanner: "Scanner", db: Session, ctx: Context, sec: Sec, out: "Outcome") -> None:
    """Step 2: the XBRL feed every 15 minutes, the daily form index once a day (complete: it
    fills any gap the feed left). Never the "latest filings" pages under ``/cgi-bin/``."""
    every = timedelta(minutes=ctx.params.news.feed_minutes)
    if _due(db, XBRL_CURSOR, every, ctx.now):
        try:
            feed = sec.xbrl_feed()
        except BudgetSpent:
            return
        except (FetchError, ParseError) as e:
            out.lines.append(f"SEC XBRL feed not read: {redact(str(e))[:ERROR_MAX]}")
        else:
            seen = _time(store.get_cursor(db, XBRL_SEEN))
            fresh = [f for f in feed if seen is None or (f.published and f.published > seen)]
            _queue_filers(scanner, db, fresh, out)
            newest = max((f.published for f in feed if f.published), default=seen)
            if newest is not None:
                store.set_cursor(db, XBRL_SEEN, newest.isoformat(timespec="seconds"))
            store.set_cursor(db, XBRL_CURSOR, ctx.now.isoformat(timespec="seconds"))
            out.count("feed_entries", len(fresh))
    scanner.commit(db)  # each step is written before the next request
    last = last_closed_session(ctx.now.replace(tzinfo=UTC))
    if last >= ctx.today:  # the index of a day is published that evening: read it the day after
        last = trading_days(last - timedelta(days=7), last - timedelta(days=1))[-1]
    raw = store.get_cursor(db, INDEX_CURSOR)
    done_to = date.fromisoformat(raw) if raw else None
    days = [last] if done_to is None else trading_days(done_to + timedelta(days=1), last)
    for day in days[-INDEX_CATCH_UP:]:
        try:
            _queue_filers(scanner, db, sec.form_index(day), out)
        except BudgetSpent:
            return
        except (FetchError, ParseError) as e:
            out.lines.append(
                f"SEC form index of {day.isoformat()} not read: {redact(str(e))[:ERROR_MAX]}"
            )
            return
        store.set_cursor(db, INDEX_CURSOR, day.isoformat())
        out.count("index_days")
        scanner.commit(db)


def work_queue(scanner: "Scanner", db: Session, ctx: Context, sec: Sec, out: "Outcome") -> None:
    """Step 3: at most 20 companies a run. Each is its own transaction."""
    scanner.commit(db)
    limit = ctx.params.news.refreshes_per_run
    last = last_closed_session(ctx.now.replace(tzinfo=UTC))
    for task in store.due_tasks(db, ctx.now, limit=limit):
        company = db.get(Company, task.company_id)
        if company is None:
            store.task_done(task, ctx.now)
            continue
        try:
            scanner.refresh(db, company, sec)
        except BudgetSpent:
            break
        except (FetchError, ParseError) as e:
            store.task_failed(task, redact(str(e)), ctx.now)
            out.count("refresh_failed")
        else:
            store.task_done(task, ctx.now)
            out.count("refreshed")
            snapshot = db.get(Snapshot, company.id)
            day = snapshot.as_of if snapshot is not None else last
            scanner.scan(db, company, day, out, members=False, known=ctx.today)
        scanner.commit(db)
    left = store.queue_length(db)
    if left:
        out.lines.append(f"{left} companies still wait for their filings")


def run(scanner: "Scanner", db: Session, out: "Outcome", force: bool = False) -> None:
    """The body of one events run (inside the job's lock and run row)."""
    ctx = scanner.ctx()
    notes = Notes()
    companies = newsroom.tracked(db)
    client = scanner.news_client(db)
    run_sources(scanner, db, ctx, client, companies, out, notes, force)
    link_spider(db, ctx, companies, out, notes)
    if not scanner.dry_run:
        db.commit()
    if store.scan_list(db):
        sec = scanner.sec(out)
        if sec is not None:
            read_sec(scanner, db, ctx, sec, out)
            if not scanner.dry_run:
                db.commit()
            work_queue(scanner, db, ctx, sec, out)
    elif not scanner.signals.sec_contact:
        out.lines.append(sources.NO_CONTACT)
    notes.alert(health.watch(db, ctx))
    scanner.take_notes(out, notes)
