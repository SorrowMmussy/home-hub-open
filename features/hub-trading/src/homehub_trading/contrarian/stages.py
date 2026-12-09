"""Stage changes, stored.

:func:`apply` runs the pure state machine (:mod:`.lifecycle`) for one company at one price and
writes what follows in the caller's transaction: one ``stage_events`` row per change, the
snapshot's stage, a system-tracked new gem, and the alert of the change. A crash therefore
loses neither the change nor its alert, and running the same session again adds nothing.

Also here: the alerts that are not stage changes but follow the same rule of one cause, one
line (reminders, large position, open tranche, take-profit, changed target), the collapsed
alert after downtime, and the corrections that close a stop signal which no longer holds.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import (
    alert_rules,
    book,
    lifecycle,
    outbox,
    planner,
    portfolio,
    store,
)
from homehub_trading.contrarian.alert_rules import Draft
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.lifecycle import (
    BUY_ZONE,
    NEAR_TARGET,
    SELL_POINT,
    SELL_SIGNAL,
    STOP,
    THESIS_BREAK,
    Stage,
    Transition,
)
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    Position,
    Snapshot,
    StageEvent,
    ValuationVersion,
)
from homehub_trading.contrarian.sizing import dec

BREACHES_KEPT = 60  # sessions at or under the stop remembered on the snapshot


@dataclass(frozen=True)
class Applied:
    """What one :func:`apply` call did."""

    stage: Stage
    events: tuple[StageEvent, ...] = ()
    alerts: tuple[Alert, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(self.events)


# ---------------------------------------------------------------------------- reading


def current(snapshot: Snapshot | None) -> Stage:
    """The stage the snapshot holds."""
    name, reason = planner.stage_of(snapshot)
    return Stage(name or None, reason if name == SELL_SIGNAL else "")


def events(db: Session, company_id: int, limit: int | None = None) -> list[StageEvent]:
    query = (
        select(StageEvent).where(StageEvent.company_id == company_id).order_by(StageEvent.id.desc())
    )
    rows = list(db.scalars(query.limit(limit) if limit else query))
    return rows[::-1]


def newest_event(db: Session, company_id: int) -> StageEvent | None:
    return db.scalars(
        select(StageEvent)
        .where(StageEvent.company_id == company_id)
        .order_by(StageEvent.id.desc())
        .limit(1)
    ).first()


def signal_event(db: Session, company_id: int, reason: str) -> StageEvent | None:
    """The event that raised the sell signal a company has now."""
    return db.scalars(
        select(StageEvent)
        .where(
            StageEvent.company_id == company_id,
            StageEvent.to_stage == SELL_SIGNAL,
            StageEvent.reason == reason,
        )
        .order_by(StageEvent.id.desc())
        .limit(1)
    ).first()


def tracked_count(db: Session) -> int:
    count = db.scalar(select(func.count()).select_from(Company).where(Company.tracking != "none"))
    return int(count or 0)


def ensure_snapshot(db: Session, company: Company, day: date) -> Snapshot:
    """The company's snapshot; a tracked company that was never scanned gets an empty one."""
    snapshot = db.get(Snapshot, company.id)
    if snapshot is None:
        snapshot = Snapshot(company_id=company.id, as_of=day, extras={})
        db.add(snapshot)
        db.flush()
    return snapshot


def set_extras(snapshot: Snapshot, **values: Any) -> None:
    """Change keys of the snapshot's extras (a JSON column: it is replaced, not mutated)."""
    extras = dict(snapshot.extras or {})
    for name, value in values.items():
        if value is None:
            extras.pop(name, None)
        else:
            extras[name] = value
    if extras != (snapshot.extras or {}):
        snapshot.extras = extras


def facts(
    db: Session,
    ctx: Context,
    company: Company,
    snapshot: Snapshot,
    position: Position | None,
    price: float | None,
    tier_before: str | None,
    stop: Decimal | None,
) -> lifecycle.Facts:
    sell = snapshot.sell_point
    tracked = company.tracking != "none"
    return lifecycle.Facts(
        held=position is not None,
        tracked=tracked,
        can_track=tracked or tracked_count(db) < ctx.params.news.max_tracked,
        tier=snapshot.tier,
        tier_before=tier_before,
        price=price,
        buy_price=snapshot.buy_price,
        sell_point=sell,
        near_target=ctx.params.valuation.near_target * sell if sell else None,
        stop=stop,
        thesis_break=str((snapshot.extras or {}).get("thesis_break") or ""),
    )


# ---------------------------------------------------------------------------- alerts


