"""What the owner does: record a trade, correct a record, write a thesis, change an input, type
a price, record a split, answer a thesis check, decide a proposal, watch a company.

Every action runs in the caller's transaction and writes its consequences with it: the new
valuation or plan version, the stage change and the alert. So a request either happens whole or
not at all. Nothing here needs the data dir or the network: a valuation is worked
out again from the inputs its current version stored.

A recorded buy is never refused (it already happened at the broker): the risk layer's verdict
is stored on the record. What *is* refused, with :class:`Invalid`, is a record that cannot be
true or is incomplete: no quantity, a sale of more shares than are held, a closing sale without
its lesson.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import (
    alert_rules,
    book,
    newsroom,
    outbox,
    planner,
    portfolio,
    screen,
    stages,
    store,
)
from homehub_trading.contrarian import valuation as val
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.gauge import Reading
from homehub_trading.contrarian.models import (
    FLAG_OUTCOMES,
    SALE_REASONS,
    Alert,
    Company,
    Flag,
    ManualPrice,
    Override,
    Position,
    PositionPlan,
    Proposal,
    RiskEvent,
    Snapshot,
    SplitEvent,
    StageEvent,
    Thesis,
    Transaction,
    ValuationVersion,
)
from homehub_trading.contrarian.params import params_version, versioned
from homehub_trading.contrarian.sizing import SIZES, Plan, dec
from homehub_trading.contrarian.universe import core_name

MIN_REASONING = 10
ANSWERS = ("yes", "no", "not_sure")
MANUAL_FIELDS = ("fair_value_base", "fair_value_cons")
QUANTITY_SLACK = Decimal("0.00000001")


class Invalid(ValueError):
    """The request cannot be recorded as it is. ``field`` names what to fix."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


class Conflict(Exception):
    """The request is against the state of things (a stale version, a full watchlist, a
    record that is void already)."""


# ----------------------------------------------------------------------------- watching


def _evict_one(db: Session, ctx: Context) -> bool:
    """Let one company the system tracked on its own go, to make room for the owner's."""
    held = book.held_company_ids(db)
    rows = [
        (c, db.get(Snapshot, c.id))
        for c in db.scalars(select(Company).where(Company.tracking == "system"))
        if c.id not in held
    ]
    if not rows:
        return False
    company, snapshot = max(
        rows,
        key=lambda r: (r[1] is None or r[1].tier is None, (r[1].rank or 0) if r[1] else 0, r[0].id),
    )
    company.tracking, company.updated_at = "none", ctx.now
    stages.apply(
        db,
        ctx,
        company,
        session=snapshot.as_of if snapshot else ctx.today,
        price=snapshot.price if snapshot else None,
        ref="made room for the owner's watchlist",
    )
    return True


def watch(db: Session, ctx: Context, company: Company, *, holding: bool = False) -> Company:
    """Track a company for the owner. At the cap a system-tracked company gives way first; with
    none left a further watch is refused (a holding is always tracked)."""
    if company.tracking == "owner":
        return company
    full = stages.tracked_count(db) >= ctx.params.news.max_tracked
    if company.tracking == "none" and full and not _evict_one(db, ctx) and not holding:
        raise Conflict(
            f"The watchlist is full ({ctx.params.news.max_tracked} companies): "
            "unwatch one before watching another."
        )
    company.tracking, company.updated_at = "owner", ctx.now
    snapshot = stages.ensure_snapshot(db, company, ctx.today)
    stages.apply(db, ctx, company, session=snapshot.as_of, price=snapshot.price, ref="watch")
    return company


def unwatch(db: Session, ctx: Context, company: Company) -> Company:
    if book.open_position(db, company.id) is not None:
        raise Conflict("A company you hold is always tracked: record the sale first.")
    if company.tracking == "none":
        return company
    company.tracking, company.updated_at = "none", ctx.now
    snapshot = stages.ensure_snapshot(db, company, ctx.today)
    stages.apply(db, ctx, company, session=snapshot.as_of, price=snapshot.price, ref="unwatch")
    return company


def add_company(
    db: Session,
    *,
    symbol: str,
    exchange: str,
    name: str = "",
    currency: str = "USD",
) -> Company:
    """A company the SEC's list does not know (an EU name): watched and held with fair values
    typed by hand."""
    ticker = symbol.strip().upper()
    if not ticker or not exchange.strip():
        raise Invalid("symbol", "A company needs a ticker and an exchange.")
    return store.upsert_company(
        db,
        symbol=ticker,
        exchange=exchange.strip(),
        name=name.strip() or ticker,
        core_name=core_name(name.strip() or ticker),
        currency=(currency or "USD").strip().upper()[:3],
    )


# --------------------------------------------------------------------------- valuations


@dataclass(frozen=True)
class Revalued:
    version: ValuationVersion | None  # None = nothing changed
    valuation: val.Valuation
    events: tuple[StageEvent, ...] = ()
    alerts: tuple[Alert, ...] = ()


def newest_annual_filed(db: Session, company_id: int) -> date | None:
    """When the newest annual report this company was valued on was filed (what ends an
    override made "until the next annual report")."""
    days = [
        v.filing_date
        for v in store.versions(db, company_id)
        if v.filing_date is not None
        and v.inputs.get("period_end")
        and v.inputs.get("period_end") == v.inputs.get("fiscal_year_end")
    ]
    return max(days, default=None)


