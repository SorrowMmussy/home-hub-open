"""What the REST API answers: plain JSON-ready values built from the Hub database.

Read-only. Money is a number with a currency next to it (``*_eur`` is EUR), a quantity is a
decimal string, a date is ``YYYY-MM-DD`` and a time is UTC. Text that came from the internet
(story titles, summaries) is passed on as plain text: the UI never renders it as HTML.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import (
    book,
    follow,
    newsroom,
    planner,
    portfolio,
    research,
    screen,
    stages,
    store,
)
from homehub_trading.contrarian import gauge as gauge_rules
from homehub_trading.contrarian import valuation as val
from homehub_trading.contrarian.book import Context, Holding, Sleeve
from homehub_trading.contrarian.lifecycle import SELL_SIGNAL
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    CompanyNews,
    Digest,
    Flag,
    ManualPrice,
    Override,
    Position,
    PositionPlan,
    Proposal,
    ResearchNote,
    Snapshot,
    SplitEvent,
    StageEvent,
    Thesis,
    Transaction,
    ValuationVersion,
)
from homehub_trading.contrarian.sizing import Plan, shown

TIMING_WORDS = (
    ("falling_knife", "Mid-fall: wait"),
    ("capitulation", "After capitulation"),
    ("double_bottom", "Double bottom"),
    ("channel_low", "Channel low"),
)
SIGNAL_WORDS = {
    "sell_point": "reached its sell point",
    "stop": "hit its stop: sell",
    "thesis_break": "thesis break: sell",
}
JOURNAL_GROUPS = {
    "buys": portfolio.BUYS,
    "sales": portfolio.SALES,
    "cash": (*portfolio.CASH_KINDS, "dividend"),
    "notes": ("note",),
}
RANGES = {"1y": 365, "3y": 3 * 365, "5y": 5 * 365}


def num(value: Decimal | float | None, places: int = 6) -> float | None:
    return None if value is None else round(float(value), places)


def utc(value: datetime | None) -> str | None:
    return None if value is None else value.replace(tzinfo=UTC).isoformat(timespec="seconds")


def day(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def company_ref(company: Company) -> dict[str, Any]:
    return {
        "id": company.id,
        "symbol": company.symbol,
        "name": company.name,
        "exchange": company.exchange,
        "currency": company.currency,
    }


def quote_out(q: book.Quote) -> dict[str, Any] | None:
    if q.price is None:
        return None
    return {"value": num(q.price), "as_of": day(q.as_of), "source": q.source, "stale": q.stale}


def stage_out(snapshot: Snapshot | None) -> tuple[str | None, str | None]:
    stage = stages.current(snapshot)
    return stage.name, (stage.reason or None)


# ----------------------------------------------------------------------------- holdings


def tranches_out(db: Session, ctx: Context, h: Holding, view: Sleeve) -> dict[str, Any]:
    plan = h.plan
    number, decision = planner.gate(db, ctx, h, view)
    level = plan.level(number) if plan is not None and number is not None else None
    blocked = None
    if number is not None and decision is not None and not decision.allowed:
        blocked = decision.reason
    return {
        "filled": h.tranches_filled,
        "planned": plan.tranches if plan is not None else 0,
        "next": number,
        "next_at": num(shown(level)) if level is not None else None,
        "next_open": bool(decision is not None and decision.allowed),
        "blocked_by": blocked,
    }


def holding_out(db: Session, ctx: Context, h: Holding, view: Sleeve) -> dict[str, Any]:
    snapshot = db.get(Snapshot, h.company.id)
    stage, signal = stage_out(snapshot)
    n = h.numbers
    outside = sorted(
        {
            b
            for t in book.position_records(db, h.position)
            for b in (t.rule_breaks or [])
            if b.startswith("outside_plan")
        }
    )
    extras = (snapshot.extras or {}) if snapshot is not None else {}
    version = (
        db.get(ValuationVersion, snapshot.valuation_version_id)
        if snapshot is not None and snapshot.valuation_version_id
        else None
    )
    share = portfolio.weight(n.value_eur, view.weight_base)
    return {
        "company": company_ref(h.company),
        "position_id": h.position.id,
        "stage": stage,
        "signal": signal,
        "quantity": f"{h.state.quantity.normalize():f}",
        "avg_cost": num(h.state.avg_cost, 4),
        "cost_eur": num(h.state.cost_eur, 2),
        "price": quote_out(h.quote),
        "value_eur": num(n.value_eur, 2),
        "weight": num(share, 4),
        "pnl_eur": num(n.pnl_eur, 2),
        "pnl_pct": num(n.pnl_pct, 4),
        "realized_eur": num(h.state.realized_eur, 2),
        "sell_point": num(h.sell_point, 4),
        "to_sell_pct": num(n.to_sell_pct, 4),
        "to_sell_abs": num(n.to_sell_abs, 4),
        "progress": num(n.progress, 4),
        "sell_under_cost": n.sell_under_cost,
        "stop": num(shown(h.plan.stop)) if h.plan is not None else None,
        "to_stop_pct": num(n.to_stop_pct, 4),
        "tranches": tranches_out(db, ctx, h, view),
        "flags": [
            {"id": f.id, "tag": f.tag, "severity": f.severity, "label": f.label}
            for f in newsroom.open_flags(db, h.company.id)
        ],
        "proposals": len(newsroom.open_proposals(db, h.company.id)),
        "valuation_version_no": version.version_no if version is not None else None,
        "plan_version_no": h.plan_version_no,
        "size": h.plan.size if h.plan is not None else None,
        "outside_plan": outside,
        "large": bool(share is not None and share > Decimal(str(ctx.params.plan.max_weight))),
        "unusual_move": "unusual_move" in (snapshot.flags if snapshot is not None else []),
        "results_out": extras.get("results_out"),
        "opened_at": day(h.position.opened_at),
    }


def sleeve_out(ctx: Context, view: Sleeve) -> dict[str, Any]:
    cash_weight = (
        view.cash_eur / view.equity_eur
        if view.cash_eur is not None and view.equity_eur > 0
        else None
    )
    priced = [h for h in view.holdings if h.numbers.pnl_eur is not None]
    pnl = sum((h.numbers.pnl_eur or Decimal(0) for h in priced), Decimal(0))
    cost = sum((h.state.cost_eur for h in priced), Decimal(0))
    drift = view.budget_drift
    return {
        "has_budget": view.has_budget,
        "budget_eur": num(view.budget_eur, 2) if view.has_budget else None,
        "value_eur": num(view.equity_eur, 2),
        "cash_eur": num(view.cash_eur, 2),
        "cash_weight": num(cash_weight, 4),
        "invested_eur": num(view.value_eur, 2),
        "cost_eur": num(view.invested_eur, 2),
        "pnl_eur": num(pnl, 2),
        "pnl_pct": num(pnl / cost, 4) if cost > 0 else None,
        "positions": len(view.holdings),
        "max_positions": ctx.params.plan.max_positions,
        "unpriced": view.unpriced,
        "paused": view.paused,
        "paused_reason": view.paused_reason or None,
        "peak_eur": num(view.peak_eur, 2),
        "budget_hint": None
        if drift is None
        else (
            f"Budget is EUR {view.budget_eur:,.0f}, "
            f"cash rows add up to EUR {view.deposits_eur:,.0f}"
        ),
        "note": None
        if view.has_budget
        else "Set the sleeve's budget to see cash, sizes and risk checks.",
    }


def holdings(db: Session, ctx: Context) -> dict[str, Any]:
    view = book.sleeve(db, ctx)
    rows = [holding_out(db, ctx, h, view) for h in view.holdings]
    dates = [r["price"]["as_of"] for r in rows if r["price"]]
    return {"as_of": max(dates, default=None), "sleeve": sleeve_out(ctx, view), "rows": rows}


# --------------------------------------------------------------------- scanner lists


def _timing(flags: Sequence[str]) -> str | None:
    return next((words for name, words in TIMING_WORDS if name in flags), None)


def candidate_out(company: Company, s: Snapshot) -> dict[str, Any]:
    extras = s.extras or {}
    stage, signal = stage_out(s)
    return {
        "company": company_ref(company),
        "tier": s.tier,
        "rank": s.rank,
        "score": round(s.score or 0.0, 1),
        "badges": {
            "caution": bool(extras.get("caution")),
            "net_cash": bool(extras.get("net_cash")),
        },
        "drawdown": s.drawdown,
        "the_fall": extras.get("old_price_text") or None,
        "years_back": s.years_back,
        "revenue_multiple": s.revenue_multiple,
        "price": s.price,
        "price_as_of": day(s.as_of) if s.price is not None else None,
        "buy_price": s.buy_price,
        "fair_cons": s.fair_cons,
        "sell_point": s.sell_point,
        "vs_buy_price": s.price / s.buy_price - 1 if s.price and s.buy_price else None,
        "upside": s.sell_point / s.price - 1 if s.price and s.sell_point else None,
        "timing": _timing(s.flags or []),
        "valuation_status": s.valuation_status,
        "tracking": company.tracking,
        "stage": stage,
        "signal": signal,
        "growth_3y": extras.get("growth_3y"),
        "roic": extras.get("roic"),
        "unusual_move": "unusual_move" in (s.flags or []),
        "screen_fails": list(extras.get("failed_hard", [])),
    }


def screened(company: Company, s: Snapshot) -> bool:
    """A universe member the screen has scored (it has its criteria)."""
    return company.in_universe and bool(s.criteria)


def funnel(rows: Iterable[tuple[Company, Snapshot]]) -> dict[str, int]:
    """The screen's funnel over the universe members it screened. A tracked company
    outside the universe, or one never screened (no criteria, where every missing criterion
    would count as passed), is not in it, nor in the candidates' list and counts."""
    return screen.funnel(
        ({c["id"]: bool(c["passed"]) or c["mode"] != "hard" for c in s.criteria}, s.tier)
        for company, s in rows
        if screened(company, s)
    )