def _holding_numbers(
    db: Session, ctx: Context, position: Position, price: float | None
) -> tuple[Decimal | None, Decimal | None]:
    """(P/L as a share of cost, P/L in EUR) of a position at ``price``."""
    held = book.holding(db, position, ctx)
    if price is None:
        return held.numbers.pnl_pct, held.numbers.pnl_eur
    numbers = portfolio.row_numbers(held.state, dec(price), held.quote.fx, None, None)
    return numbers.pnl_pct, numbers.pnl_eur


def _the_fall(snapshot: Snapshot) -> str:
    extras = snapshot.extras or {}
    old = extras.get("old_price_day")
    return alert_rules.the_fall(
        snapshot.drawdown,
        int(str(old)[:4]) if old else None,
        bool(extras.get("since_start")),
        snapshot.revenue_multiple,
    )


def _buy_ending(db: Session, ctx: Context, company: Company, price: float, watched: bool) -> str:
    """How a gem or buy-zone line ends: the plan, or the rule that denies the buy. With no
    budget set there is nothing to plan or deny: the stop alone."""
    snapshot = db.get(Snapshot, company.id)
    fails = tuple((snapshot.extras or {}).get("failed_hard", [])) if snapshot and watched else ()
    plan = planner.plan_buy(db, ctx, company, price)
    cur = company.currency
    if not plan.has_budget:
        ending = f"stop {alert_rules.money(plan.plan.stop, cur)}"
        return alert_rules.buy_ending(ending, screen_fails=fails)
    if not plan.decision.allowed:
        return alert_rules.buy_ending(denied_rule=plan.decision.rule, screen_fails=fails)
    words = alert_rules.plan_words(plan.plan.tranches, plan.plan.tranche_eur, plan.plan.stop, cur)
    return alert_rules.buy_ending(words, screen_fails=fails)


def _buy_zone_kind(db: Session, ctx: Context, company_id: int, event: StageEvent) -> str:
    """first, again or "" (a short absence alerts nothing) for an entry into the buy zone."""
    before = [
        e
        for e in events(db, company_id)
        if e.id != event.id and BUY_ZONE in (e.to_stage, e.from_stage)
    ]
    # an entry while offline that was not the final stage of its catch-up was never announced:
    # it does not make a later entry a re-entry (the owner would never hear "BUY ZONE")
    entered = [
        e
        for e in before
        if e.to_stage == BUY_ZONE
        and (
            not e.offline
            or any(
                outbox.exists(db, alert_rules.key(kind, company_id, e.id))
                for kind in ("buy_zone", "new_gem")
            )
        )
    ]
    left = [e for e in before if e.from_stage == BUY_ZONE]
    outside = None
    if left and left[-1].session and event.session:
        outside = book.sessions_between(left[-1].session, event.session)
    return lifecycle.buy_zone_alert(not entered, outside, ctx.params.lifecycle)


def alert_kind(event: StageEvent) -> str | None:
    """The alert a stored stage event stands for (what :func:`apply` sent, or would have)."""
    if event.to_stage == SELL_SIGNAL:
        return event.reason
    if event.to_stage == NEAR_TARGET and event.from_stage == lifecycle.HELD:
        return "near_target"
    if event.to_stage == BUY_ZONE:
        return "new_gem" if event.cause == "tier" else "buy_zone"
    return None


def event_draft(
    db: Session,
    ctx: Context,
    company: Company,
    event: StageEvent,
    *,
    unusual: bool = False,
    offline: bool = False,
) -> Draft | None:
    """The alert of a stage event, built from the event and today's numbers."""
    kind = alert_kind(event)
    snapshot = db.get(Snapshot, company.id)
    if kind is None or snapshot is None:
        return None
    price, cur, symbol = event.price, company.currency, company.symbol
    position = db.get(Position, event.position_id) if event.position_id else None
    text = ""
    if kind in (STOP, SELL_POINT, "near_target") and position is not None and price is not None:
        pnl_pct, pnl_eur = _holding_numbers(db, ctx, position, price)
        plan = book.current_plan(db, position.id)
        if kind == STOP and plan is not None and event.session is not None:
            level = book.stop_on(db, position, plan, event.session)
            text = alert_rules.stop(symbol, price, level, pnl_pct, pnl_eur, cur)
        elif kind == SELL_POINT and snapshot.sell_point:
            text = alert_rules.sell_point(symbol, price, snapshot.sell_point, pnl_pct, pnl_eur, cur)
        elif kind == "near_target" and snapshot.sell_point:
            text = alert_rules.near_target(symbol, price, snapshot.sell_point, pnl_pct, cur)
    elif kind == THESIS_BREAK:
        why = str((snapshot.extras or {}).get("thesis_break") or event.ref or "thesis broken")
        text = alert_rules.thesis_break(symbol, why)
    elif kind in ("new_gem", "buy_zone") and price is not None and snapshot.buy_price:
        watched = kind == "buy_zone"
        ending = _buy_ending(db, ctx, company, price, watched)
        if kind == "new_gem":
            text = alert_rules.new_gem(
                symbol,
                price,
                snapshot.buy_price,
                snapshot.sell_point,
                _the_fall(snapshot),
                ending,
                cur,
            )
        else:
            which = _buy_zone_kind(db, ctx, company.id, event)
            if not which:
                return None
            text = alert_rules.buy_zone(
                symbol,
                price,
                snapshot.buy_price,
                snapshot.sell_point,
                which == "again",
                ending,
                cur,
            )
    if not text:
        return None
    text = alert_rules.with_notes(text, unusual=unusual, offline=offline)
    return alert_rules.draft(kind, text, event.id, company.id)