def revalue(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    cause: str,
    source: str,
    actor: str,
    changes: Mapping[str, Any] | None = None,
) -> Revalued:
    """Work the company's valuation out again from the inputs its current version stored, with
    the overrides now in force (and ``changes`` to single inputs: a split's share count), and
    write the version, the snapshot's levels, the stage change and the alerts that follow."""
    current = store.current_version(db, company.id)
    overrides = tuple(
        sorted(
            store.active_overrides(db, company.id, newest_annual_filed(db, company.id)),
            key=lambda o: o.id,
        )
    )
    p = ctx.params
    if current is None:
        caution = screen.caution_flag(company.sic, company.country, p.screen)
        inputs = val.ValuationInputs(missing=("no filings",), caution=caution, overrides=overrides)
        settings, name, rate = p.valuation, params_version(p), 1.0
        stored: dict[str, Any] = versioned(p)["valuation"]
    else:
        inputs = replace(
            val.ValuationInputs.from_json(current.inputs), overrides=overrides, **(changes or {})
        )
        settings, name, rate = (
            store.version_params(current),
            current.params_version,
            current.fx_rate,
        )
        stored = dict(current.params)
    result = val.value(inputs, settings, rate)
    snapshot = stages.ensure_snapshot(db, company, ctx.today)
    old_sell = snapshot.sell_point
    version = store.record_valuation(
        db,
        company,
        inputs,
        result,
        params=stored,
        params_version=name,
        accession=current.accession if current else "",
        filing_date=current.filing_date if current else None,
        cause=cause,
        source=source,
        actor=actor,
        now=ctx.now,
        keep_unvalued=True,
    )
    if version is None:
        return Revalued(None, result)
    status = result.status if result.status != "not_valued" else f"not_valued:{result.reason}"
    snapshot.fair_cons, snapshot.fair_base = result.fair_cons, result.fair_base
    snapshot.buy_price, snapshot.sell_point = result.buy_price, result.sell_point
    snapshot.valuation_status, snapshot.valuation_version_id = status, version.id
    snapshot.implied_growth = val.implied_growth(result, snapshot.price, settings)
    stages.set_extras(
        snapshot,
        valuation_flags=list(result.flags),
        caution=val.is_caution(inputs),
        implied_sentence=val.implied_sentence(snapshot.implied_growth),
    )
    snapshot.updated_at = ctx.now
    db.flush()
    alerts: list[Alert] = []
    alert = stages.target_alert(db, ctx, company, old_sell, version, snapshot.price)
    if alert is not None:
        alerts.append(alert)
    if cause == "split":
        # prices and levels divide alike: a split moves no stage (2.8). The newest price may
        # still be on the old basis (a session before the ex-date): comparing it with the new
        # levels would raise a false signal
        return Revalued(version, result, (), tuple(alerts))
    applied = stages.apply(
        db,
        ctx,
        company,
        session=snapshot.as_of,
        price=snapshot.price,
        ref=f"valuation v{version.version_no}",
    )
    return Revalued(version, result, applied.events, (*alerts, *applied.alerts))


def add_override(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    field: str,
    value: Any,
    reason: str,
    by: str,
    source_url: str = "",
    applies_until: str = "cleared",
) -> tuple[Override, Revalued]:
    """One owner input. An override of the same field that is still active is
    cleared first, so the newest one is the one in force. Writes a valuation version."""
    try:
        val.Override(field, value)
    except ValueError as e:
        raise Invalid("field", str(e)) from None
    if not reason.strip():
        raise Invalid("reason", "An override needs a reason.")
    if field != "one_off":
        for old in db.scalars(
            select(Override).where(
                Override.company_id == company.id,
                Override.field == field,
                Override.cleared_at.is_(None),
            )
        ):
            store.clear_override(db, old.id, by)
    try:
        row = store.add_override(
            db,
            company.id,
            field,
            value,
            reason=reason,
            created_by=by,
            source_url=source_url,
            applies_until=applies_until,
        )
    except ValueError as e:
        raise Invalid("applies_until", str(e)) from None
    cause = "manual" if field in MANUAL_FIELDS else "override"
    return row, revalue(db, ctx, company, cause=cause, source=f"override:{row.id}", actor=by)


def clear_override(
    db: Session, ctx: Context, company: Company, override: Override, *, by: str
) -> Revalued:
    if override.cleared_at is not None:
        raise Conflict("This input was cleared already.")
    store.clear_override(db, override.id, by)
    cause = "manual" if override.field in MANUAL_FIELDS else "override"
    return revalue(
        db, ctx, company, cause=cause, source=f"override:{override.id} cleared", actor=by
    )


# ------------------------------------------------------------------- prices and splits


@dataclass(frozen=True)
class Priced:
    row: ManualPrice
    stage: str
    signal: str
    events: tuple[StageEvent, ...] = ()
    alerts: tuple[Alert, ...] = ()


