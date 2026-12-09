"""Sleeve D's alert outbox: a table, written in the transaction of the change that
causes an alert, so a crash can neither lose a line nor repeat it.

:func:`add` writes a line (once per key). :func:`send` pipes what is due to
``HUB_TRADING_ALERT_CMD``, one line on stdin each, as the module's other outbox does: the
module holds no Telegram token. When the sender lives outside the container (a script on
the host), :func:`pull` hands the due lines out and :func:`ack` marks the ones delivered.
Quiet hours, the daily cap and the "N more" line are decided by :mod:`.alert_rules`
(:func:`plan` applies them for both); this file reads the clock's zone, counts and stores.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import alert_rules
from homehub_trading.contrarian.alert_rules import Draft
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.models import Alert
from homehub_trading.models import ERROR_MAX

Runner = Callable[[str, str], bool]  # (command, text) -> sent
KEY_MAX = 120
TEXT_MAX = 900  # as the module's other outbox


def to_local(utc: datetime, zone: ZoneInfo) -> datetime:
    """Naive UTC -> naive local time in ``zone``."""
    return utc.replace(tzinfo=UTC).astimezone(zone).replace(tzinfo=None)


def to_utc(local: datetime, zone: ZoneInfo) -> datetime:
    """Naive local time in ``zone`` -> naive UTC (daylight saving handled by the zone)."""
    return local.replace(tzinfo=zone).astimezone(UTC).replace(tzinfo=None)


def exists(db: Session, key: str) -> bool:
    return db.scalar(select(Alert.id).where(Alert.key == key[:KEY_MAX])) is not None


def add(db: Session, draft: Draft, ctx: Context) -> Alert | None:
    """Write an alert in the caller's transaction. ``None`` when its key is there already: the
    same cause never alerts twice. A line made in the quiet hours waits for the morning."""
    if exists(db, draft.key):
        return None
    a, zone = ctx.params.alerts, ctx.settings.zone
    wait = alert_rules.send_time(to_local(ctx.now, zone), a.quiet_start, a.quiet_end)
    row = Alert(
        key=draft.key[:KEY_MAX],
        kind=draft.kind,
        priority=draft.priority,
        essential=draft.essential,
        company_id=draft.company_id,
        text=draft.text[:TEXT_MAX],
        created_at=ctx.now,
        not_before=to_utc(wait, zone),
    )
    db.add(row)
    db.flush()
    return row


def newest(db: Session, kind: str, company_id: int | None, key_prefix: str = "") -> Alert | None:
    """The newest alert of a kind for a company (and, when given, with this key prefix)."""
    query = select(Alert).where(Alert.kind == kind).order_by(Alert.id.desc()).limit(1)
    if company_id is not None:
        query = query.where(Alert.company_id == company_id)
    if key_prefix:
        query = query.where(Alert.key.startswith(key_prefix, autoescape=True))
    return db.scalars(query).first()


def history(db: Session, limit: int = 20) -> list[Alert]:
    return list(db.scalars(select(Alert).order_by(Alert.id.desc()).limit(limit)))


def day_bounds(local_day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """The UTC start and end of a local day."""
    start = to_utc(datetime.combine(local_day, time(0, 0)), zone)
    return start, to_utc(datetime.combine(local_day + timedelta(days=1), time(0, 0)), zone)


def sent_on(db: Session, local_day: date, zone: ZoneInfo) -> list[Alert]:
    """The lines that went out on a local day."""
    start, end = day_bounds(local_day, zone)
    return list(
        db.scalars(
            select(Alert).where(Alert.status == "sent", Alert.sent_at >= start, Alert.sent_at < end)
        )
    )


def sent_count(db: Session, now: datetime, zone: ZoneInfo) -> int:
    """How many contrarian lines went out today: what the module's other sender is told."""
    return len(sent_on(db, to_local(now, zone).date(), zone))


def failed(db: Session) -> list[Alert]:
    return list(db.scalars(select(Alert).where(Alert.status == "failed").order_by(Alert.id)))


@dataclass(frozen=True)
class Sent:
    text: str
    kind: str
    status: str  # sent, failed, printed, suppressed, stale, waiting


@dataclass
class Plan:
    """What the rules make of the pending lines now (nothing is changed yet)."""

    stale: list[Alert]
    waiting: list[Alert]  # due, but in the quiet hours
    queue: list[Alert]  # to go out now, in order; may end with a new "N more" line
    hold: list[Alert]  # over the daily cap: suppressed
    more: Alert | None  # the "N more" line, not yet added to the session


