"""What a scan does next for the companies the owner holds or watches: the stage of each
company at the session's price, thesis breaks, reminders and the take-profit check; then the
sleeve's day (its value, its peak, the kill switch, large positions, open tranches); and on
Saturday the names the system lets go and the digest.

The jobs (:mod:`.jobs`) call these with what they computed from the filings and the bars; this
file writes the consequences in the job's transaction, so a session's stage changes and its
alerts are stored together or not at all.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import (
    actions,
    alert_rules,
    book,
    digest,
    lifecycle,
    newsroom,
    outbox,
    research,
    stages,
    store,
)
from homehub_trading.contrarian import gauge as gauge_rules
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.lifecycle import Break
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    Run,
    Snapshot,
    SplitEvent,
    StageEvent,
    ValuationVersion,
)
from homehub_trading.data.bars import BarSeries

OFFLINE_LOOKBACK = timedelta(days=30)
# Keys of a snapshot's extras that the stages and the news own: a scan keeps them.
KEPT_EXTRAS = ("signal", "thesis_break", "stop_breaches", "results_out", "tierless_since")


@dataclass
class Notes:
    """What a job reports about its follow-ups: counts and the lines of ``--dry-run``."""

    counts: dict[str, int] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)

    def count(self, name: str, n: int = 1) -> None:
        if n:
            self.counts[name] = self.counts.get(name, 0) + n

    def stage(self, company: Company, events: Sequence[StageEvent]) -> None:
        for e in events:
            before = f"{e.from_stage or '-'}{f' ({e.from_reason})' if e.from_reason else ''}"
            after = f"{e.to_stage or '-'}{f' ({e.reason})' if e.reason else ''}"
            self.changes.append(f"{company.symbol}: stage {before} -> {after} ({e.cause})")
        self.count("stage_changes", len(events))

    def alert(self, alerts: Sequence[Alert | None]) -> None:
        made = [a for a in alerts if a is not None]
        self.changes += [f"alert {a.kind}: {a.text}" for a in made]
        self.count("alerts", len(made))


def kept_extras(before: Snapshot | None) -> dict[str, Any]:
    """The extras a scan must carry over from the snapshot it replaces."""
    if before is None:
        return {}
    return {k: v for k, v in (before.extras or {}).items() if k in KEPT_EXTRAS}


def tierless_since(before: Snapshot | None, tier: str | None, day: date) -> str | None:
    """The day a company left every tier (kept while it stays out): what lets the system
    untrack a name after four weeks."""
    if tier is not None:
        return None
    was = (before.extras or {}).get("tierless_since") if before is not None else None
    return str(was) if was else day.isoformat()


def on_version(
    db: Session,
    ctx: Context,
    company: Company,
    version: ValuationVersion,
    before: ValuationVersion | None,
    old_sell: float | None,
    price: float | None,
    notes: Notes,
    *,
    offline: bool = False,
) -> None:
    """A scan wrote a valuation version. With the owner's own target set, a filing that moved
    the model's value becomes a proposal (the sell point stays); otherwise a moved sell point
    of a tracked company may send "target changed" (not for a session caught up after
    downtime: then only each company's final stage alerts, 7.9)."""
    outputs = dict(version.outputs)
    manual = "manual_fair_value" in version.flags and outputs.get("fair_base") != outputs.get(
        "model_fair_base"
    )
    model_now = outputs.get("model_fair_base")
    model_before = dict(before.outputs).get("model_fair_base") if before is not None else None
    if version.trigger in ("initial", "filing"):
        snapshot = db.get(Snapshot, company.id)
        if snapshot is not None:
            stages.set_extras(snapshot, results_out=None)
    if manual and version.trigger == "filing" and company.tracking != "none":
        if model_now and version.sell_point and model_now != model_before:
            discount = float(outputs.get("risk_discount") or 0.0)
            newsroom.propose_model_target(
                db,
                ctx,
                company,
                target=version.sell_point,
                model_now=model_now * (1.0 - discount),
                model_before=model_before * (1.0 - discount) if model_before else None,
                source=version.accession,
            )
            notes.count("proposals")
            notes.changes.append(f"{company.symbol}: proposal: the model's target moved")
        return
    if not offline:
        notes.alert([stages.target_alert(db, ctx, company, old_sell, version, price)])


def split_plans(db: Session, ctx: Context, company: Company, known: date, notes: Notes) -> None:
    """Every split on record since the first buy of an open position has its plan version
    (stop and levels divided by the ratio), and a stop signal that rested on the unsplit price
    is closed."""
    if book.open_position(db, company.id) is None:
        return
    rows = db.scalars(
        select(SplitEvent)
        .where(SplitEvent.company_id == company.id, SplitEvent.ex_date <= known)
        .order_by(SplitEvent.ex_date)
    )
    for split in rows:
        if actions.split_plan(db, ctx, company, split) is None:
            continue
        notes.count("plan_versions")
        notes.changes.append(f"{company.symbol}: plan version (split {split.ratio:g} for 1)")
        closed = stages.recheck_stop(
            db, ctx, company, cause="split_corrected", ref=f"split:{split.id}"
        )
        if closed is not None:
            notes.stage(company, [closed])


def after_scan(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    day: date,
    price: float | None,
    tier_before: str | None,
    criteria_before: Sequence[dict[str, Any]],
    breaks: Sequence[Break] = (),
    series: BarSeries | None = None,
    unusual: bool = False,
    offline: bool = False,
    notes: Notes,
) -> None:
    """The stage of one company after its snapshot was stored, and what follows from it.

    ``breaks``: the thesis-break rules that fire on the newest filings (held companies).
    ``offline``: a session caught up after downtime: its changes are stored but alert nothing
    here (see :func:`sleeve_day`). An unusual move never holds a held company back: the alert
    says "unusual move: check the price".
    """
    snapshot = db.get(Snapshot, company.id)
    if snapshot is None:
        return
    position = book.open_position(db, company.id)
    if position is not None:
        if newsroom.fundamentals_check(db, ctx, company, criteria_before, snapshot.criteria or []):
            notes.count("checks")
        if breaks and not (snapshot.extras or {}).get("thesis_break"):
            stages.set_extras(snapshot, thesis_break=breaks[0].text)
    applied = stages.apply(
        db,
        ctx,
        company,
        session=day,
        price=price,
        scan=True,
        tier_before=tier_before,
        offline=offline,
        unusual=unusual and position is not None,
    )
    notes.stage(company, applied.events)
    notes.alert(applied.alerts)
    if any(e.to_stage == lifecycle.BUY_ZONE and e.cause == "tier" for e in applied.events):
        research.request_quietly(db, ctx, company, "new_gem")
    if position is None or offline:
        return
    notes.alert([stages.remind(db, ctx, company, day)])
    if series is not None and len(series):
        gain = book.holding(db, position, ctx).numbers.pnl_pct
        hit = lifecycle.take_profit(
            series, float(gain) if gain is not None else None, ctx.params.lifecycle
        )
        if hit is not None:
            notes.alert([stages.take_profit_alert(db, ctx, company, hit, day)])


def sleeve_day(
    db: Session,
    ctx: Context,
    day: date,
    usd_per_eur: float,
    *,
    newest: bool,
    offline: bool,
    notes: Notes,
) -> None:
    """The sleeve at one close: its equity row and peak, the kill switch, and the alerts that
    look at the whole sleeve. ``newest``: the last closed session; after downtime this is where
    each company's final stage alerts once, "(while offline)"."""
    view = book.sleeve(db, ctx)
    if view.holdings or view.cash_rows:
        book.save_equity_day(db, day, view, usd_per_eur, ctx.now)
        notes.count("equity_days")
        view = book.sleeve(db, ctx)
        paused = actions.pause_if_due(db, ctx, view)
        if paused is not None:
            notes.count("alerts")
            notes.changes.append(f"sleeve D paused: {paused.reason}")
            view = book.sleeve(db, ctx)
        if not offline:
            notes.alert(stages.large_position(db, ctx, view))
            notes.alert(stages.open_tranches(db, ctx, view))
    if newest:
        notes.alert(stages.alert_offline(db, ctx, day - OFFLINE_LOOKBACK))
    notes.count("proposals_expired", newsroom.expire_proposals(db, ctx.now))


# ------------------------------------------------------------------------- Saturday


def untrack_stale(db: Session, ctx: Context, notes: Notes) -> None:
    """System-tracked companies that left every tier four weeks ago are untracked again;
    owner-tracked ones and holdings never are."""
    held = book.held_company_ids(db)
    limit = ctx.today - timedelta(days=ctx.params.lifecycle.untrack_days)
    for company in db.scalars(select(Company).where(Company.tracking == "system")).all():
        snapshot = db.get(Snapshot, company.id)
        since = (snapshot.extras or {}).get("tierless_since") if snapshot is not None else None
        if company.id in held or snapshot is None or not since:
            continue
        if date.fromisoformat(str(since)) > limit:
            continue
        company.tracking, company.updated_at = "none", ctx.now
        applied = stages.apply(
            db, ctx, company, session=snapshot.as_of, price=snapshot.price, ref="left every tier"
        )
        notes.stage(company, applied.events)
        notes.count("untracked")


def week_of_runs(db: Session, until: datetime) -> dict[str, Any]:
    """The scanner's week before ``until``: runs and failures per job, requests per host. Read
    from the run log when a digest is shown (the log changes with every run; the stored digest
    does not)."""
    since = until - timedelta(days=7)
    jobs: dict[str, dict[str, int]] = {}
    requests: dict[str, int] = {}
    for run in db.scalars(select(Run).where(Run.started_at >= since, Run.started_at <= until)):
        row = jobs.setdefault(run.job, {"runs": 0, "failed": 0})
        row["runs"] += 1
        row["failed"] += run.status == "failed"
        for host, n in (run.counts or {}).get("requests", {}).items():
            requests[host] = requests.get(host, 0) + int(n)
    return {"jobs": jobs, "requests": requests}


def write_digest(db: Session, ctx: Context, iso_week: str, notes: Notes) -> None:
    """The weekly digest: stored for the Scanner dialog, one alert line pointing to it."""
    view = book.sleeve(db, ctx)
    listed = [
        digest.Listed(
            symbol=c.symbol,
            name=c.name,
            tier=s.tier,
            rank=s.rank,
            price=s.price,
            buy_price=s.buy_price,
            sell_point=s.sell_point,
            failed_hard=tuple((s.extras or {}).get("failed_hard", [])),
            opened=c.opened_at is not None,
            tracked=c.tracking != "none",
        )
        for c, s in store.snapshots(db)
    ]
    base = view.weight_base
    holdings = []
    for h in view.holdings:
        share = h.numbers.value_eur / base if h.numbers.value_eur is not None and base > 0 else None
        snapshot = db.get(Snapshot, h.company.id)
        holdings.append(
            {
                "symbol": h.company.symbol,
                "weight": float(share) if share is not None else None,
                "pnl_pct": float(h.numbers.pnl_pct) if h.numbers.pnl_pct is not None else None,
                "to_sell_pct": float(h.numbers.to_sell_pct)
                if h.numbers.to_sell_pct is not None
                else None,
                "stage": snapshot.stage if snapshot is not None else None,
            }
        )
    symbols = book.companies_by_id(db, {f.company_id for f in newsroom.open_flags(db)})
    checks = [
        {
            "symbol": symbols[f.company_id].symbol if f.company_id in symbols else "",
            "tag": f.tag,
            "severity": f.severity,
            "label": f.label,
        }
        for f in newsroom.open_flags(db)
    ]
    waiting = newsroom.open_proposals(db)
    owners = book.companies_by_id(db, {p.company_id for p in waiting})
    proposals = [
        {
            "symbol": owners[p.company_id].symbol if p.company_id in owners else "",
            "kind": p.kind,
            "current": p.current_value,
            "proposed": p.proposed_value,
        }
        for p in waiting
    ]
    g = gauge_rules.gauge(store.gauge_readings(db), ctx.today)
    cash = (
        view.cash_eur / view.equity_eur
        if view.cash_eur is not None and view.equity_eur > 0
        else None
    )
    previous = store.latest_digest(db, before=iso_week)
    body, line = digest.build(
        digest.Facts(
            iso_week=iso_week,
            listed=listed,
            holdings=holdings,
            checks=checks,
            proposals=proposals,
            cash_weight=float(cash) if cash is not None else None,
            gauge=None
            if g is None
            else {
                "value": g.value,
                "regime": g.regime,
                "cash_is_fine": g.cash_is_fine,
                "stale": g.stale,
                "line": gauge_rules.gauge_line(g),
            },
            previous=dict(previous.body) if previous is not None else None,
        )
    )
    store.save_digest(db, iso_week, body, line, ctx.now)
    notes.count("digests")
    notes.alert([outbox.add(db, alert_rules.draft("digest", line, iso_week), ctx)])
