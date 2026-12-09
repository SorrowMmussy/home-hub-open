"""Record what the spider does, step by step, for the live crawl view.

One run writes ``run-start``, then per source ``source-start``, its ``request`` rows and a
``source-end`` row, then ``run-end``. Only the newest :data:`KEEP_RUNS` runs are kept, plus
each source's most recent real fetch (see :func:`sweep`): a 6-hour source is "not due" in
dozens of runs in a row, and the page must still show what it last read.

Writes go through their own short sessions. ``request`` rows are buffered and written when the
source ends: during a fetch the spider's per-source transaction may hold SQLite's write lock,
so a second connection must not write then. Any database error is logged once and switches the
recorder off; recording never breaks a crawl.

Privacy: requests are stored as host + path only (see :class:`~homehub_trading.http.RequestRecord`)
and every reason text has the query string and fragment cut from any URL inside it.
"""

import logging
import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, func, not_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.http import RequestRecord
from homehub_trading.models import REASON_MAX, CrawlEvent, utcnow
from homehub_trading.spider import SourceReport

log = logging.getLogger(__name__)

KEEP_RUNS = 50
STALE_AFTER = timedelta(minutes=15)  # a run with no end and no event for this long is dead
SWEEP_MAX_AGE = timedelta(days=7)  # a source that fetched nothing for this long leaves the sweep
NOT_DUE = "min-interval"  # reason prefix of a source skipped because it ran recently
_URL_TAIL = re.compile(r"(https?://[^\s?#]*)[?#]\S*", re.IGNORECASE)
_SPACES = re.compile(r"\s+")


def scrub(text: str | None) -> str | None:
    """Plain, short reason text: no query strings or fragments, one line, capped."""
    if not text:
        return None
    cleaned = _SPACES.sub(" ", _URL_TAIL.sub(r"\1", text)).strip()
    return cleaned[:REASON_MAX] or None


def _source_outcome(report: SourceReport) -> tuple[str, str | None]:
    if report.status in ("ok", "not-modified"):
        return report.status, None
    if report.status == "skipped":
        if report.error:
            return "skipped", report.error
        if report.next_due is not None:
            return "skipped", f"min-interval · next due {report.next_due:%H:%M} UTC"
        return "skipped", "min-interval"
    if (report.error or "").startswith("robots.txt disallows"):
        return "skipped", "robots.txt"
    return "failed", report.error


class CrawlRecorder:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        now: Callable[[], datetime] = utcnow,
        keep_runs: int = KEEP_RUNS,
    ) -> None:
        self.session_factory = session_factory
        self.now = now
        self.keep_runs = max(1, keep_runs)
        self.run_id = uuid.uuid4().hex
        self.enabled = True
        self._source = ""
        self._source_started: datetime | None = None
        self._buffer: list[CrawlEvent] = []

    # ------------------------------------------------------------------- writing

    def _event(self, kind: str, source: str = "", **values: object) -> CrawlEvent:
        return CrawlEvent(run_id=self.run_id, ts=self.now(), kind=kind, source=source, **values)

    def _write(self, events: Sequence[CrawlEvent], prune: bool = False) -> None:
        if not self.enabled or not events:
            return
        try:
            with self.session_factory() as db:
                db.add_all(events)
                db.flush()
                if prune:
                    prune_runs(db, self.keep_runs)
                db.commit()
        except Exception:
            self.enabled = False
            log.warning("crawl log disabled for this run: could not write", exc_info=True)

    # ----------------------------------------------------------------- the hooks

    def start(self, source_names: Sequence[str], force: bool) -> None:
        self._write(
            [
                self._event(
                    "run-start",
                    outcome="forced" if force else "scheduled",
                    planned=list(source_names),
                )
            ],
            prune=True,
        )

    def source_started(self, name: str) -> None:
        self._source = name
        self._source_started = self.now()
        self._buffer = []
        self._write([self._event("source-start", name)])

    def on_request(self, record: RequestRecord) -> None:
        if not self.enabled:
            return
        self._buffer.append(
            self._event(
                "request",
                self._source,
                host=record.host[:255],
                path=record.path[:500],
                status=record.status,
                outcome=record.outcome,
                duration_ms=record.duration_ms,
            )
        )

    def source_finished(self, report: SourceReport) -> None:
        outcome, reason = _source_outcome(report)
        duration = None
        if self._source_started is not None:
            duration = max(0, round((self.now() - self._source_started).total_seconds() * 1000))
        end = self._event(
            "source-end",
            report.source,
            outcome=outcome,
            reason=scrub(reason),
            items_new=report.new,
            items_updated=report.updated,
            items_seen=report.fetched,
            duration_ms=duration,
        )
        events, self._buffer = [*self._buffer, end], []
        self._source, self._source_started = "", None
        self._write(events)

    def finish(self) -> None:
        events, self._buffer = [*self._buffer, self._event("run-end")], []
        self._write(events)


# ------------------------------------------------------------------------- queries