def type_price(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    day: date,
    price: float,
    reason: str = "",
    by: str,
) -> Priced:
    """A price the owner typed. It overrides the provider's bar for that company and day and
    the stage rules run at once: a price at or under the stop raises the stop signal in this
    very request, and a stop signal that no longer holds is closed (``price_corrected``)."""
    if day > ctx.today:
        raise Invalid("day", "A price cannot be typed for a day that has not come.")
    try:
        row = store.add_manual_price(
            db, company.id, day, price, entered_by=by, currency=company.currency, reason=reason
        )
    except ValueError as e:
        raise Invalid("price", str(e)) from None
    snapshot = stages.ensure_snapshot(db, company, day)
    newest = snapshot.price is None or day >= snapshot.as_of
    if newest:
        snapshot.as_of, snapshot.price, snapshot.price_source = day, price, "manual"
        stages.set_extras(snapshot, price_day=day.isoformat(), price_stale=False)
        snapshot.updated_at = ctx.now
        db.flush()
    events: list[StageEvent] = []
    alerts: list[Alert] = []
    closed = stages.recheck_stop(db, ctx, company, cause="price_corrected", ref=f"price:{row.id}")
    if closed is not None:
        events.append(closed)
    elif newest:
        corrected = stages.recheck_day(db, ctx, company, day, price, ref=f"price:{row.id}")
        if corrected is not None:
            events.append(corrected)
    position = book.open_position(db, company.id)
    if newest or position is not None:
        # an older day's price moves a stage only one way: it can show the stop was hit
        applied = stages.apply(
            db,
            ctx,
            company,
            session=day,
            price=price if newest else _stop_test_price(db, company, position, day, price),
            ref=f"price:{row.id}",
        )
        events += applied.events
        alerts += applied.alerts
    stage = stages.current(db.get(Snapshot, company.id))
    return Priced(row, stage.name or "", stage.reason, tuple(events), tuple(alerts))


def _stop_test_price(
    db: Session, company: Company, position: Position | None, day: date, price: float
) -> float | None:
    """For a typed price of an older day: the price itself when it is at or under that day's
    stop (the stop was hit then), else nothing to act on."""
    if position is None:
        return None
    plan = book.current_plan(db, position.id)
    if plan is None or dec(price) > book.stop_on(db, position, plan, day):
        return None
    return price


def split_plan(
    db: Session, ctx: Context, company: Company, split: SplitEvent, by: str = book.SYSTEM
) -> PositionPlan | None:
    """A split after the first buy of an open position gives its plan a new version: the stop
    and the levels are divided by the ratio. ``None`` when there is nothing to change."""
    position = book.open_position(db, company.id)
    if position is None or split.ex_date <= position.opened_at:
        return None
    rows = book.plan_rows(db, position.id)
    source = f"split:{split.id}"
    if not rows or any(r.source == source for r in rows):
        return None
    plan = book.as_plan(rows[-1]).after_split(split.ratio)
    return book.add_plan(
        db, position, plan, trigger="split", source=source, created_by=by, now=ctx.now
    )


@dataclass(frozen=True)
class SplitRecorded:
    split: SplitEvent
    version: ValuationVersion | None
    plan: PositionPlan | None
    events: tuple[StageEvent, ...] = ()


def record_split(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    ex_date: date,
    ratio: float,
    reason: str,
    by: str,
) -> SplitRecorded:
    """A split the owner records (a missed one, or one of a company no feed covers): a
    ``splits`` row, a valuation version and a plan version with trigger ``split``. Quantities
    and prices of earlier records are converted on read, so value, cost and P/L do not move."""
    if not reason.strip():
        raise Invalid("reason", "A split needs a reason.")
    if ex_date > ctx.today:
        raise Invalid("ex_date", "A split is recorded on or after its ex-date.")
    try:
        row = store.add_split(db, company.id, ex_date, ratio, source="owner", reason=reason.strip())
    except ValueError as e:
        raise Invalid("ratio", str(e)) from None
    if row is None:
        raise Conflict(f"A split on {ex_date.isoformat()} is on record already.")
    done = apply_split(db, ctx, company, row, by)
    return SplitRecorded(row, done.version, done.plan, done.events)


def apply_split(
    db: Session, ctx: Context, company: Company, split: SplitEvent, by: str = book.SYSTEM
) -> SplitRecorded:
    """What follows from a split row, whoever found it: the share count of a filing made before
    the ex-date is multiplied by the ratio (a new valuation version), the plan gets its split
    version, and a stop signal that rested on the unsplit price is closed."""
    current = store.current_version(db, company.id)
    version: ValuationVersion | None = None
    events: list[StageEvent] = []
    filed_before = current is not None and (
        current.filing_date is None or current.filing_date < split.ex_date
    )
    if current is not None and filed_before and current.inputs.get("shares"):
        inputs = val.ValuationInputs.from_json(current.inputs)
        done = revalue(
            db,
            ctx,
            company,
            cause="split",
            source=f"{split.ratio:g} for 1 on {val.day_text(split.ex_date)}",
            actor=by,
            changes={
                "shares": (inputs.shares or 0.0) * split.ratio,
                "shares_split_factor": inputs.shares_split_factor * split.ratio,
            },
        )
        version, events = done.version, list(done.events)
    plan = split_plan(db, ctx, company, split, by)
    closed = stages.recheck_stop(db, ctx, company, cause="split_corrected", ref=f"split:{split.id}")
    if closed is not None:
        events.append(closed)
    return SplitRecorded(split, version, plan, tuple(events))


# ------------------------------------------------------------------------------ thesis


