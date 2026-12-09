"""The buy planner: it collects what the risk layer needs to know about a sleeve D buy and asks
it. ``risk.py`` stays the only place that allows or denies.

- :func:`plan_buy` is ``POST /plan`` and the plan in an alert: which tranche a buy would be,
  its size, the stop, the worst case and the risk decision. It writes nothing.
- :func:`audit` runs the very same check on a buy the owner recorded. A recorded buy is never
  refused (it already happened at the broker): the result is stored on the record.
- :func:`checklist` is the evidence next to the seven questions of the buy checklist (1.3).

The inputs come from the Hub database: positions and cash from the records, the peak and the
day and week starts from ``equity_days``. When the JSON paper ledger of sleeves A to OH exists
its equity is added for the account-level daily and weekly loss rules; otherwise D stands alone.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading import risk
from homehub_trading.contrarian import book, portfolio, sizing
from homehub_trading.contrarian.book import Context, Sleeve
from homehub_trading.contrarian.lifecycle import EXIT_DUE, SELL_SIGNAL, Stage
from homehub_trading.contrarian.models import (
    Company,
    CompanyNews,
    Flag,
    Position,
    Snapshot,
    ValuationVersion,
)
from homehub_trading.contrarian.sizing import Plan, dec, shown
from homehub_trading.risk import AccountRisk, Decision, RiskLimits, SleeveRisk, Tranche
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals import types
from homehub_trading.signals.types import Action, Signal

QUALITY_GATE = ("C2", "C3", "C4", "C5", "C10", "C12")  # the hard quality checks of the gate
SUPPORT_FLAGS = ("capitulation", "double_bottom", "channel_low", "near_5y_low")
NOT_CHECKED = "not checked: no budget set"
FORCED_EXITS = ("stop", "thesis_break")
QUESTIONS = (
    "Down significantly while revenue and cash flow grow?",
    "Fear narrative overblown or priced in?",
    "Free cash flow positive, debt manageable?",
    "Price below my conservative fair value?",
    "Chart near support or after capitulation, not mid-fall?",
    "Do I trust management?",
    "Can I sleep if it drops another 30 %?",
)


def limits(ctx: Context) -> RiskLimits:
    return RiskLimits.from_settings(ctx.signals, d_max_positions=ctx.params.plan.max_positions)


def paper_account(signals: SignalsSettings) -> tuple[float, float, float] | None:
    """(equity, day start, week start) of the JSON paper ledger of sleeves A to OH, read-only;
    ``None`` when there is none (a web process has no data dir, a new install no ledger)."""
    path = signals.data_dir / "paper" / "ledger.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        equity = sum(float(b["equity_eur"]) for b in data["books"].values())
        day_start = float(data.get("day_start_eur") or equity)
        week_start = float(data.get("week_start_eur") or equity)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return equity, day_start, week_start


def account(db: Session, ctx: Context, view: Sleeve) -> AccountRisk:
    """The account as the risk layer sees it for a sleeve D buy."""
    starts = book.starts(db, view, ctx.today)
    equity = float(view.equity_eur)
    day_start, week_start = float(starts.day_start_eur), float(starts.week_start_eur)
    paper = paper_account(ctx.signals)
    if paper is not None:
        equity, day_start, week_start = (
            equity + paper[0],
            day_start + paper[1],
            week_start + paper[2],
        )
    held = {
        h.company.symbol: types.Position(
            sleeve="D",
            symbol=h.company.symbol,
            qty=float(h.state.quantity),
            entry_price=float(h.plan.first_entry) if h.plan else 0.0,
            entry_day=h.position.opened_at,
            cost_eur=float(h.state.cost_eur),
            currency=h.company.currency,
            stop=float(h.plan.stop) if h.plan else None,
        )
        for h in view.holdings
    }
    sleeves: dict[types.Sleeve, SleeveRisk] = {}
    if view.has_budget:
        sleeves["D"] = SleeveRisk(
            equity_eur=float(view.equity_eur),
            cash_eur=float(view.cash_eur or 0),
            peak_eur=float(view.peak_eur),
            paused=view.paused,
            paused_reason=view.paused_reason,
            positions=held,
        )
    return AccountRisk(ctx.today, equity, day_start, week_start, sleeves)


# ------------------------------------------------------------------- the gate's facts


def stage_of(snapshot: Snapshot | None) -> tuple[str | None, str]:
    """(stage, sell reason) as the snapshot holds them."""
    if snapshot is None:
        return None, ""
    return snapshot.stage, str((snapshot.extras or {}).get("signal") or "")


def open_major_checks(db: Session, company_id: int) -> list[Flag]:
    return list(
        db.scalars(
            select(Flag).where(
                Flag.company_id == company_id,
                Flag.severity == "major",
                Flag.resolved_at.is_(None),
            )
        )
    )


def failed_quality(snapshot: Snapshot | None) -> tuple[str, ...]:
    """The hard quality checks of the thesis gate that fail on the newest filing."""
    if snapshot is None:
        return ()
    return tuple(
        c["id"]
        for c in snapshot.criteria or []
        if c.get("id") in QUALITY_GATE and c.get("mode") == "hard" and not c.get("passed")
    )


def is_caution(snapshot: Snapshot | None) -> bool:
    """The caution flag as the last scan applied it: the rule, or the owner's switch (2.9)."""
    extras = (snapshot.extras or {}) if snapshot is not None else {}
    return bool(extras.get("caution"))