def gauge_out(db: Session, today: date) -> dict[str, Any] | None:
    g = gauge_rules.gauge(store.gauge_readings(db), today)
    if g is None:
        return None
    return {
        "value": g.value,
        "month": day(g.month),
        "percentile_all": g.percentile_all,
        "percentile_recent": g.percentile_recent,
        "regime": g.regime,
        "stale": g.stale,
        "source": g.source,
        "typed_in": g.source == "typed",
        "cash_is_fine": g.cash_is_fine,
        "line": gauge_rules.gauge_line(g),
    }


def candidates(
    db: Session,
    ctx: Context,
    *,
    tier: str | None = None,
    q: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """The scanner's list: tier by tier, best first. Without any price it is the quality list
    (ranked on fundamentals only) and ``priced`` says so."""
    every = store.snapshots(db, light=True)
    priced = any(s.price is not None for _, s in every)
    # the scanner's finds: the universe members it screened, as the funnel counts them (a
    # tracked company outside the universe is on the watchlist or the holdings instead)
    found = [(c, s) for c, s in every if screened(c, s)]
    listed = [(c, s) for c, s in found if s.tier in ("gem", "near", "on_sale")]
    if not priced:
        listed = sorted(found, key=lambda r: screen.rank_key(r[1].score, None, r[0].symbol))
    counts = {name: sum(1 for _, s in found if s.tier == name) for name in screen.TIERS}
    if tier:
        listed = [(c, s) for c, s in listed if s.tier == tier]
    if q:
        needle = q.strip().lower()
        listed = [
            (c, s) for c, s in listed if needle in c.symbol.lower() or needle in c.name.lower()
        ]
    page = listed[offset : offset + limit]
    store.fill(db, page)
    return {
        "as_of": day(max((s.as_of for _, s in every), default=None)),
        "priced": priced,
        "funnel": funnel(every),
        "counts": counts,
        "total": len(listed),
        "limit": limit,
        "offset": offset,
        "rows": [candidate_out(c, s) for c, s in page],
        "gauge": gauge_out(db, ctx.today),
    }


def watchlist(db: Session, ctx: Context) -> dict[str, Any]:
    """Tracked companies without a position."""
    held = book.held_company_ids(db)
    rows = []
    for company in newsroom.tracked(db):
        if company.id in held:
            continue
        snapshot = db.get(Snapshot, company.id)
        row: dict[str, Any] = (
            candidate_out(company, snapshot)
            if snapshot is not None
            else {"company": company_ref(company), "tracking": company.tracking, "stage": None}
        )
        row["checks"] = len(newsroom.open_flags(db, company.id))
        row["price_stale"] = book.quote(db, company, ctx).stale
        rows.append(row)
    return {"rows": rows, "max_tracked": ctx.params.news.max_tracked}


def attention(db: Session, view: Sleeve) -> list[dict[str, Any]]:
    """What needs the owner, most urgent first: sell signals, proposals, thesis checks."""
    items: list[dict[str, Any]] = []
    order = {"stop": 0, "thesis_break": 1, "sell_point": 2}
    signals = []
    for h in view.holdings:
        stage, signal = stage_out(db.get(Snapshot, h.company.id))
        if stage == SELL_SIGNAL and signal:
            signals.append((order.get(signal, 9), h.company, signal))
    for _, company, signal in sorted(signals, key=lambda r: (r[0], r[1].symbol)):
        items.append(
            {
                "kind": signal,
                "company": company_ref(company),
                "text": f"{company.symbol} {SIGNAL_WORDS.get(signal, signal)}",
            }
        )
    waiting = newsroom.open_proposals(db)
    if waiting:
        text = "1 target proposal" if len(waiting) == 1 else f"{len(waiting)} target proposals"
        items.append({"kind": "proposals", "company": None, "text": text})
    major = newsroom.open_flags(db, severity="major")
    if major:
        text = "1 thesis check" if len(major) == 1 else f"{len(major)} thesis checks"
        items.append({"kind": "thesis_checks", "company": None, "text": text})
    return items


def summary(db: Session, ctx: Context, status: Mapping[str, Any]) -> dict[str, Any]:
    view = book.sleeve(db, ctx)
    every = store.snapshots(db)
    held = book.held_company_ids(db)
    watched = [c for c in newsroom.tracked(db) if c.id not in held]
    stages_now = [stage_out(db.get(Snapshot, h.company.id)) for h in view.holdings]
    u = status["universe"]
    line = f"Scanned {u['companies']:,} companies"
    daily = status["runs"].get("daily")
    if daily:
        line += f" · daily scan {daily['started_at'].replace('T', ' ')[:16]} UTC"
    return {
        "sleeve": sleeve_out(ctx, view),
        "counts": {
            "holdings": len(view.holdings),
            "sell_signals": sum(1 for stage, _ in stages_now if stage == SELL_SIGNAL),
            "buy_zone": sum(1 for _, s in every if s.tier == "gem"),
            "candidates": sum(1 for _, s in every if s.tier in ("gem", "near", "on_sale")),
            "watchlist": len(watched),
        },
        "attention": attention(db, view),
        "gauge": gauge_out(db, ctx.today),
        "scanner": {
            "state": status["state"],
            "line": line,
            "prices": status["prices"],
            "sec_contact": status["sec_contact"],
        },
    }


# ----------------------------------------------------------------------------- company


def version_out(v: ValuationVersion) -> dict[str, Any]:
    return {
        "id": v.id,
        "version_no": v.version_no,
        "trigger": v.trigger,
        "source": v.source,
        "actor": v.actor,
        "accession": v.accession,
        "filing_date": day(v.filing_date),
        "status": v.status,
        "eps_cons": v.eps_cons,
        "eps_base": v.eps_base,
        "growth_cons": v.growth_cons,
        "growth_base": v.growth_base,
        "band": v.band,
        "pe_cons": v.pe_cons,
        "pe_base": v.pe_base,
        "fair_cons": v.fair_cons,
        "fair_base": v.fair_base,
        "buy_price": v.buy_price,
        "sell_point": v.sell_point,
        "flags": list(v.flags or []),
        "currency": v.currency,
        "fx_rate": v.fx_rate,
        "params_version": v.params_version,
        "inputs_hash": v.inputs_hash,
        "reason": v.reason,
        "created_at": utc(v.created_at),
    }


def explain_rows(v: ValuationVersion, price: float | None) -> list[dict[str, str]]:
    """ "How is this worked out?": every step of the stored version with its own numbers."""
    try:
        result = store.recompute(v)
        inputs = val.ValuationInputs.from_json(v.inputs)
        rows = val.explain(inputs, result, store.version_params(v), price)
    except (TypeError, ValueError, KeyError):
        return []
    return [{"label": r.label, "formula": r.formula, "result": r.result} for r in rows]


def override_out(o: Override) -> dict[str, Any]:
    return {
        "id": o.id,
        "field": o.field,
        "value": o.value,
        "reason": o.reason,
        "source_url": o.source_url,
        "applies_until": o.applies_until,
        "created_by": o.created_by,
        "created_at": utc(o.created_at),
        "cleared_at": utc(o.cleared_at),
        "cleared_by": o.cleared_by,
    }


def thesis_out(t: Thesis | None, versions: int = 0) -> dict[str, Any] | None:
    if t is None:
        return None
    return {
        "id": t.id,
        "version_no": t.version_no,
        "versions": versions or t.version_no,
        "thesis": t.thesis,
        "fear_narrative": t.fear_narrative,
        "management_note": t.management_note,
        "created_by": t.created_by,
        "created_at": utc(t.created_at),
    }


def plan_out(plan: Plan, row: PositionPlan | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "size": plan.size,
        "first_entry": num(plan.first_entry, 6),
        "stop": num(shown(plan.stop)),
        "stop_exact": str(plan.stop),
        "tranche_levels": [num(shown(level)) for level in plan.levels],
        "tranche_levels_exact": [str(level) for level in plan.levels],
        "planned_position_eur": num(plan.planned_eur, 2),
        "tranche_eur": num(plan.tranche_eur, 2),
        "risk_budget_eur": num(plan.risk_budget_eur, 2),
        "worst_loss_eur": num(plan.worst_loss_eur, 2),
        "worst_loss_share": num(plan.worst_loss_share, 6),
        "capped_by": plan.capped_by,
    }
    if row is not None:
        out.update(
            version_no=row.version_no,
            trigger=row.trigger,
            source=row.source,
            created_at=utc(row.created_at),
        )
    return out


def flag_out(
    db: Session, f: Flag, companies: Mapping[int, Company] | None = None
) -> dict[str, Any]:
    company = (companies or {}).get(f.company_id) or db.get(Company, f.company_id)
    stories = [
        {
            "id": n.id,
            "title": n.title,
            "url": n.url,
            "published_at": utc(n.published_at),
            "seen_at": utc(e.seen_at),
            "dismissed": n.dismissed_at is not None,
        }
        for e, n in newsroom.evidence(db, f.id)
        if n is not None
    ]
    return {
        "id": f.id,
        "company": company_ref(company) if company is not None else None,
        "tag": f.tag,
        "severity": f.severity,
        "label": f.label,
        "source": f.source,
        "status": "open" if f.resolved_at is None else "resolved",
        "opened_at": utc(f.opened_at),
        "stories": stories,
        "story_count": len(stories),
        "resolved_at": utc(f.resolved_at),
        "resolved_by": f.resolved_by,
        "outcome": f.resolved_outcome,
        "note": f.resolved_note,
    }


def proposal_out(db: Session, p: Proposal) -> dict[str, Any]:
    company = db.get(Company, p.company_id)
    return {
        "id": p.id,
        "company": company_ref(company) if company is not None else None,
        "kind": p.kind,
        "status": newsroom.proposal_status(p),
        "flag_id": p.flag_id,
        "valuation_version_no": p.valuation_version_no,
        "current_value": p.current_value,
        "proposed_value": p.proposed_value,
        "basis": dict(p.basis or {}),
        "created_at": utc(p.created_at),
        "expires_at": utc(p.expires_at),
        "decided_at": utc(p.decided_at),
        "decided_by": p.decided_by,
        "decision": p.decided_decision,
        "decided_value": p.decided_value,
        "note": p.decided_note,
        "expired_at": utc(p.expired_at),
    }


def news_out(n: CompanyNews) -> dict[str, Any]:
    return {
        "id": n.id,
        "company_id": n.company_id,
        "origin": n.origin,
        "kind": n.kind,
        "relevance": n.relevance,
        "matched_by": list(n.matched_by or []),
        "title": n.title,
        "summary": n.summary,
        "url": n.url,
        "published_at": utc(n.published_at),
        "form": n.form or None,
        "accession": n.accession or None,
        "items": list(n.items or []),
        "tags": list(n.tags or []),
        "dismissed": n.dismissed_at is not None,
    }


def transaction_out(t: Transaction, company: Company | None = None) -> dict[str, Any]:
    return {
        "id": t.id,
        "kind": t.kind,
        "company": company_ref(company) if company is not None else None,
        "position_id": t.position_id,
        "trade_date": day(t.trade_date),
        "quantity": t.quantity,
        "price": t.price,
        "currency": t.currency,
        "fx": t.fx,
        "fees_eur": t.fees_eur,
        "amount_eur": t.amount_eur,
        "tranche_no": t.tranche_no,
        "reasoning": t.reasoning,
        "checklist": t.checklist,
        "rule_breaks": list(t.rule_breaks or []),
        "sale_reason": t.sale_reason,
        "lesson": t.lesson,
        "valuation_version_id": t.valuation_version_id,
        "thesis_version_id": t.thesis_version_id,
        "stage_at_trade": t.stage_at_trade or None,
        "risk_check": t.risk_check,
        "corrects_id": t.corrects_id,
        "created_by": t.created_by,
        "created_at": utc(t.created_at),
        "void": t.voided_at is not None,
        "voided_at": utc(t.voided_at),
        "voided_by": t.voided_by,
        "voided_reason": t.voided_reason,
    }


def position_out(db: Session, ctx: Context, position: Position) -> dict[str, Any]:
    state = book.position_state(db, position)
    rows = book.plan_rows(db, position.id)
    plan = book.as_plan(rows[-1]) if rows else None
    buys = [t for t in book.position_records(db, position) if t.kind in portfolio.BUYS]
    return {
        "id": position.id,
        "company_id": position.company_id,
        "status": "closed" if position.closed_at is not None else "open",
        "opened_at": day(position.opened_at),
        "closed_at": day(position.closed_at),
        "exit_reason": position.exit_reason,
        "lesson": position.lesson,
        "quantity": f"{state.quantity.normalize():f}",
        "cost_eur": num(state.cost_eur, 2),
        "realized_eur": num(state.realized_eur, 2),
        "result_pct": num(state.result_pct, 4),
        "dividends_eur": num(state.dividends_eur, 2),
        "plan": plan_out(plan, rows[-1]) if plan is not None else None,
        "plan_versions": [plan_out(book.as_plan(r), r) for r in rows],
        "fills": [
            {
                "tranche_no": t.tranche_no,
                "trade_date": day(t.trade_date),
                "price": t.price,
                "quantity": t.quantity,
                "risk_check": t.risk_check,
            }
            for t in buys
        ],
        "last_checklist": buys[-1].checklist if buys else None,
    }


def company_detail(db: Session, ctx: Context, company: Company) -> dict[str, Any]:
    snapshot = db.get(Snapshot, company.id)
    extras = (snapshot.extras or {}) if snapshot is not None else {}
    stage, signal = stage_out(snapshot)
    version = store.current_version(db, company.id)
    position = book.open_position(db, company.id)
    q = book.quote(db, company, ctx)
    plan = book.current_plan(db, position.id) if position is not None else None
    sell = snapshot.sell_point if snapshot is not None else None
    overrides = db.scalars(
        select(Override).where(Override.company_id == company.id).order_by(Override.id.desc())
    ).all()
    preview = None
    if position is None and q.price is not None:
        buy = planner.plan_buy(db, ctx, company, float(q.price))
        preview = buy_plan_out(buy)
    return {
        "company": {
            **company_ref(company),
            "cik": company.cik,
            "sic": company.sic,
            "country": company.country,
            "tracking": company.tracking,
            "in_universe": company.in_universe,
            "aliases": list(company.aliases or []),
            "negative_keywords": list(company.negative_keywords or []),
            "former_names": list(company.former_names or []),
        },
        "stage": stage,
        "signal": signal,
        "held": position is not None,
        "price": quote_out(q),
        "fx_per_eur": num(q.fx, 6),
        "levels": {
            "stop": num(shown(plan.stop)) if plan is not None else None,
            "buy_price": snapshot.buy_price if snapshot else None,
            "fair_cons": snapshot.fair_cons if snapshot else None,
            "fair_base": snapshot.fair_base if snapshot else None,
            "near_target": ctx.params.valuation.near_target * sell if sell else None,
            "sell_point": sell,
            "high_5y": snapshot.high_5y if snapshot else None,
            "sma200": snapshot.sma200 if snapshot else None,
        },
        "implied_growth": snapshot.implied_growth if snapshot else None,
        "implied_sentence": extras.get("implied_sentence") or None,
        "valuation": {
            "status": snapshot.valuation_status if snapshot else "not_scanned",
            "missing": list(extras.get("missing", [])),
            "newer_filing_not_valued": bool(extras.get("newer_filing_not_valued")),
            "results_out": extras.get("results_out"),
            "current": version_out(version) if version is not None else None,
            "explain": explain_rows(version, snapshot.price if snapshot else None)
            if version is not None
            else [],
            "versions": len(store.versions(db, company.id)),
        },
        "overrides": [override_out(o) for o in overrides if o.cleared_at is None],
        "screen": {
            "tier": snapshot.tier if snapshot else None,
            "rank": snapshot.rank if snapshot else None,
            "score": snapshot.score if snapshot else None,
            "criteria": list(snapshot.criteria or []) if snapshot else [],
            "the_fall": extras.get("old_price_text") or None,
            "drawdown": snapshot.drawdown if snapshot else None,
            "timing_flags": list(snapshot.flags or []) if snapshot else [],
            "badges": {
                "caution": planner.is_caution(snapshot),
                "net_cash": bool(extras.get("net_cash")),
            },
        },
        "financials": dict(snapshot.financials or {}) if snapshot else {},
        "thesis": thesis_out(book.current_thesis(db, company.id)),
        "flags": [flag_out(db, f) for f in newsroom.open_flags(db, company.id)],
        "proposals": [proposal_out(db, p) for p in newsroom.open_proposals(db, company.id)],
        "position": position_out(db, ctx, position) if position is not None else None,
        "plan_preview": preview,
    }


def lookup(db: Session, q: str, limit: int = 20) -> list[dict[str, Any]]:
    """Find a company in the registry by ticker or name."""
    needle = q.strip()
    if not needle:
        return []
    pattern = "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = db.scalars(
        select(Company)
        .where(
            or_(
                Company.symbol.ilike(pattern, escape="\\"), Company.name.ilike(pattern, escape="\\")
            )
        )
        .limit(200)
    ).all()
    exact = needle.upper()
    rows = sorted(rows, key=lambda c: (c.symbol != exact, not c.symbol.startswith(exact), c.symbol))
    return [
        {**company_ref(c), "tracking": c.tracking, "in_universe": c.in_universe}
        for c in rows[:limit]
    ]