# ----------------------------------------------------------------------------- writing


def write_event(
    db: Session,
    ctx: Context,
    company: Company,
    old: Stage,
    step: Transition,
    *,
    price: float | None,
    session: date | None,
    position_id: int | None = None,
    ref: str = "",
    offline: bool = False,
) -> StageEvent:
    row = StageEvent(
        company_id=company.id,
        position_id=position_id,
        from_stage=old.name or "",
        from_reason=old.reason,
        to_stage=step.stage.name or "",
        reason=step.stage.reason,
        cause=step.cause,
        ref=ref[:120],
        price=price,
        session=session,
        offline=offline,
        created_at=ctx.now,
    )
    db.add(row)
    db.flush()
    return row


def _remember_breach(snapshot: Snapshot, session: date, price: float, stop: Decimal | None) -> None:
    """Keep the sessions a held company closed at or under its stop: a later correction of one
    price must not clear a stop signal that another session also caused."""
    if stop is None or dec(price) > stop:
        return
    kept = [list(b) for b in (snapshot.extras or {}).get("stop_breaches", [])]
    if any(b[0] == session.isoformat() for b in kept):
        kept = [[b[0], price if b[0] == session.isoformat() else b[1]] for b in kept]
    else:
        kept.append([session.isoformat(), price])
    set_extras(snapshot, stop_breaches=sorted(kept)[-BREACHES_KEPT:])


def apply(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    session: date,
    price: float | None,
    scan: bool = False,
    tier_before: str | None = None,
    ref: str = "",
    cause: str = "",
    offline: bool = False,
    unusual: bool = False,
) -> Applied:
    """Move a company's stage to where the price and the levels put it.

    ``session``: the trading day the price belongs to. ``scan``: called by a scan that just
    stored the snapshot, with ``tier_before`` the tier of the scan before (a new gem is a tier
    that *became* gem); otherwise the tier counts as unchanged.
    ``cause``: overrides the cause of the changes (``price_corrected`` and the like).
    ``offline``: a session caught up after downtime; its alerts are collapsed
    (:func:`alert_offline`).
    """
    snapshot = ensure_snapshot(db, company, session)
    position = book.open_position(db, company.id)
    plan = book.current_plan(db, position.id) if position is not None else None
    stop = book.stop_on(db, position, plan, session) if position and plan else None
    if position is not None and price is not None:
        _remember_breach(snapshot, session, price, stop)
    before = tier_before if scan else snapshot.tier
    f = facts(db, ctx, company, snapshot, position, price, before, stop)
    stage = current(snapshot)
    written: list[StageEvent] = []
    alerts: list[Alert] = []
    for step in lifecycle.settle(stage, f, ctx.params.lifecycle):
        closed_position = None
        if step.stage.name == lifecycle.CLOSED:
            closed = book.last_exit(db, company.id)
            closed_position = closed.id if closed is not None else None
        event = write_event(
            db,
            ctx,
            company,
            stage,
            step,
            price=price,
            session=session,
            position_id=position.id if position is not None else closed_position,
            ref=ref,
            offline=offline,
        )
        if cause:
            event.cause = cause
        written.append(event)
        stage = step.stage
        if step.track and company.tracking == "none":
            company.tracking, company.updated_at = "system", ctx.now
        if step.alert and not offline:
            draft = event_draft(db, ctx, company, event, unusual=unusual)
            alert = outbox.add(db, draft, ctx) if draft is not None else None
            if alert is not None:
                alerts.append(alert)
    if written:
        snapshot.stage = stage.name
        set_extras(snapshot, signal=stage.reason or None)
        if stage.name in (lifecycle.WATCHING, None, lifecycle.CANDIDATE):
            set_extras(snapshot, thesis_break=None, stop_breaches=None)
        db.flush()
    return Applied(stage, tuple(written), tuple(alerts))