def set_thesis(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    thesis: str,
    fear_narrative: str = "",
    management_note: str = "",
    by: str,
    version_no: int | None = None,
) -> Thesis:
    """A new version of the thesis. ``version_no``: the version the owner was shown; a stale
    one is refused."""
    current = book.current_thesis(db, company.id)
    shown = current.version_no if current else 0
    if version_no is not None and version_no != shown:
        raise Conflict(f"The thesis changed meanwhile (it is at version {shown}): load it again.")
    if not thesis.strip():
        raise Invalid("thesis", "Write down the fear and why you think it is overblown.")
    return book.add_thesis(
        db,
        company.id,
        thesis=thesis,
        fear_narrative=fear_narrative,
        management_note=management_note,
        created_by=by,
        now=ctx.now,
    )


# ----------------------------------------------------------------------------- records


@dataclass(frozen=True)
class Entry:
    """A record as the owner typed it."""

    kind: str
    trade_date: date
    company_id: int | None = None
    quantity: str | None = None
    price: float | None = None
    fx: float | None = None
    fees_eur: float = 0.0
    amount_eur: float | None = None
    reasoning: str = ""
    checklist: Sequence[Mapping[str, Any]] | None = None
    sale_reason: str | None = None
    lesson: str | None = None
    size: str = "full"
    thesis: Mapping[str, str] | None = None


@dataclass(frozen=True)
class Recorded:
    transaction: Transaction
    position: Position | None = None
    risk_check: Mapping[str, Any] | None = None
    events: tuple[StageEvent, ...] = ()
    alerts: tuple[Alert, ...] = ()
    closed: bool = False


def _quantity(text: str | None) -> Decimal:
    try:
        quantity = Decimal(str(text or "").strip())
    except InvalidOperation:
        raise Invalid("quantity", "The quantity must be a number.") from None
    if not quantity.is_finite() or quantity <= 0:
        raise Invalid("quantity", "The quantity must be above zero.")
    return quantity


def _company(db: Session, entry: Entry) -> Company:
    company = book.company_of(db, entry.company_id)
    if company is None:
        raise Invalid("company_id", "Choose the company this record is about.")
    return company