def prune_runs(db: Session, keep: int = KEEP_RUNS, now: datetime | None = None) -> int:
    """Delete every event of runs older than the newest ``keep`` runs, except each source's
    last real fetch (what :func:`sweep` shows). Returns rows deleted."""
    keep_ids = select(CrawlEvent.run_id).where(CrawlEvent.kind == "run-start")
    keep_ids = keep_ids.order_by(CrawlEvent.id.desc()).limit(keep)
    kept = set(db.scalars(keep_ids))
    if not kept:
        return 0
    fetches = sweep(db, now)
    spared = {e.id for fetch in fetches for e in fetch.events}
    spared.update(f.last_ok.id for f in fetches if f.last_ok is not None)
    stmt = delete(CrawlEvent).where(CrawlEvent.run_id.not_in(kept))
    if spared:
        stmt = stmt.where(CrawlEvent.id.not_in(spared))
    result = db.execute(stmt.execution_options(synchronize_session=False))
    return int(getattr(result, "rowcount", 0) or 0)


@dataclass(frozen=True)
class SweepFetch:
    """The most recent real fetch of one source."""

    source: str
    events: list[CrawlEvent]  # source-start, its requests, source-end (oldest first)
    last_ok: CrawlEvent | None  # the newest source-end that read content (outcome "ok")

    @property
    def end(self) -> CrawlEvent:
        return self.events[-1]


def _real_end() -> ColumnElement[bool]:
    """A ``source-end`` that says something about the source: anything but "not due yet"."""
    not_due = and_(CrawlEvent.outcome == "skipped", CrawlEvent.reason.like(f"{NOT_DUE}%"))
    return and_(CrawlEvent.kind == "source-end", CrawlEvent.source != "", not_(not_due))


def _newest_per_source(db: Session, *where: ColumnElement[bool]) -> list[CrawlEvent]:
    newest = select(func.max(CrawlEvent.id)).where(*where).group_by(CrawlEvent.source)
    return list(db.scalars(select(CrawlEvent).where(CrawlEvent.id.in_(newest))))


def sweep(db: Session, now: datetime | None = None) -> list[SweepFetch]:
    """Per source, its most recent *real* fetch: the newest attempt that was not skipped as
    "not due" (so: ok, not modified, failed, or refused by robots.txt / a missing key), with
    the requests it made. Oldest fetch first. Sources silent for :data:`SWEEP_MAX_AGE` are
    left out."""
    oldest = (now or utcnow()) - SWEEP_MAX_AGE
    ends = [e for e in _newest_per_source(db, _real_end()) if e.ts >= oldest]
    if not ends:
        return []
    ok_ends = _newest_per_source(db, _real_end(), CrawlEvent.outcome == "ok")
    last_ok = {e.source: e for e in ok_ends}
    # One query for every fetch's rows: same run, same source, up to its end.
    rows = db.scalars(
        select(CrawlEvent)
        .where(
            or_(
                *(
                    and_(
                        CrawlEvent.run_id == end.run_id,
                        CrawlEvent.source == end.source,
                        CrawlEvent.id <= end.id,
                    )
                    for end in ends
                )
            )
        )
        .order_by(CrawlEvent.id)
    )
    by_source: dict[str, list[CrawlEvent]] = {end.source: [] for end in ends}
    for row in rows:
        group = by_source[row.source]
        if row.kind == "source-start":
            group.clear()  # a source that ran twice in one run: keep its last attempt
        group.append(row)
    fetches = [
        SweepFetch(end.source, by_source[end.source], last_ok.get(end.source)) for end in ends
    ]
    return sorted(fetches, key=lambda f: f.end.id)


def latest_run_id(db: Session) -> str | None:
    return db.scalar(
        select(CrawlEvent.run_id)
        .where(CrawlEvent.kind == "run-start")
        .order_by(CrawlEvent.id.desc())
        .limit(1)
    )


def run_events(db: Session, run_id: str) -> list[CrawlEvent]:
    return list(
        db.scalars(select(CrawlEvent).where(CrawlEvent.run_id == run_id).order_by(CrawlEvent.id))
    )


def is_running(db: Session, run_id: str, now: datetime | None = None) -> bool:
    """No ``run-end`` yet and the newest event is younger than :data:`STALE_AFTER`."""
    ended = db.scalar(
        select(func.count())
        .select_from(CrawlEvent)
        .where(CrawlEvent.run_id == run_id, CrawlEvent.kind == "run-end")
    )
    if ended:
        return False
    newest = db.scalar(select(func.max(CrawlEvent.ts)).where(CrawlEvent.run_id == run_id))
    return newest is not None and (now or utcnow()) - newest < STALE_AFTER


def latest_run(db: Session) -> tuple[str, list[CrawlEvent], bool] | None:
    """The newest run: its id, its events (oldest first) and whether it is still running."""
    run_id = latest_run_id(db)
    if run_id is None:
        return None
    return run_id, run_events(db, run_id), is_running(db, run_id)


def events_after(db: Session, after_id: int, limit: int = 500) -> list[CrawlEvent]:
    """Events of any run with an id above ``after_id``, oldest first."""
    return list(
        db.scalars(
            select(CrawlEvent).where(CrawlEvent.id > after_id).order_by(CrawlEvent.id).limit(limit)
        )
    )