def alert_offline(db: Session, ctx: Context, since: date) -> list[Alert]:
    """After downtime only the final stage of each company alerts, once, marked "(while
    offline)": for every company whose newest stage event was found while catching up."""
    newest = (
        select(func.max(StageEvent.id))
        .where(StageEvent.session >= since)
        .group_by(StageEvent.company_id)
    )
    out: list[Alert] = []
    for event in db.scalars(
        select(StageEvent).where(StageEvent.id.in_(newest), StageEvent.offline.is_(True))
    ):
        company = db.get(Company, event.company_id)
        if company is None:
            continue
        draft = event_draft(db, ctx, company, event, offline=True)
        alert = outbox.add(db, draft, ctx) if draft is not None else None
        if alert is not None:
            out.append(alert)
    return out


# ------------------------------------------------------------------------ corrections


def stop_still_holds(db: Session, company: Company, position: Position) -> bool:
    """Does a stop signal still rest on a price? True when a session remembered as a breach
    still closed at or under the stop of that day, with the owner's typed prices laid over
    the feed's and the splits on record applied."""
    snapshot = db.get(Snapshot, company.id)
    plan = book.current_plan(db, position.id)
    if snapshot is None or plan is None:
        return False
    typed = store.manual_prices(db, company.id).get(company.id, {})
    for day_text, close in (snapshot.extras or {}).get("stop_breaches", []):
        day = date.fromisoformat(day_text)
        price = typed.get(day, close)
        if dec(price) <= book.stop_on(db, position, plan, day):
            return True
    return False


def recheck_stop(
    db: Session, ctx: Context, company: Company, *, cause: str, ref: str = ""
) -> StageEvent | None:
    """Close a stop signal that no longer holds after a correction (a typed price, a recorded
    split, a corrected first buy): a new stage event with the correction as its cause. The
    stop event stays in the history."""
    snapshot = db.get(Snapshot, company.id)
    position = book.open_position(db, company.id)
    stage = current(snapshot)
    if snapshot is None or position is None or stage != Stage(SELL_SIGNAL, STOP):
        return None
    if stop_still_holds(db, company, position):
        return None
    plan = book.current_plan(db, position.id)
    price = snapshot.price
    f = facts(
        db, ctx, company, snapshot, position, price, snapshot.tier, plan.stop if plan else None
    )
    target = lifecycle.corrected_stage(f, ctx.params.lifecycle)
    event = write_event(
        db,
        ctx,
        company,
        stage,
        Transition(target, cause),
        price=price,
        session=snapshot.as_of,
        position_id=position.id,
        ref=ref,
    )
    snapshot.stage = target.name
    set_extras(snapshot, signal=target.reason or None, stop_breaches=None)
    db.flush()
    return event


PRICE_CAUSES = ("price", "sell_point")  # the changes a close alone makes (a stop: recheck_stop)


def recheck_day(
    db: Session, ctx: Context, company: Company, day: date, price: float, *, ref: str = ""
) -> StageEvent | None:
    """A corrected price for the session whose price made the newest stage changes (a bad
    tick): work the stage out again from where it stood before them, with the right price, and
    close a change that no longer holds with a ``price_corrected`` event (4.1). Without this a
    sell-point signal from a spike would stand as long as the right price stays inside its 3 %
    band. Stop signals are :func:`recheck_stop`'s; a thesis break never rests on a price."""
    trail: list[StageEvent] = []
    for event in reversed(events(db, company.id, limit=8)):
        if event.session != day or event.cause not in PRICE_CAUSES:
            break
        trail.append(event)
    snapshot = db.get(Snapshot, company.id)
    stage = current(snapshot)
    if not trail or snapshot is None or stage.exit_due:
        return None
    first = trail[-1]
    prior = Stage(first.from_stage or None, first.from_reason)
    if prior.exit_due:
        return None
    position = book.open_position(db, company.id)
    plan = book.current_plan(db, position.id) if position is not None else None
    stop = book.stop_on(db, position, plan, day) if position and plan else None
    f = facts(db, ctx, company, snapshot, position, price, snapshot.tier, stop)
    target = prior
    for step in lifecycle.settle(prior, f, ctx.params.lifecycle):
        target = step.stage
    if target == stage:
        return None
    event = write_event(
        db,
        ctx,
        company,
        stage,
        Transition(target, "price_corrected"),
        price=price,
        session=day,
        position_id=position.id if position is not None else None,
        ref=ref,
    )
    snapshot.stage = target.name
    set_extras(snapshot, signal=target.reason or None)
    db.flush()
    return event