def forced_exit(db: Session, position: Position) -> str:
    """``stop`` or ``thesis_break`` when the position was closed on that, else "".

    The stage at the closing sale decides, not only the reason the owner typed: a sale while
    the stop signal stood is a forced exit whatever its reason says, or the wait could be
    skipped by choosing "other"."""
    if position.exit_reason in FORCED_EXITS:
        return position.exit_reason
    signals = {Stage(SELL_SIGNAL, r).text: r for r in FORCED_EXITS}
    for row in reversed(book.position_records(db, position)):
        if row.kind == "sell" and row.voided_at is None:
            return signals.get(row.stage_at_trade or "", "")
    return ""


def reentry_block(db: Session, ctx: Context, company: Company) -> str:
    """Why a new first tranche in this company must wait (rule ``reentry``), or "".

    After a position was closed on a stop or a thesis break: 60 trading days, and a filing
    newer than the exit must have been valued. Otherwise closing and reopening would be a
    fourth tranche by another name.
    """
    last = book.last_exit(db, company.id)
    forced = forced_exit(db, last) if last is not None else ""
    if last is None or last.closed_at is None or not forced:
        return ""
    wait = ctx.params.plan.reentry_sessions
    passed = book.sessions_between(last.closed_at, ctx.today)
    why = "a stop" if forced == "stop" else "a thesis break"
    if passed < wait:
        return f"closed on {why} {passed} sessions ago: a new position waits {wait} sessions"
    newest = db.scalars(
        select(ValuationVersion.filing_date)
        .where(ValuationVersion.company_id == company.id)
        .order_by(ValuationVersion.version_no.desc())
        .limit(1)
    ).first()
    if newest is None or newest <= last.closed_at:
        return f"closed on {why}: no filing newer than the exit has been valued yet"
    return ""


def tranche(
    db: Session,
    ctx: Context,
    company: Company,
    position: Position | None,
    plan: Plan,
    *,
    suggested: bool,
    filled: Sequence[portfolio.Fill] = (),
    day: date | None = None,
) -> Tranche:
    """The facts of one buy for the risk layer. ``filled``: the buys before this one."""
    snapshot = db.get(Snapshot, company.id)
    stage, reason = stage_of(snapshot)
    valued = snapshot is not None and snapshot.valuation_status in ("valued", "manual")
    last = max((f.day for f in filled), default=None)
    return Tranche(
        plan=plan,
        params=ctx.params.plan,
        tranche_no=len(filled) + 1,
        suggested=suggested,
        filled_eur=float(sum((f.eur for f in filled), portfolio.ZERO)),
        half_only=is_caution(snapshot),
        reentry=reentry_block(db, ctx, company) if position is None else "",
        open_major_check=bool(open_major_checks(db, company.id)),
        failed_quality=failed_quality(snapshot),
        buy_price=snapshot.buy_price if snapshot is not None and valued else None,
        sessions_since_last=book.sessions_between(last, day or ctx.today) if last else None,
        exit_due=stage == SELL_SIGNAL and reason in EXIT_DUE,
    )