def valuations(db: Session, company_id: int) -> list[dict[str, Any]]:
    return [version_out(v) for v in reversed(store.versions(db, company_id))]


def prices(db: Session, company: Company, span: str = "5y") -> dict[str, Any]:
    """The company chart: weekly closes of the last five years (as the last scan stored them),
    the prices the owner typed, the splits on record and every stage change."""
    snapshot = db.get(Snapshot, company.id)
    history = list(snapshot.price_history or []) if snapshot is not None else []
    if history:
        last = date.fromisoformat(history[-1][0])
        first = last - timedelta(days=RANGES.get(span, RANGES["5y"]))
        history = [row for row in history if date.fromisoformat(row[0]) >= first]
    typed = db.scalars(
        select(ManualPrice).where(ManualPrice.company_id == company.id).order_by(ManualPrice.id)
    ).all()
    splits = db.scalars(
        select(SplitEvent).where(SplitEvent.company_id == company.id).order_by(SplitEvent.ex_date)
    ).all()
    return {
        "currency": company.currency,
        "range": span if span in RANGES else "5y",
        "weekly": history,
        "typed": [
            {
                "id": m.id,
                "day": day(m.day),
                "price": m.price,
                "reason": m.reason,
                "entered_by": m.entered_by,
                "created_at": utc(m.created_at),
            }
            for m in typed
        ],
        "splits": [
            {
                "id": s.id,
                "ex_date": day(s.ex_date),
                "ratio": s.ratio,
                "source": s.source,
                "reason": s.reason,
            }
            for s in splits
        ],
        "stage_events": [stage_event_out(e) for e in stages.events(db, company.id, 200)],
    }