# ------------------------------------------------------- alerts that are not a stage


def remind(db: Session, ctx: Context, company: Company, session: date) -> Alert | None:
    """Sell signals are repeated every five sessions while the position is still open, at
    most three times."""
    snapshot = db.get(Snapshot, company.id)
    stage = current(snapshot)
    if stage.name != SELL_SIGNAL:
        return None
    event = signal_event(db, company.id, stage.reason)
    if event is None or event.session is None:
        return None
    p = ctx.params.lifecycle
    number = lifecycle.reminder_due(book.sessions_between(event.session, session), p)
    if number < 1:
        return None
    first = event_draft(db, ctx, company, event)
    if first is None:
        return None
    text = alert_rules.reminder(first.text, number, p.reminders)
    return outbox.add(
        db, alert_rules.draft(stage.reason, text, f"{event.id}:r{number}", company.id), ctx
    )


def large_position(db: Session, ctx: Context, view: book.Sleeve) -> list[Alert]:
    """One "large position" line per position that stands above its share of the sleeve.
    Without a budget the sleeve is not known (weights are shares of the invested value, 4.1):
    no line, as no other risk line is sent then."""
    if not view.has_budget:
        return []
    limit = dec(ctx.params.plan.max_weight)
    out: list[Alert] = []
    for held in view.holdings:
        share = portfolio.weight(held.numbers.value_eur, view.weight_base)
        if share is None or share <= limit:
            continue
        text = alert_rules.position_large(held.company.symbol, share, limit)
        alert = outbox.add(
            db, alert_rules.draft("position_large", text, held.position.id, held.company.id), ctx
        )
        if alert is not None:
            out.append(alert)
    return out


def open_tranches(db: Session, ctx: Context, view: book.Sleeve) -> list[Alert]:
    """One "tranche open" line when a holding's next tranche may be bought at the last price."""
    out: list[Alert] = []
    for held in view.holdings:
        number, decision = planner.gate(db, ctx, held, view)
        if number is None or number < 2 or decision is None or not decision.allowed:
            continue
        plan, price = held.plan, held.quote.price
        level = plan.level(number) if plan is not None else None
        if plan is None or price is None or level is None:
            continue
        text = alert_rules.tranche(
            held.company.symbol, number, price, level, plan.tranche_eur, held.company.currency
        )
        cause = f"{held.position.id}:{number}"
        alert = outbox.add(db, alert_rules.draft("tranche", text, cause, held.company.id), ctx)
        if alert is not None:
            out.append(alert)
    return out


def take_profit_alert(
    db: Session, ctx: Context, company: Company, hit: lifecycle.TakeProfit, session: date
) -> Alert | None:
    """The take-profit check's line: once per level in 30 days."""
    days = ctx.params.lifecycle.take_profit_repeat_days
    prefix = alert_rules.key("take_profit", company.id, hit.level)
    last = outbox.newest(db, "take_profit", company.id, prefix)
    if last is not None and last.created_at > ctx.now - timedelta(days=days):
        return None
    text = alert_rules.take_profit(company.symbol, hit.words, hit.level_price, company.currency)
    cause = f"{hit.level}:{session.isoformat()}"
    return outbox.add(db, alert_rules.draft("take_profit", text, cause, company.id), ctx)


def target_alert(
    db: Session,
    ctx: Context,
    company: Company,
    old_sell: float | None,
    version: ValuationVersion,
    price: float | None,
) -> Alert | None:
    """ "Target changed", for a tracked company whose sell point moved by 5 % or crossed the
    price."""
    new = version.sell_point
    if company.tracking == "none" or old_sell is None or new is None:
        return None
    if version.trigger != "filing":
        # 5.2: the line is for a new filing. The owner's own edits need no line, a split moves
        # every per-share number alike, and a changed setting re-values everything at once
        return None
    if not lifecycle.target_moved(old_sell, new, price, ctx.params.lifecycle):
        return None
    text = alert_rules.target_changed(
        company.symbol, old_sell, new, version.reason, company.currency
    )
    return outbox.add(db, alert_rules.draft("target_changed", text, version.id, company.id), ctx)