def decide(
    db: Session,
    ctx: Context,
    company: Company,
    request: Tranche,
    *,
    price: float,
    size_eur: float,
    view: Sleeve | None = None,
) -> Decision:
    """Ask ``risk.check`` about one sleeve D buy."""
    view = view or book.sleeve(db, ctx)
    signal = Signal(
        sleeve="D",
        symbol=company.symbol,
        action=Action.BUY,
        price=price,
        asof=ctx.today,
        valid_until=ctx.today,
        stop=float(request.plan.stop),
        size_eur=size_eur,
        currency=company.currency,
    )
    return risk.check(signal, account(db, ctx, view), limits(ctx), request)


# ---------------------------------------------------------------------- the buy plan


@dataclass(frozen=True)
class BuyPlan:
    """What a buy at this price would be (``POST /plan``)."""

    company: Company
    tranche_no: int
    plan: Plan
    decision: Decision
    has_budget: bool
    quantity: Decimal | None  # the shares the tranche buys at this price
    capital_eur: float
    checklist: tuple[Mapping[str, Any], ...]

    @property
    def worst_loss_pct_capital(self) -> float:
        return float(self.plan.worst_loss_eur) / self.capital_eur if self.capital_eur else 0.0


def new_plan(ctx: Context, price: float | Decimal, size: str = "full") -> Plan:
    return sizing.make_plan(
        price,
        capital_eur=ctx.signals.capital_eur,
        risk_per_trade=ctx.signals.risk_per_trade,
        sleeve_budget_eur=ctx.budget_eur,
        p=ctx.params.plan,
        size=size,
    )


def plan_buy(
    db: Session,
    ctx: Context,
    company: Company,
    price: float,
    size: str = "full",
    view: Sleeve | None = None,
) -> BuyPlan:
    """The next buy of a company at ``price``: tranche 1 of a new plan, or the next tranche of
    the open position's plan. Writes nothing."""
    view = view or book.sleeve(db, ctx)
    position = book.open_position(db, company.id)
    fills: Sequence[portfolio.Fill] = ()
    plan: Plan | None = None
    if position is not None:
        plan = book.current_plan(db, position.id)
        fills = book.position_state(db, position).fills
    if plan is None:
        plan = new_plan(ctx, price, size)
    request = tranche(db, ctx, company, position, plan, suggested=True, filled=fills)
    decision = decide(
        db, ctx, company, request, price=price, size_eur=float(plan.tranche_eur), view=view
    )
    snapshot = db.get(Snapshot, company.id)
    fx = book.fx_per_eur(company.currency, snapshot, ctx.signals)
    quantity = plan.tranche_eur * fx / dec(price) if fx is not None and price > 0 else None
    return BuyPlan(
        company=company,
        tranche_no=request.tranche_no,
        plan=plan,
        decision=decision,
        has_budget=view.has_budget,
        quantity=quantity,
        capital_eur=ctx.signals.capital_eur,
        checklist=checklist(db, ctx, company, price, plan),
    )


def audit(
    db: Session,
    ctx: Context,
    company: Company,
    position: Position | None,
    plan: Plan,
    *,
    price: float,
    paid_eur: float,
    filled: Sequence[portfolio.Fill],
    day: date,
    view: Sleeve,
) -> dict[str, Any]:
    """The risk decision on a buy the owner recorded, as it is stored on the record. With no
    budget set there is nothing to check against."""
    if not view.has_budget:
        return {"allowed": None, "rule": "", "reason": NOT_CHECKED}
    request = tranche(db, ctx, company, position, plan, suggested=False, filled=filled, day=day)
    d = decide(db, ctx, company, request, price=price, size_eur=paid_eur, view=view)
    return {"allowed": d.allowed, "rule": d.rule, "reason": d.reason}


def gate(
    db: Session, ctx: Context, holding: book.Holding, view: Sleeve
) -> tuple[int | None, Decision | None]:
    """(the next tranche of a holding, the risk decision on buying it at the last price).
    ``(None, None)`` when the plan is filled or nothing is known to decide on."""
    plan, price = holding.plan, holding.quote.price
    if plan is None:
        return None, None
    number = holding.tranches_filled + 1
    if number > plan.tranches:
        return None, None
    if price is None:
        return number, None
    request = tranche(
        db, ctx, holding.company, holding.position, plan, suggested=True, filled=holding.state.fills
    )
    decision = decide(
        db,
        ctx,
        holding.company,
        request,
        price=float(price),
        size_eur=float(plan.tranche_eur),
        view=view,
    )
    return number, decision