def stage_event_out(e: StageEvent) -> dict[str, Any]:
    return {
        "id": e.id,
        "from_stage": e.from_stage or None,
        "from_reason": e.from_reason or None,
        "to_stage": e.to_stage or None,
        "reason": e.reason or None,
        "cause": e.cause,
        "ref": e.ref,
        "price": e.price,
        "session": day(e.session),
        "offline": e.offline,
        "created_at": utc(e.created_at),
    }


def research_out(n: ResearchNote) -> dict[str, Any]:
    return {
        "id": n.id,
        "company_id": n.company_id,
        "status": n.status,
        "trigger": n.trigger,
        "requested_by": n.requested_by,
        "prompt_version": n.prompt_version,
        "model": n.model,
        "text": n.text,
        "label": "Written by an AI model from the filings and headlines. "
        "Reading material, not a signal.",
        "created_at": utc(n.created_at),
        "finished_at": utc(n.finished_at),
    }


def research_notes(db: Session, company_id: int) -> list[dict[str, Any]]:
    return [research_out(n) for n in research.notes(db, company_id)]


# ----------------------------------------------------------------------------- journal


def journal(
    db: Session,
    *,
    kind: str | None = None,
    company_id: int | None = None,
    first: date | None = None,
    last: date | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """Every record and note, newest first, void rows included (with their reason)."""
    kinds = JOURNAL_GROUPS.get(kind or "", (kind,) if kind else ())
    rows = book.transactions(
        db, company_id=company_id, kinds=[k for k in kinds if k], include_void=True
    )
    if kind == "lessons":
        rows = [t for t in book.transactions(db, company_id=company_id) if t.lesson]
    rows = [
        t
        for t in rows
        if (first is None or t.trade_date >= first) and (last is None or t.trade_date <= last)
    ]
    rows.sort(key=lambda t: (t.trade_date, t.id), reverse=True)
    companies = book.companies_by_id(db, {t.company_id for t in rows if t.company_id})
    page = rows[offset : offset + limit]
    return {
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "rows": [transaction_out(t, companies.get(t.company_id or 0)) for t in page],
    }


def closed_out(db: Session, position: Position, company: Company | None) -> dict[str, Any]:
    state = book.position_state(db, position)
    records = book.position_records(db, position)
    sale = next((t for t in reversed(records) if t.kind == "sell"), None)
    held_days = (position.closed_at - position.opened_at).days if position.closed_at else None
    return {
        "position_id": position.id,
        "company": company_ref(company) if company is not None else None,
        "opened_at": day(position.opened_at),
        "closed_at": day(position.closed_at),
        "days_held": held_days,
        "result_eur": num(state.realized_eur, 2),
        "result_pct": num(state.result_pct, 4),
        "dividends_eur": num(state.dividends_eur, 2),
        "exit_reason": (sale.sale_reason if sale is not None else None) or position.exit_reason,
        "lesson": (sale.lesson if sale is not None else None) or position.lesson,
        "rule_breaks": sorted({b for t in records for b in (t.rule_breaks or [])}),
    }


def _group(g: portfolio.Group) -> dict[str, Any]:
    return {
        "count": g.count,
        "winners": g.winners,
        "result_eur": num(g.result_eur, 2),
        "average_pct": num(g.average_pct, 4),
    }


def journal_stats(db: Session) -> dict[str, Any]:
    closed = book.closed_positions(db)
    companies = book.companies_by_id(db, {p.company_id for p in closed})
    rows = [closed_out(db, p, companies.get(p.company_id)) for p in closed]
    stats = portfolio.statistics(
        [
            portfolio.Closed(
                result_eur=Decimal(str(r["result_eur"] or 0)),
                result_pct=Decimal(str(r["result_pct"])) if r["result_pct"] is not None else None,
                days_held=r["days_held"] or 0,
                exit_reason=r["exit_reason"] or "other",
                rule_breaks=bool(r["rule_breaks"]),
            )
            for r in rows
        ]
    )
    return {
        "count": stats.count,
        "winners": stats.winners,
        "win_share": num(stats.win_share, 4),
        "average_gain_pct": num(stats.average_gain_pct, 4),
        "average_loss_pct": num(stats.average_loss_pct, 4),
        "average_days_held": num(stats.average_days_held, 1),
        "realized_eur": num(stats.realized_eur, 2),
        "by_exit_reason": {k: _group(g) for k, g in (stats.by_exit_reason or {}).items()},
        "full_checklist": _group(stats.full_checklist),
        "with_rule_breaks": _group(stats.with_rule_breaks),
        "note": stats.note or None,
        "closed": rows,
    }


# --------------------------------------------------------------------------- the rest


def buy_plan_out(buy: planner.BuyPlan) -> dict[str, Any]:
    plan, d = buy.plan, buy.decision
    words = "Within the plan" if d.allowed else f"Outside plan: {d.reason}"
    if not buy.has_budget:
        words = "Sleeve D has no budget"
    return {
        "company_id": buy.company.id,
        "has_budget": buy.has_budget,
        "tranche_no": buy.tranche_no,
        "size": plan.size,
        "planned_position_eur": num(plan.planned_eur, 2),
        "tranche_eur": num(plan.tranche_eur, 2),
        "quantity": None
        if buy.quantity is None
        else f"{buy.quantity.quantize(Decimal('0.0001')):f}",
        "stop": num(shown(plan.stop)),
        "tranche_levels": [num(shown(level)) for level in plan.levels],
        "worst_loss_eur": num(plan.worst_loss_eur, 2),
        "worst_loss_pct_capital": round(buy.worst_loss_pct_capital, 6),
        "decision": {"allowed": d.allowed, "rule": d.rule, "reason": d.reason, "words": words},
        "checklist": [dict(row) for row in buy.checklist],
    }


def alert_out(a: Alert) -> dict[str, Any]:
    return {
        "id": a.id,
        "kind": a.kind,
        "text": a.text,
        "priority": a.priority,
        "essential": a.essential,
        "company_id": a.company_id,
        "status": a.status,
        "attempts": a.attempts,
        "created_at": utc(a.created_at),
        "not_before": utc(a.not_before),
        "sent_at": utc(a.sent_at),
    }


def digest_out(db: Session, d: Digest | None) -> dict[str, Any] | None:
    if d is None:
        return None
    return {
        "iso_week": d.iso_week,
        "line": d.line,
        "created_at": utc(d.created_at),
        "body": {**dict(d.body), "scanner": follow.week_of_runs(db, d.created_at)},
    }


def settings_out(ctx: Context) -> dict[str, Any]:
    """The effective settings, read-only (they are environment variables). No key, no contact
    address and no command is given out: only whether each is set."""
    p, s, c = ctx.params, ctx.signals, ctx.settings
    provider, note = c.provider_in_use()
    return {
        "capital_eur": s.capital_eur,
        "d_pct": s.d_pct,
        "budget_eur": s.budget("D"),
        "risk_per_trade": s.risk_per_trade,
        "kill_drawdown": s.kill_for("D"),
        "plan": {
            "max_positions": p.plan.max_positions,
            "tranches": list(p.plan.tranches),
            "stop": p.plan.stop,
            "half_size": p.plan.half_size,
            "size_tolerance": p.plan.size_tolerance,
            "reentry_sessions": p.plan.reentry_sessions,
            "add_spacing": p.plan.add_spacing,
            "max_weight": p.plan.max_weight,
        },
        "valuation": {
            "margin_of_safety": p.valuation.mos,
            "margin_of_safety_caution": p.valuation.mos_caution,
            "required_return": p.valuation.required_return,
            "near_target": p.valuation.near_target,
            "tax_rate": p.valuation.tax_rate,
        },
        "universe": p.universe.mode,
        "max_tracked": p.news.max_tracked,
        "risk_discounts": dict(p.news.risk_discounts),
        "prices": {"provider": provider, "asked": c.eod_provider, "note": note},
        "alerts": {
            "tz": p.alerts.tz,
            "quiet_hours": "{:02d}:{:02d}-{:02d}:{:02d}".format(
                *p.alerts.quiet_start, *p.alerts.quiet_end
            ),
            "max_per_day": p.alerts.max_per_day,
            "module_max_per_day": s.max_alerts_day,
            "command_set": bool(s.alert_cmd),
        },
        "sec_contact_set": bool(s.sec_contact),
        "research": {
            "enabled": p.research.enabled,
            "per_day": p.research.per_day,
            "per_week": p.research.per_week,
        },
        "company_news": p.news.company_news or None,
        "budget_hint": c.budget_hint,
        "fx_source": "ECB euro foreign exchange reference rates",
    }
