"""Is the scanner alive?

Rules: ``events``: no good run for 20 minutes is late, for 2 hours failing. ``daily``: a
session not done 20 hours after its close is late, two sessions failing. ``weekly``: last
week's run not done by Monday 00:00 UTC is late. An alert that failed five sends is late. A job
that has never run is ``idle`` (a new install before its timers are on).

The check runs in every ``events`` job, a failed one too (in its own transaction, after the
failed run is recorded); two runs in a row that find the same job failing send one ``scanner``
alert. Reads the Hub database only.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import alert_rules, outbox, store
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.models import Alert, Run
from homehub_trading.data.calendar import (
    NY,
    last_closed_session,
    previous_trading_day,
    session_close,
)

OK, LATE, FAILING, IDLE = "ok", "late", "failing", "idle"
ORDER = (FAILING, LATE, OK, IDLE)  # the worst state wins; idle only when nothing has run
CURSOR = "health:failing"
JOBS = ("events", "daily", "weekly")
WORDS = {"events": "the events job", "daily": "the daily scan", "weekly": "the weekly scan"}


@dataclass(frozen=True)
class Check:
    name: str
    state: str
    words: str

    def to_json(self) -> dict[str, str]:
        return {"name": self.name, "state": self.state, "words": self.words}


def iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def _good(run: Run) -> bool:
    """A run that did its work: ``ok``, or ``partial`` with something scanned or linked."""
    if run.status == "ok":
        return True
    counts = run.counts or {}
    return run.status == "partial" and bool(counts.get("scanned") or run.job == "events")


def _runs(db: Session, job: str, limit: int = 40) -> list[Run]:
    return list(
        db.scalars(select(Run).where(Run.job == job).order_by(Run.started_at.desc()).limit(limit))
    )


def _close_utc(day: date) -> datetime:
    return datetime.combine(day, session_close(day), NY).astimezone(UTC).replace(tzinfo=None)


def events_check(db: Session, ctx: Context) -> Check:
    # the run in progress (the one asking, inside an events job) is not judged yet; a crashed
    # one is closed as failed by the next run
    runs = [r for r in _runs(db, "events") if r.status != "running"]
    if not runs:
        return Check("events", IDLE, "The events job has not run yet.")
    h = ctx.params.health
    good = next((r for r in runs if _good(r)), None)
    age = ctx.now - (good.started_at if good else runs[-1].started_at)  # without one: the first
    if age <= timedelta(minutes=h.events_late_minutes):
        if good is None:
            return Check(
                "events",
                OK,
                f"Events: no good run yet (first {runs[-1].started_at:%d %b %H:%M} UTC).",
            )
        return Check("events", OK, f"Events: last run {good.started_at:%d %b %H:%M} UTC.")
    failing = age > timedelta(minutes=h.events_failing_minutes)
    last = "never" if good is None else f"{good.started_at:%d %b %H:%M} UTC"
    return Check("events", FAILING if failing else LATE, f"Events: no good run since {last}.")


def daily_check(db: Session, ctx: Context) -> Check:
    runs = _runs(db, "daily")
    if not runs:
        return Check("daily", IDLE, "The daily scan has not run yet.")
    done = {r.run_key for r in runs if _good(r)}
    first = min(r.run_key for r in runs)  # sessions before the job's first one are not its debt
    last = last_closed_session(ctx.now.replace(tzinfo=UTC))
    limit = timedelta(hours=ctx.params.health.daily_late_hours)
    overdue = [
        day
        for day in (last, previous_trading_day(last))
        if day.isoformat() not in done
        and day.isoformat() >= first
        and ctx.now > _close_utc(day) + limit
    ]
    if not overdue:
        newest = max(done, default="")
        return Check("daily", OK, f"Daily scan: done to {newest or 'no session yet'}.")
    why = next((r.error or "; ".join(r.counts.get("lines", [])) for r in runs if not _good(r)), "")
    words = f"Daily scan: the session of {overdue[0].isoformat()} is not done"
    words += f" ({why})." if why else "."
    return Check("daily", FAILING if len(overdue) > 1 else LATE, words)


def weekly_check(db: Session, ctx: Context) -> Check:
    runs = _runs(db, "weekly")
    if not runs:
        return Check("weekly", IDLE, "The weekly scan has not run yet.")
    done = {r.run_key for r in runs if _good(r)}
    monday = ctx.today - timedelta(days=ctx.today.weekday())
    owed = iso_week(monday - timedelta(days=1))  # the week that ended last Sunday
    first = min(r.started_at for r in runs)
    if owed in done or iso_week(ctx.today) in done or first.date() >= monday:
        return Check("weekly", OK, f"Weekly scan: done for {max(done, default='no week yet')}.")
    return Check("weekly", LATE, f"Weekly scan: {owed} was not done by Monday.")


def alerts_check(db: Session) -> Check:
    failed = outbox.failed(db)
    if not failed:
        return Check("alerts", OK, "Alerts: none failed.")
    return Check("alerts", LATE, f"Alerts: {len(failed)} could not be sent (5 tries each).")


def checks(db: Session, ctx: Context) -> list[Check]:
    return [events_check(db, ctx), daily_check(db, ctx), weekly_check(db, ctx), alerts_check(db)]


def overall(found: list[Check]) -> str:
    states = {c.state for c in found if c.name in JOBS}
    if states == {IDLE}:
        return IDLE
    every = {c.state for c in found} - {IDLE}
    return next((state for state in ORDER if state in every), OK)


def watch(db: Session, ctx: Context) -> list[Alert]:
    """The health check of an ``events`` run. A job found failing twice in a row sends the
    ``scanner`` alert, once for that failure (the key carries when it began)."""
    try:
        before: dict[str, str] = json.loads(store.get_cursor(db, CURSOR) or "{}")
    except ValueError:
        before = {}
    now: dict[str, str] = {}
    sent: list[Alert] = []
    for check in checks(db, ctx):
        if check.state != FAILING:
            continue
        since = before.get(check.name)
        now[check.name] = since or ctx.now.isoformat(timespec="minutes")
        if since is None:
            continue  # first sighting: wait for the next run to confirm it
        what = f"{WORDS.get(check.name, check.name)} failed twice"
        # "... not done (HTTP (403))." -> "HTTP (403)": only the wrapper's own ")." goes
        why = check.words.partition("(")[2].removesuffix(".").removesuffix(")")
        draft = alert_rules.draft(
            "scanner", alert_rules.scanner(what, why), f"{check.name}:{since}"
        )
        alert = outbox.add(db, draft, ctx)
        if alert is not None:
            sent.append(alert)
    store.set_cursor(db, CURSOR, json.dumps(now, sort_keys=True))
    return sent


def alert_rows(db: Session, limit: int = 20) -> list[dict[str, Any]]:
    return [
        {
            "id": a.id,
            "kind": a.kind,
            "text": a.text,
            "status": a.status,
            "priority": a.priority,
            "essential": a.essential,
            "created_at": a.created_at.isoformat(timespec="seconds"),
            "not_before": a.not_before.isoformat(timespec="seconds"),
            "sent_at": a.sent_at.isoformat(timespec="seconds") if a.sent_at else None,
            "attempts": a.attempts,
        }
        for a in outbox.history(db, limit)
    ]