# ----------------------------------------------------------------------- the checklist


def news_tags(db: Session, company_id: int, since_day: str | None, ctx: Context) -> list[str]:
    """The tags of the stories about a company since its price high (a year back when the
    high is not known): the evidence of checklist item 2."""
    since = datetime.combine(ctx.today - timedelta(days=365), time(0, 0))
    if since_day:
        since = datetime.combine(date.fromisoformat(since_day), time(0, 0))
    rows = db.scalars(
        select(CompanyNews).where(
            CompanyNews.company_id == company_id,
            CompanyNews.kind == "about",
            CompanyNews.dismissed_at.is_(None),
            CompanyNews.published_at >= since,
        )
    )
    return sorted({str(t["tag"]) for r in rows for t in r.tags or [] if t.get("tag")})


def _criterion(snapshot: Snapshot | None, cid: str) -> Mapping[str, Any] | None:
    if snapshot is None:
        return None
    return next((c for c in snapshot.criteria or [] if c.get("id") == cid), None)


def _evidence(snapshot: Snapshot | None, ids: Sequence[str]) -> tuple[str, bool | None]:
    """The criteria as words ("C1 Crashed: pass (0.62)") and whether all of them pass."""
    words, results = [], []
    for cid in ids:
        c = _criterion(snapshot, cid)
        if c is None:
            continue
        value = c.get("value")
        shown_value = "" if value is None else f" ({value:.2f})"
        words.append(
            f"{cid} {c.get('name', '')}: {'pass' if c.get('passed') else 'fail'}{shown_value}"
        )
        if c.get("mode") == "hard":
            results.append(bool(c.get("passed")))
    return "; ".join(words), (all(results) if results else None)


def _prefill(passed: bool | None) -> str | None:
    return None if passed is None else ("yes" if passed else "no")


def checklist(
    db: Session, ctx: Context, company: Company, price: float | None, plan: Plan | None
) -> tuple[Mapping[str, Any], ...]:
    """The seven questions with the evidence the app has. Items 1, 3, 4 and 5 come prefilled;
    2, 6 and 7 are the owner's."""
    snapshot = db.get(Snapshot, company.id)
    extras = (snapshot.extras or {}) if snapshot is not None else {}
    flags = list(snapshot.flags) if snapshot is not None else []
    one, one_ok = _evidence(snapshot, ("C1", "C2", "C3"))
    three, three_ok = _evidence(snapshot, ("C3", "C4", "C5", "C6", "C7"))
    fair = snapshot.fair_cons if snapshot is not None else None
    buy = snapshot.buy_price if snapshot is not None else None
    four = "not valued"
    four_ok: bool | None = None
    if fair is not None and price is not None:
        four = f"price {shown(price)}, conservative value {shown(fair)}"
        four += f", buy price {shown(buy)}" if buy is not None else ""
        four_ok = price < fair
    support = [f for f in flags if f in SUPPORT_FLAGS]
    knife = "falling_knife" in flags
    five = ", ".join(f.replace("_", " ") for f in [*support, *(["falling knife"] if knife else [])])
    five_ok: bool | None = (bool(support) and not knife) if snapshot is not None else None
    tags = news_tags(db, company.id, extras.get("high_day"), ctx)
    two = str(extras.get("implied_sentence") or "")
    if tags:
        two = (two + " " if two else "") + "News since the fall: " + ", ".join(tags)
    six = "caution flag" if is_caution(snapshot) else ""
    if "management" in tags:
        six = (six + "; " if six else "") + "management changes in the news"
    seven = ""
    if plan is not None and plan.planned_eur > 0:
        loss = plan.planned_eur * Decimal("0.3")
        share = float(loss) / ctx.signals.capital_eur * 100
        seven = f"-30 % on the full planned position = -EUR {loss:.0f}, {share:.1f} % of capital"
    rows = (
        (one, _prefill(one_ok)),
        (two, None),
        (three, _prefill(three_ok)),
        (four, _prefill(four_ok)),
        (five or "no timing flag", _prefill(five_ok)),
        (six, None),
        (seven, None),
    )
    return tuple(
        {"item": n, "question": QUESTIONS[n - 1], "evidence": evidence, "prefill": prefill}
        for n, (evidence, prefill) in enumerate(rows, start=1)
    )