def _checklist(
    answers: Sequence[Mapping[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[int]]:
    """(the answers as stored, the items answered "no" or "not sure")."""
    stored: list[dict[str, Any]] = []
    against: list[int] = []
    for row in answers or ():
        answer = str(row.get("answer") or "").strip().lower().replace(" ", "_")
        if answer not in ANSWERS:
            raise Invalid("checklist", "Each checklist answer is yes, no or not sure.")
        try:
            item = int(row.get("item") or 0)
        except (TypeError, ValueError):
            item = 0
        if not 1 <= item <= len(planner.QUESTIONS):
            raise Invalid("checklist", "A checklist item is numbered 1 to 7.")
        stored.append(
            {
                "item": item,
                "question": planner.QUESTIONS[item - 1],
                "answer": answer,
                "evidence": str(row.get("evidence") or "")[:500],
            }
        )
        if answer != "yes":
            against.append(item)
    return sorted(stored, key=lambda r: r["item"]), sorted(set(against))


def _fx(db: Session, ctx: Context, company: Company, given: float | None) -> float:
    """Units of the instrument's currency per EUR on the trade date: as typed, else the rate
    the last scan stored."""
    if given is not None:
        if given <= 0:
            raise Invalid("fx", "The exchange rate must be above zero.")
        return given
    rate = book.fx_per_eur(company.currency, db.get(Snapshot, company.id), ctx.signals)
    if rate is None:
        raise Invalid("fx", f"Type the {company.currency} per EUR rate of the trade.")
    return float(rate)


def _first_use(db: Session, ctx: Context, entry: Entry, by: str) -> None:
    """When the sleeve has a budget, its first use writes one cash row for it. Never when the
    owner starts with a cash row of his own."""
    if ctx.budget_eur <= 0 or entry.kind in portfolio.CASH_KINDS or book.has_cash_rows(db):
        return
    db.add(
        Transaction(
            kind="cash_in",
            trade_date=min(entry.trade_date, ctx.today),
            amount_eur=ctx.budget_eur,
            reasoning="Sleeve budget (HUB_TRADING_D_PCT), written at first use",
            created_by=book.SYSTEM,
            created_at=ctx.now,
        )
    )
    db.flush()


def _hype(db: Session, snapshot: Snapshot | None, price: float, ctx: Context) -> bool:
    """The hype guard: a buy within 10 % of the 5-year high, or above the normalized
    P/E the screen allows."""
    if snapshot is None:
        return False
    high = snapshot.high_5y or 0.0
    near_high = high > 0 and price >= (1 - ctx.params.plan.hype_high) * high
    version = (
        db.get(ValuationVersion, snapshot.valuation_version_id)
        if snapshot.valuation_version_id is not None
        else None
    )
    eps = version.eps_base if version is not None else None
    limit = ctx.params.screen.criteria["C8"].threshold
    return near_high or bool(eps and eps > 0 and price / eps > limit)


def _stage_text(snapshot: Snapshot | None) -> str:
    return stages.current(snapshot).text if snapshot is not None else ""


def _base(db: Session, ctx: Context, entry: Entry, by: str, **values: Any) -> Transaction:
    row = Transaction(
        kind=entry.kind,
        trade_date=entry.trade_date,
        company_id=entry.company_id,
        fees_eur=float(entry.fees_eur or 0.0),
        reasoning=entry.reasoning.strip(),
        created_by=by,
        created_at=ctx.now,
        **values,
    )
    db.add(row)
    db.flush()
    return row


def _settle(db: Session, ctx: Context, company: Company, entry: Entry, ref: str) -> stages.Applied:
    """Run the stage rules after a trade, at the newest price the database has (the trade's own
    price when there is none yet)."""
    snapshot = stages.ensure_snapshot(db, company, entry.trade_date)
    if snapshot.price is None and entry.price is not None:
        return stages.apply(db, ctx, company, session=entry.trade_date, price=entry.price, ref=ref)
    return stages.apply(db, ctx, company, session=snapshot.as_of, price=snapshot.price, ref=ref)


def _buy(
    db: Session, ctx: Context, entry: Entry, by: str, replaces: Transaction | None = None
) -> Recorded:
    company = _company(db, entry)
    quantity = _quantity(entry.quantity)
    if entry.price is None or entry.price <= 0:
        raise Invalid("price", "The price must be above zero.")
    if entry.size not in SIZES:
        raise Invalid("size", "The size is full or half.")
    if len(entry.reasoning.strip()) < MIN_REASONING:
        raise Invalid("reasoning", f"Say why, in at least {MIN_REASONING} characters.")
    fx = _fx(db, ctx, company, entry.fx)
    answers, against = _checklist(entry.checklist)
    snapshot = db.get(Snapshot, company.id)
    position = (
        db.get(Position, replaces.position_id)
        if replaces is not None and replaces.position_id
        else book.open_position(db, company.id)
    )
    thesis = book.current_thesis(db, company.id)
    first = position is None or (replaces is not None and replaces.tranche_no == 1)
    if entry.thesis and (entry.thesis.get("thesis") or "").strip():
        thesis = book.add_thesis(
            db,
            company.id,
            thesis=entry.thesis.get("thesis", ""),
            fear_narrative=entry.thesis.get("fear_narrative", ""),
            management_note=entry.thesis.get("management_note", ""),
            created_by=by,
            now=ctx.now,
        )
    if first and thesis is None:
        raise Invalid(
            "thesis", "The first buy needs the thesis: what the fear is and why it is overblown."
        )
    _first_use(db, ctx, entry, by)
    view = book.sleeve(db, ctx)  # the sleeve before this buy
    fills: Sequence[portfolio.Fill] = ()
    plan: Plan | None = None
    if position is not None:
        fills = book.position_state(db, position).fills
        plan = book.current_plan(db, position.id)
        if replaces is not None:
            fills = [f for f in fills if f.record_id < replaces.id]
    new_position = position is None
    if position is None:
        position = Position(company_id=company.id, opened_at=entry.trade_date, created_at=ctx.now)
        db.add(position)
        db.flush()
    stage_before = _stage_text(snapshot)
    if first or plan is None:
        size = entry.size if new_position or plan is None else plan.size
        plan = planner.new_plan(ctx, entry.price, size)
        later = [r for d, r in book.split_pairs(db, company.id) if d > entry.trade_date]
        for ratio in later:
            plan = plan.after_split(ratio)
    record = portfolio.Record(
        0, "buy", entry.trade_date, quantity, dec(entry.price), dec(fx), dec(entry.fees_eur or 0)
    )
    paid = float(record.gross_eur + record.fees_eur)
    tranche_no = (
        replaces.tranche_no if replaces is not None and replaces.tranche_no else len(fills) + 1
    )
    check = planner.audit(
        db,
        ctx,
        company,
        None if new_position else position,
        plan,
        price=entry.price,
        paid_eur=paid,
        filled=fills,
        day=entry.trade_date,
        view=view,
    )
    breaks: list[str] = []
    if against:
        breaks.append("checklist: " + ", ".join(str(n) for n in against))
    if check["allowed"] is False:
        breaks.append(f"outside_plan: {check['rule']}")
    if snapshot is not None and snapshot.buy_price and entry.price > snapshot.buy_price:
        breaks.append("above_buy_price")
    if _hype(db, snapshot, entry.price, ctx):
        breaks.append("hype_guard")
    row = _base(
        db,
        ctx,
        replace(entry, kind="buy" if tranche_no == 1 else "add"),
        by,
        position_id=position.id,
        quantity=str(quantity),
        price=entry.price,
        currency=company.currency,
        fx=fx,
        tranche_no=tranche_no,
        checklist=answers or None,
        rule_breaks=breaks,
        valuation_version_id=snapshot.valuation_version_id if snapshot else None,
        thesis_version_id=thesis.id if thesis else None,
        stage_at_trade=stage_before,
        risk_check=dict(check),
        corrects_id=replaces.id if replaces is not None else None,
    )
    if first:
        trigger = "first_buy" if new_position else "correction"
        book.add_plan(
            db,
            position,
            plan,
            trigger=trigger,
            source=f"record:{row.id}",
            created_by=by,
            now=ctx.now,
        )
    alerts: list[Alert] = []
    if check["allowed"] is False:
        text = alert_rules.risk_outside_plan(company.symbol, check["rule"], check["reason"])
        alert = outbox.add(db, alert_rules.draft("risk", text, f"record:{row.id}", company.id), ctx)
        if alert is not None:
            alerts.append(alert)
    if company.tracking != "owner":
        watch(db, ctx, company, holding=True)
    events: list[StageEvent] = []
    if replaces is not None and first:
        closed = stages.recheck_stop(db, ctx, company, cause="correction", ref=f"record:{row.id}")
        if closed is not None:
            events.append(closed)
    applied = _settle(db, ctx, company, entry, f"record:{row.id}")
    return Recorded(row, position, check, (*events, *applied.events), (*alerts, *applied.alerts))


def _sale(
    db: Session, ctx: Context, entry: Entry, by: str, replaces: Transaction | None = None
) -> Recorded:
    company = _company(db, entry)
    quantity = _quantity(entry.quantity)
    if entry.price is None or entry.price <= 0:
        raise Invalid("price", "The price must be above zero.")
    if len(entry.reasoning.strip()) < MIN_REASONING:
        raise Invalid("reasoning", f"Say why, in at least {MIN_REASONING} characters.")
    position = (
        db.get(Position, replaces.position_id)
        if replaces is not None and replaces.position_id
        else book.open_position(db, company.id)
    )
    if position is None:
        raise Invalid("company_id", f"There is no open position in {company.symbol} to sell.")
    fx = _fx(db, ctx, company, entry.fx)
    state = book.position_state(db, position)
    splits = book.split_pairs(db, company.id)
    selling = quantity * portfolio.split_factor(splits, entry.trade_date)
    was_closed = position.closed_at is not None
    if was_closed and abs(selling - state.quantity) > QUANTITY_SLACK:
        raise Invalid("quantity", "The position is closed: the quantity of its last sale stays.")
    if selling > state.quantity + QUANTITY_SLACK:
        raise Invalid(
            "quantity", f"You hold {state.quantity.normalize():f} shares: a sale cannot be larger."
        )
    closes = selling >= state.quantity - QUANTITY_SLACK
    snapshot = db.get(Snapshot, company.id)
    stage = stages.current(snapshot)
    reason = (entry.sale_reason or stage.reason or "other").strip()
    if reason not in SALE_REASONS:
        raise Invalid("sale_reason", "The reason is one of " + ", ".join(SALE_REASONS) + ".")
    lesson = (entry.lesson or "").strip()
    if closes and not lesson:
        raise Invalid("lesson", "The sale that closes a position needs its lesson.")
    row = _base(
        db,
        ctx,
        replace(entry, kind="sell" if closes else "trim"),
        by,
        position_id=position.id,
        quantity=str(quantity),
        price=entry.price,
        currency=company.currency,
        fx=fx,
        sale_reason=reason,
        lesson=lesson or None,
        valuation_version_id=snapshot.valuation_version_id if snapshot else None,
        thesis_version_id=getattr(book.current_thesis(db, company.id), "id", None),
        stage_at_trade=stage.text,
        risk_check={"allowed": True, "rule": "ok", "reason": "exits are always allowed"},
        corrects_id=replaces.id if replaces is not None else None,
    )
    if closes and not was_closed:
        after = book.position_state(db, position)
        position.closed_at = entry.trade_date
        position.exit_reason = reason
        position.result_eur = float(after.realized_eur)
        position.result_pct = float(after.result_pct) if after.result_pct is not None else None
        position.lesson = lesson
        db.flush()
    applied = _settle(db, ctx, company, entry, f"record:{row.id}")
    return Recorded(row, position, row.risk_check, applied.events, applied.alerts, closes)


def _cash(
    db: Session, ctx: Context, entry: Entry, by: str, replaces: Transaction | None
) -> Recorded:
    if entry.amount_eur is None or entry.amount_eur <= 0:
        raise Invalid("amount_eur", "The amount must be above zero.")
    company = position = None
    if entry.kind == "dividend":
        company = _company(db, entry)
        position = book.open_position(db, company.id)
        _first_use(db, ctx, entry, by)
    elif entry.kind == "cash_out":
        cash = book.sleeve(db, ctx).cash_eur
        if cash is not None and dec(entry.amount_eur) > cash + Decimal("0.005"):
            raise Invalid(
                "amount_eur", f"The sleeve holds EUR {cash:.2f} in cash: you cannot take out more."
            )
    row = _base(
        db,
        ctx,
        replace(entry, company_id=company.id if company else None),
        by,
        position_id=position.id if position else None,
        amount_eur=float(entry.amount_eur),
        corrects_id=replaces.id if replaces is not None else None,
    )
    return Recorded(row, position)


def record(
    db: Session, ctx: Context, entry: Entry, by: str, replaces: Transaction | None = None
) -> Recorded:
    """Record a trade, a cash row or a dividend."""
    if entry.trade_date > ctx.today:
        raise Invalid("trade_date", "A record cannot be dated in the future.")
    if (entry.fees_eur or 0.0) < 0:
        raise Invalid("fees_eur", "Fees cannot be negative.")
    if entry.kind in portfolio.BUYS:
        return _buy(db, ctx, entry, by, replaces)
    if entry.kind in portfolio.SALES:
        return _sale(db, ctx, entry, by, replaces)
    if entry.kind in (*portfolio.CASH_KINDS, "dividend"):
        return _cash(db, ctx, entry, by, replaces)
    raise Invalid("kind", "A record is a buy, add, trim, sell, dividend, cash_in or cash_out.")


def add_note(
    db: Session,
    ctx: Context,
    *,
    text: str,
    by: str,
    company_id: int | None = None,
    day: date | None = None,
) -> Transaction:
    """A journal note on a company or on the portfolio (text only)."""
    if not text.strip():
        raise Invalid("text", "A note needs some text.")
    if company_id is not None and db.get(Company, company_id) is None:
        raise Invalid("company_id", "No such company.")
    entry = Entry("note", day or ctx.today, company_id, reasoning=text)
    return _base(db, ctx, entry, by)


FAMILIES = (portfolio.BUYS, portfolio.SALES, portfolio.CASH_KINDS, ("dividend",), ("note",))


def correct(
    db: Session, ctx: Context, old: Transaction, entry: Entry, *, reason: str, by: str
) -> Recorded:
    """ "Correct": the old record is stamped void (and kept, with the reason) and a new one that
    points to it is written. Every derived number is worked out again; a corrected first buy
    gives the position's plan a new version (trigger ``correction``)."""
    if old.voided_at is not None:
        raise Conflict("This record was corrected already.")
    if not reason.strip():
        raise Invalid("reason", "A correction needs a reason.")
    family = next(f for f in FAMILIES if old.kind in f)
    if entry.kind not in family:
        raise Invalid("kind", f"A {old.kind} is corrected by a record of the same kind.")
    if old.company_id is not None and entry.company_id not in (None, old.company_id):
        raise Invalid("company_id", "A correction stays with its company.")
    entry = replace(entry, company_id=old.company_id if old.company_id else entry.company_id)
    old.voided_at, old.voided_by, old.voided_reason = ctx.now, by, reason.strip()
    db.flush()
    if entry.kind == "note":
        if not entry.reasoning.strip():
            raise Invalid("text", "A note needs some text.")
        return Recorded(_base(db, ctx, entry, by, corrects_id=old.id))
    done = record(db, ctx, entry, by, replaces=old)
    position = done.position
    if position is not None and entry.kind in (*portfolio.BUYS, *portfolio.SALES):
        _still_consistent(db, position)
    return done


def _still_consistent(db: Session, position: Position) -> None:
    """After a correction a position must still add up: never more sold than bought, and a
    closed one stays closed."""
    rows = [book.as_record(t) for t in book.position_records(db, position)]
    splits = book.split_pairs(db, position.company_id)
    held = Decimal(0)
    for r in sorted(rows, key=lambda r: (r.day, r.id)):
        shares = r.quantity * portfolio.split_factor(splits, r.day)
        if r.kind in portfolio.BUYS:
            held += shares
        elif r.kind in portfolio.SALES:
            held -= shares
        if held < -QUANTITY_SLACK:
            raise Invalid("quantity", "After this correction more shares would be sold than held.")
    if position.closed_at is not None and held > QUANTITY_SLACK:
        raise Invalid("quantity", "The position is closed: its buys and sales must still match.")
    if position.closed_at is None and held <= QUANTITY_SLACK and rows:
        raise Invalid("quantity", "This correction would sell the whole position: record a sale.")


# ---------------------------------------------------------------- checks and proposals


@dataclass(frozen=True)
class Resolved:
    flag: Flag
    proposal: Proposal | None = None
    events: tuple[StageEvent, ...] = ()
    alerts: tuple[Alert, ...] = ()


def resolve_flag(
    db: Session, ctx: Context, flag: Flag, *, outcome: str, note: str, by: str
) -> Resolved:
    """The owner answers a thesis check: intact (nothing changes; a discount it brought is
    proposed for removal), changed (he then changes an input) or broken (a sell signal)."""
    if flag.resolved_at is not None:
        raise Conflict("This thesis check was answered already.")
    if outcome not in FLAG_OUTCOMES:
        raise Invalid("outcome", "The outcome is intact, changed or broken.")
    if not note.strip():
        raise Invalid("note", "A thesis check is answered with a note.")
    company = db.get(Company, flag.company_id)
    if company is None:
        raise Invalid("flag", "The check has no company.")
    flag.resolved_at, flag.resolved_by = ctx.now, by
    flag.resolved_outcome, flag.resolved_note = outcome, note.strip()
    db.flush()
    for open_one in newsroom.open_proposals(db, company.id, "risk_discount"):
        if open_one.flag_id == flag.id:
            open_one.expired_at = ctx.now  # the check is answered: its proposal is moot
    proposal = None
    events: tuple[StageEvent, ...] = ()
    alerts: tuple[Alert, ...] = ()
    if outcome == "intact":
        proposal = newsroom.propose_removal(db, ctx, company, flag)
    elif outcome == "broken" and book.open_position(db, company.id) is not None:
        snapshot = stages.ensure_snapshot(db, company, ctx.today)
        stages.set_extras(snapshot, thesis_break=f"{flag.label or flag.tag}: you called it broken")
        applied = stages.apply(
            db, ctx, company, session=snapshot.as_of, price=snapshot.price, ref=f"flag:{flag.id}"
        )
        events, alerts = applied.events, applied.alerts
    db.flush()
    return Resolved(flag, proposal, events, alerts)


def _open_proposal(
    db: Session, ctx: Context, proposal: Proposal, version_no: int | None
) -> Company:
    if newsroom.proposal_status(proposal) != "open":
        raise Conflict(f"This proposal is {newsroom.proposal_status(proposal)} already.")
    if proposal.expires_at <= ctx.now:  # overdue, and the daily job has not closed it yet
        days = ctx.params.lifecycle.proposal_days
        raise Conflict(f"This proposal is expired already: it waited {days} days unanswered.")
    company = db.get(Company, proposal.company_id)
    if company is None:
        raise Invalid("proposal", "The proposal has no company.")
    current = store.current_version(db, company.id)
    now_at = current.version_no if current else 0
    if version_no is not None and version_no != now_at:
        raise Conflict(
            f"The valuation changed meanwhile (it is at version {now_at}): look at it again."
        )
    return company


def accept_proposal(
    db: Session,
    ctx: Context,
    proposal: Proposal,
    *,
    by: str,
    value: float | None = None,
    note: str = "",
    version_no: int | None = None,
) -> Revalued:
    """Accept a proposal: only now does the number change. ``value``: the sell point the owner
    wants instead of the proposed one. Writes a valuation version with trigger ``proposal`` and
    the owner as its actor."""
    company = _open_proposal(db, ctx, proposal, version_no)
    snapshot = db.get(Snapshot, company.id)
    fair_base = snapshot.fair_base if snapshot is not None else None
    target = value if value is not None else proposal.proposed_value
    if target is None or target <= 0:
        raise Invalid("value", "The sell point must be above zero.")
    source = str(proposal.basis.get("url") or "")
    reason = f"Accepted proposal {proposal.id}" + (f": {note.strip()}" if note.strip() else "")
    discount, discount_row = newsroom.active_discount(db, company.id)
    if proposal.kind == "risk_discount":
        if not fair_base:
            raise Invalid("value", "There is no fair value to take a discount from.")
        new = 1.0 - target / fair_base if value is not None else float(proposal.basis["discount"])
        if not 0 <= new < 1:
            raise Invalid("value", "A discounted sell point lies between zero and the fair value.")
        if discount_row is not None:
            store.clear_override(db, discount_row.id, by)
        store.add_override(
            db,
            company.id,
            "risk_discount",
            round(new, 6),
            reason=reason,
            created_by=by,
            source_url=source,
        )
    elif proposal.kind == "remove_discount":
        if discount_row is not None:
            store.clear_override(db, discount_row.id, by)
    else:  # model_target: the owner's own target gives way to the model's (or to ``value``)
        for row in db.scalars(
            select(Override).where(
                Override.company_id == company.id,
                Override.field == "fair_value_base",
                Override.cleared_at.is_(None),
            )
        ):
            store.clear_override(db, row.id, by)
        if value is not None:
            store.add_override(
                db,
                company.id,
                "fair_value_base",
                round(value / (1.0 - discount), 6),
                reason=reason,
                created_by=by,
            )
    proposal.decided_at, proposal.decided_by = ctx.now, by
    proposal.decided_decision, proposal.decided_value = "accepted", target
    proposal.decided_note = note.strip()
    db.flush()
    return revalue(db, ctx, company, cause="proposal", source=f"proposal:{proposal.id}", actor=by)


def reject_proposal(
    db: Session,
    ctx: Context,
    proposal: Proposal,
    *,
    by: str,
    note: str = "",
    version_no: int | None = None,
) -> Proposal:
    """Reject a proposal: nothing changes but its stamps."""
    _open_proposal(db, ctx, proposal, version_no)
    proposal.decided_at, proposal.decided_by = ctx.now, by
    proposal.decided_decision, proposal.decided_note = "rejected", note.strip()
    db.flush()
    return proposal


# ----------------------------------------------------------------------- gauge and risk


def type_gauge(db: Session, ctx: Context, value: float) -> Reading:
    """The owner types the Shiller P/E (the fallback when the file cannot be fetched)."""
    if not 0 < value < 200:
        raise Invalid("value", "The Shiller P/E is a number like 37.8.")
    reading = Reading(ctx.today.replace(day=1), float(value), "typed")
    store.save_gauge(db, [reading])
    return reading


def pause_if_due(db: Session, ctx: Context, view: book.Sleeve) -> RiskEvent | None:
    """The kill switch: with a budget set, the sleeve is paused when it stands 25 % (the
    setting) under its peak. One risk event and one risk alert, in the same transaction."""
    if not view.has_budget or view.paused or view.peak_eur <= 0:
        return None
    fall = book.drawdown(view)
    limit = dec(ctx.signals.kill_for("D"))
    if fall < limit:
        return None
    text = alert_rules.risk_paused(limit)
    event = book.add_risk_event(
        db,
        "paused",
        by=book.SYSTEM,
        reason=f"down {float(fall) * 100:.0f}% from its peak: no new buys until `risk reset D`",
        peak_eur=view.peak_eur,
        deposits_eur=view.deposits_eur,
        now=ctx.now,
    )
    outbox.add(db, alert_rules.draft("risk", text, f"paused:{event.id}"), ctx)
    return event


def risk_reset(db: Session, ctx: Context, by: str) -> RiskEvent | None:
    """``risk reset D``: the pause ends and the peak starts again at the sleeve's value now.
    ``None`` when the sleeve is not paused."""
    view = book.sleeve(db, ctx)
    if not view.paused:
        return None
    return book.add_risk_event(
        db,
        "reset",
        by=by,
        reason="reset by the owner",
        peak_eur=view.equity_eur,
        deposits_eur=view.deposits_eur,
        now=ctx.now,
    )