def plan(db: Session, ctx: Context, other_sent: int = 0) -> Plan:
    """Apply the rules of 5.4 to the pending lines: stale after 3 days, quiet hours, the daily
    cap shared with the module's other outbox (``other_sent``: its lines of today) and the
    "N more" line. Reads only: the caller marks what it does."""
    a, zone, now = ctx.params.alerts, ctx.settings.zone, ctx.now
    pending = list(db.scalars(select(Alert).where(Alert.status == "pending").order_by(Alert.id)))
    fresh = now - timedelta(days=a.stale_days)
    stale = [r for r in pending if r.created_at < fresh]
    local = to_local(now, zone)
    due = [r for r in pending if r.created_at >= fresh and r.not_before <= now]
    if alert_rules.in_quiet_hours(local, a.quiet_start, a.quiet_end):
        return Plan(stale, due, [], [], None)
    today = sent_on(db, local.date(), zone)
    more_key = alert_rules.key("more", None, local.date().isoformat())
    batch = alert_rules.cap_batch(
        [alert_rules.Line(r.id, r.priority, r.essential, r.created_at) for r in due],
        sent_plain=sum(1 for r in today if not r.essential),  # the "more" line takes a place
        sent_module=len(today) + other_sent,
        cap=a.max_per_day,
        module_cap=ctx.signals.max_alerts_day,
        more_sent=exists(db, more_key),
    )
    by_id = {r.id: r for r in due}
    queue = [by_id[i] for i in batch.send]
    extra = None
    if batch.more:
        line = alert_rules.draft("more", alert_rules.more(batch.more), local.date().isoformat())
        extra = Alert(
            key=line.key,
            kind="more",
            priority=line.priority,
            essential=False,
            text=line.text,
            created_at=now,
            not_before=now,
            attempts=0,
        )
        queue.append(extra)
    return Plan(stale, [], queue, [by_id[i] for i in batch.hold], extra)


def _settle(db: Session, p: Plan) -> None:
    """Mark the stale and the held-back lines and add the "N more" line."""
    for row in p.stale:
        row.status = "stale"
    for row in p.hold:
        row.status = "suppressed"
    if p.more is not None:
        db.add(p.more)


def send(
    db: Session,
    ctx: Context,
    *,
    command: str,
    runner: Runner,
    other_sent: int = 0,
    dry_run: bool = False,
) -> list[Sent]:
    """Send what is due. ``other_sent``: the lines the module's other outbox sent today (the
    daily cap is shared). Without a command, or in a dry run, lines are only printed and
    nothing is marked. A failed send stays pending and is tried again by the next run; after
    five failures the line is marked failed and shows in the scanner's health. The command
    runs before anything is written: no write transaction is open while it waits."""
    a, now = ctx.params.alerts, ctx.now
    live = bool(command) and not dry_run
    p = plan(db, ctx, other_sent)
    out = [Sent(r.text, r.kind, "stale") for r in p.stale]
    out += [Sent(r.text, r.kind, "waiting") for r in p.waiting]
    if not live:
        out += [Sent(r.text, r.kind, "printed") for r in p.queue]
        return out + [Sent(r.text, r.kind, "suppressed") for r in p.hold]
    for row in p.queue:
        if runner(command, row.text):
            row.status, row.sent_at, row.error = "sent", now, None
            out.append(Sent(row.text, row.kind, "sent"))
            continue
        row.attempts = (row.attempts or 0) + 1
        row.error = "the alert command failed"[:ERROR_MAX]
        if row.attempts >= a.max_attempts:
            row.status = "failed"
        out.append(Sent(row.text, row.kind, "failed"))
    _settle(db, p)
    db.flush()
    return out + [Sent(r.text, r.kind, "suppressed") for r in p.hold]


# ------------------------------------------------------------- pull and ack (host sender)

LEASE = timedelta(minutes=10)
PULLED = "pulled, not confirmed"


@dataclass(frozen=True)
class Pulled:
    id: int
    kind: str
    priority: int
    essential: bool
    text: str

    def to_json(self) -> dict[str, object]:
        return {
            "id": self.id,
            "kind": self.kind,
            "priority": self.priority,
            "essential": self.essential,
            "text": self.text,
        }


def pull(
    db: Session, ctx: Context, *, other_sent: int = 0, lease: timedelta = LEASE
) -> list[Pulled]:
    """Hand what is due to a sender outside the container (``alerts pull``), under the same
    rules as :func:`send`. Nothing is marked sent: the caller confirms each line it delivered
    with :func:`ack`. A pulled line is not handed out again for ``lease``; one that is never
    confirmed comes back after it, as a failed send does, and after five pulls it is marked
    failed. The caller should hold the write lock (two pulls must not see the same lines)."""
    a, now = ctx.params.alerts, ctx.now
    p = plan(db, ctx, other_sent)
    _settle(db, p)
    db.flush()  # the "N more" line gets its id
    out: list[Pulled] = []
    for row in p.queue:
        if (row.attempts or 0) >= a.max_attempts:
            row.status = "failed"  # five pulls, never confirmed
            row.error = "pulled five times, never confirmed"[:ERROR_MAX]
            continue
        row.attempts = (row.attempts or 0) + 1
        row.error, row.not_before = PULLED, now + lease
        out.append(Pulled(row.id, row.kind, row.priority, bool(row.essential), row.text))
    db.flush()
    return out


def ack(db: Session, ids: Sequence[int], now: datetime) -> tuple[list[int], list[int]]:
    """Mark the lines a sender outside the container delivered as sent. Returns (confirmed,
    unknown ids). Confirming a line twice changes nothing; a line marked failed meanwhile is
    still marked sent (it did go out)."""
    done: list[int] = []
    unknown: list[int] = []
    for i in ids:
        row = db.get(Alert, i)
        if row is None:
            unknown.append(i)
            continue
        if row.status != "sent":
            row.status, row.sent_at, row.error = "sent", now, None
        done.append(i)
    db.flush()
    return done, unknown
