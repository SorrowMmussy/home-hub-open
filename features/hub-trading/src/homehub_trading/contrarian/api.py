"""Sleeve D's REST API, mounted at ``/api/trading/contrarian``. Every route needs
the core login.

It reads and writes the Hub database only: no data dir, no network, no model. A write runs in
one transaction with everything that follows from it (the version, the stage change, the
alert). There is no route that places an order and none that sets a stage: stages follow from
prices, levels and records.

Errors are FastAPI's ``{"detail": ...}``: 404 for an unknown id, 422 for a body that cannot be
recorded, 409 when the request is against the state of things (a stale ``version_no``, a full
watchlist, a record corrected already), 503 while the migration is not applied.
"""

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from homehub.core.deps import CurrentUser, DbSession, current_user
from sqlalchemy import select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from homehub_trading.contrarian import (
    actions,
    book,
    newsroom,
    outbox,
    planner,
    research,
    store,
    views,
)
from homehub_trading.contrarian.actions import Conflict, Entry, Invalid
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.jobs import scanner_status
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    CompanyNews,
    Flag,
    Override,
    Proposal,
    Transaction,
)
from homehub_trading.contrarian.prices import canon_symbol
from homehub_trading.contrarian.schemas import (
    CapeIn,
    CompanyPatch,
    CorrectIn,
    DecideIn,
    NoteIn,
    OverrideIn,
    PlanIn,
    PriceIn,
    ResolveIn,
    SplitIn,
    ThesisIn,
    TrackIn,
    TransactionIn,
)
from homehub_trading.models import utcnow
from homehub_trading.settings import ContrarianSettings, SignalsSettings

MISSING = "the trading tables are missing: run `python -m homehub_trading migrate`"
WORD_MAX = 80
Json = dict[str, Any]


def context(request: Request) -> Context:
    """The settings in force and the time. ``app.state.contrarian_settings`` (a pair of
    signal and contrarian settings) and ``app.state.contrarian_now`` replace the environment
    and the clock in tests."""
    state = request.app.state
    pair = getattr(state, "contrarian_settings", None)
    if pair is None:
        try:
            pair = (SignalsSettings.from_env(), ContrarianSettings.from_env())
        except ValueError as e:  # a bad HUB_TRADING_* value: say which, do not guess
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"bad setting: {e}") from None
        state.contrarian_settings = pair
    clock: Callable[[], datetime] = getattr(state, "contrarian_now", utcnow)
    return Context(pair[0], pair[1], clock())


def ready(request: Request, db: DbSession) -> None:
    """503 with the commands' own words while sleeve D's tables are not there."""
    if getattr(request.app.state, "contrarian_ready", False):
        return
    try:
        db.execute(select(Alert.id).limit(1))
    except (OperationalError, ProgrammingError):
        db.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, MISSING) from None
    request.app.state.contrarian_ready = True


router = APIRouter(
    prefix="/api/trading/contrarian",
    tags=["trading-contrarian"],
    dependencies=[Depends(current_user), Depends(ready)],
)
Ctx = Annotated[Context, Depends(context)]


def do[T](db: Session, action: Callable[[], T]) -> T:
    """Run a write: commit it whole, or roll it back and answer 422 (it cannot be recorded as
    it is) or 409 (it is against the state of things)."""
    try:
        result = action()
    except Invalid as e:
        db.rollback()
        detail = [{"loc": ["body", e.field], "msg": str(e), "type": "value_error"}]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail) from None
    except Conflict as e:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    db.commit()
    return result


def get_or_404[M](db: Session, model: type[M], row_id: int, what: str) -> M:
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No such {what}.")
    return row


def company_or_404(db: Session, company_id: int) -> Company:
    return get_or_404(db, Company, company_id, "company")


def stale_version(db: Session, company_id: int, shown: int | None) -> None:
    """409 when the write carries a valuation version that is no longer the current one."""
    if shown is None:
        return
    current = store.current_version(db, company_id)
    now_at = current.version_no if current is not None else 0
    if shown != now_at:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"The valuation changed meanwhile (it is at version {now_at}): look at it again.",
        )


def words(values: list[str]) -> list[str]:
    """Aliases and negative keywords as the owner typed them: trimmed, no doubles."""
    out: list[str] = []
    for value in values:
        text = " ".join(value.split())[:WORD_MAX]
        if text and text.lower() not in {w.lower() for w in out}:
            out.append(text)
    return out


def texts(alerts: Any) -> list[str]:
    return [a.text for a in alerts if a is not None]


# ------------------------------------------------------------------------------ lists


@router.get("/summary")
def get_summary(db: DbSession, ctx: Ctx) -> Json:
    """Sleeve totals, counts for the tabs, what needs the owner, the gauge, the scanner."""
    return views.summary(db, ctx, scanner_status(db, ctx.settings, ctx.signals, ctx.now))


@router.get("/holdings")
def get_holdings(db: DbSession, ctx: Ctx) -> Json:
    return views.holdings(db, ctx)


@router.get("/candidates")
def get_candidates(
    db: DbSession,
    ctx: Ctx,
    tier: Literal["gem", "near", "on_sale"] | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Json:
    return views.candidates(db, ctx, tier=tier, q=q, limit=limit, offset=offset)


@router.get("/watchlist")
def get_watchlist(db: DbSession, ctx: Ctx) -> Json:
    return views.watchlist(db, ctx)


@router.get("/lookup")
def get_lookup(db: DbSession, q: Annotated[str, Query(min_length=1, max_length=100)]) -> Json:
    return {"rows": views.lookup(db, q)}


# ---------------------------------------------------------------------------- companies


@router.post("/companies", status_code=status.HTTP_201_CREATED)
def track_company(body: TrackIn, db: DbSession, ctx: Ctx) -> Json:
    """Watch a company from the registry (by ``symbol`` or ``cik``), or add one the SEC's list
    does not know (with ``exchange``) and watch it."""
    if body.cik is None and not body.symbol:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give a symbol or a CIK.")
    symbol = canon_symbol(body.symbol) if body.symbol else None
    company = store.find_company(db, cik=body.cik, symbol=symbol, exchange=body.exchange)
    if company is None and symbol and body.exchange:
        company = do(
            db,
            lambda: actions.add_company(
                db,
                symbol=symbol,
                exchange=body.exchange or "",
                name=body.name or "",
                currency=body.currency or "USD",
            ),
        )
    if company is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No such company in the registry. To add one by hand give its ticker, exchange, "
            "name and currency.",
        )
    found = company
    do(db, lambda: actions.watch(db, ctx, found))
    return views.company_detail(db, ctx, found)


@router.get("/companies/{company_id}")
def get_company(company_id: int, db: DbSession, ctx: Ctx) -> Json:
    company = company_or_404(db, company_id)
    if company.opened_at is None:  # the weekly research pick skips what the owner has opened
        company.opened_at = ctx.now
        db.commit()
    return views.company_detail(db, ctx, company)


@router.patch("/companies/{company_id}")
def patch_company(company_id: int, body: CompanyPatch, db: DbSession, ctx: Ctx) -> Json:
    """Watch or unwatch; the names (aliases) and negative keywords the news matcher uses."""
    company = company_or_404(db, company_id)

    def change() -> None:
        if body.aliases is not None:
            company.aliases = words(body.aliases)
        if body.negative_keywords is not None:
            company.negative_keywords = words(body.negative_keywords)
        if body.watch is True:
            actions.watch(db, ctx, company)
        elif body.watch is False:
            actions.unwatch(db, ctx, company)
        company.updated_at = ctx.now

    do(db, change)
    return views.company_detail(db, ctx, company)


@router.get("/companies/{company_id}/valuations")
def get_valuations(company_id: int, db: DbSession) -> Json:
    company_or_404(db, company_id)
    return {"rows": views.valuations(db, company_id)}


@router.get("/companies/{company_id}/prices")
def get_prices(
    company_id: int,
    db: DbSession,
    range_: Annotated[Literal["1y", "3y", "5y"], Query(alias="range")] = "5y",
) -> Json:
    return views.prices(db, company_or_404(db, company_id), range_)


@router.get("/companies/{company_id}/news")
def get_company_news(
    company_id: int,
    db: DbSession,
    kind: Literal["about", "mention", "filing"] | None = None,
    tag: Annotated[str | None, Query(max_length=20, pattern=r"^[a-z_]+$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Json:
    company_or_404(db, company_id)
    rows = newsroom.company_news(db, company_id, kind=kind, tag=tag, limit=limit)
    return {"rows": [views.news_out(n) for n in rows]}


@router.get("/companies/{company_id}/journal")
def get_company_journal(company_id: int, db: DbSession, ctx: Ctx) -> Json:
    """This company's records and notes, its positions and its theses."""
    company_or_404(db, company_id)
    held = book.positions(db, open_only=False, company_id=company_id)
    return {
        **views.journal(db, company_id=company_id),
        "positions": [views.position_out(db, ctx, p) for p in held],
        "theses": [views.thesis_out(t) for t in reversed(book.theses(db, company_id))],
    }


@router.get("/companies/{company_id}/research")
def get_company_research(company_id: int, db: DbSession, ctx: Ctx) -> Json:
    company_or_404(db, company_id)
    return {"enabled": ctx.params.research.enabled, "rows": views.research_notes(db, company_id)}


@router.put("/companies/{company_id}/thesis")
def put_thesis(company_id: int, body: ThesisIn, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    """A new version of the thesis (409 when ``version_no`` is not the current one)."""
    company = company_or_404(db, company_id)
    row = do(
        db,
        lambda: actions.set_thesis(
            db,
            ctx,
            company,
            thesis=body.thesis,
            fear_narrative=body.fear_narrative,
            management_note=body.management_note,
            by=user.username,
            version_no=body.version_no,
        ),
    )
    return views.thesis_out(row) or {}


@router.post("/companies/{company_id}/overrides", status_code=status.HTTP_201_CREATED)
def add_override(
    company_id: int, body: OverrideIn, db: DbSession, ctx: Ctx, user: CurrentUser
) -> Json:
    """Change one input. Writes a valuation version."""
    company = company_or_404(db, company_id)
    stale_version(db, company_id, body.version_no)
    row, done = do(
        db,
        lambda: actions.add_override(
            db,
            ctx,
            company,
            field=body.field,
            value=body.value,
            reason=body.reason,
            by=user.username,
            source_url=body.source_url,
            applies_until=body.applies_until,
        ),
    )
    return {
        "override": views.override_out(row),
        "version": views.version_out(done.version) if done.version is not None else None,
        "alerts": texts(done.alerts),
    }


@router.delete("/companies/{company_id}/overrides/{override_id}")
def clear_override(
    company_id: int,
    override_id: int,
    db: DbSession,
    ctx: Ctx,
    user: CurrentUser,
    version_no: Annotated[int | None, Query(ge=0)] = None,
) -> Json:
    """Clear an input: the row stays, stamped. Writes a valuation version."""
    company = company_or_404(db, company_id)
    row = get_or_404(db, Override, override_id, "input")
    if row.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such input.")
    stale_version(db, company_id, version_no)
    done = do(db, lambda: actions.clear_override(db, ctx, company, row, by=user.username))
    return {
        "override": views.override_out(row),
        "version": views.version_out(done.version) if done.version is not None else None,
        "alerts": texts(done.alerts),
    }


@router.put("/companies/{company_id}/price")
def put_price(company_id: int, body: PriceIn, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    """A typed-in price. The stage rules run at once: a price at or under the stop raises the
    stop signal (and writes its alert) in this request."""
    company = company_or_404(db, company_id)
    done = do(
        db,
        lambda: actions.type_price(
            db, ctx, company, day=body.day, price=body.price, reason=body.reason, by=user.username
        ),
    )
    return {
        "price": {"id": done.row.id, "day": views.day(done.row.day), "price": done.row.price},
        "stage": done.stage or None,
        "signal": done.signal or None,
        "stage_events": [views.stage_event_out(e) for e in done.events],
        "alerts": texts(done.alerts),
    }


@router.post("/companies/{company_id}/splits", status_code=status.HTTP_201_CREATED)
def add_split(company_id: int, body: SplitIn, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    """Record a split: a valuation version and a plan version with trigger ``split``."""
    company = company_or_404(db, company_id)
    done = do(
        db,
        lambda: actions.record_split(
            db,
            ctx,
            company,
            ex_date=body.ex_date,
            ratio=body.ratio,
            reason=body.reason,
            by=user.username,
        ),
    )
    return {
        "split": {
            "id": done.split.id,
            "ex_date": views.day(done.split.ex_date),
            "ratio": done.split.ratio,
            "source": done.split.source,
        },
        "version": views.version_out(done.version) if done.version is not None else None,
        "plan": views.plan_out(book.as_plan(done.plan), done.plan)
        if done.plan is not None
        else None,
        "stage_events": [views.stage_event_out(e) for e in done.events],
    }


@router.post("/company-news/{news_id}/dismiss")
def dismiss_news(news_id: int, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    """ "Not about this company": the link never counts again."""
    news = get_or_404(db, CompanyNews, news_id, "story")
    closed = do(db, lambda: newsroom.dismiss(db, news, user.username, ctx.now))
    return {"news": views.news_out(news), "closed_checks": [f.id for f in closed]}


# ----------------------------------------------------------------- checks and proposals


@router.get("/flags")
def get_flags(
    db: DbSession,
    status_: Annotated[Literal["open", "resolved"] | None, Query(alias="status")] = None,
) -> Json:
    return {"rows": [views.flag_out(db, f) for f in newsroom.flags(db, status_)]}


@router.post("/flags/{flag_id}/resolve")
def resolve_flag(flag_id: int, body: ResolveIn, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    """Answer a thesis check: intact, changed or broken (broken raises a sell signal)."""
    flag = get_or_404(db, Flag, flag_id, "thesis check")
    done = do(
        db,
        lambda: actions.resolve_flag(
            db, ctx, flag, outcome=body.outcome, note=body.note, by=user.username
        ),
    )
    return {
        "flag": views.flag_out(db, done.flag),
        "proposal": views.proposal_out(db, done.proposal) if done.proposal is not None else None,
        "stage_events": [views.stage_event_out(e) for e in done.events],
        "alerts": texts(done.alerts),
    }


@router.get("/proposals")
def get_proposals(
    db: DbSession,
    status_: Annotated[
        Literal["open", "accepted", "rejected", "expired"] | None, Query(alias="status")
    ] = None,
) -> Json:
    return {"rows": [views.proposal_out(db, p) for p in newsroom.proposals(db, status_)]}


@router.post("/proposals/{proposal_id}/accept")
def accept_proposal(
    proposal_id: int, body: DecideIn, db: DbSession, ctx: Ctx, user: CurrentUser
) -> Json:
    """Accept a proposal: returns the new valuation version."""
    proposal = get_or_404(db, Proposal, proposal_id, "proposal")
    done = do(
        db,
        lambda: actions.accept_proposal(
            db,
            ctx,
            proposal,
            by=user.username,
            value=body.value,
            note=body.note,
            version_no=body.version_no,
        ),
    )
    return {
        "proposal": views.proposal_out(db, proposal),
        "version": views.version_out(done.version) if done.version is not None else None,
        "alerts": texts(done.alerts),
    }


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(
    proposal_id: int, body: DecideIn, db: DbSession, ctx: Ctx, user: CurrentUser
) -> Json:
    proposal = get_or_404(db, Proposal, proposal_id, "proposal")
    do(
        db,
        lambda: actions.reject_proposal(
            db, ctx, proposal, by=user.username, note=body.note, version_no=body.version_no
        ),
    )
    return {"proposal": views.proposal_out(db, proposal), "version": None}


# ----------------------------------------------------------------------------- records


@router.post("/plan")
def plan(body: PlanIn, db: DbSession, ctx: Ctx) -> Json:
    """The buy planner: sizes, stop, risk decision, checklist evidence. Writes nothing."""
    company = company_or_404(db, body.company_id)
    try:
        return views.buy_plan_out(planner.plan_buy(db, ctx, company, body.price, body.size))
    finally:
        db.rollback()


def _entry(body: TransactionIn) -> Entry:
    return Entry(
        kind=body.kind,
        trade_date=body.trade_date,
        company_id=body.company_id,
        quantity=body.quantity,
        price=body.price,
        fx=body.fx,
        fees_eur=body.fees_eur,
        amount_eur=body.amount_eur,
        reasoning=body.reasoning,
        checklist=[a.model_dump() for a in body.checklist] if body.checklist else None,
        sale_reason=body.sale_reason,
        lesson=body.lesson,
        size=body.size,
        thesis=body.thesis.model_dump() if body.thesis is not None else None,
    )


def _recorded(db: Session, ctx: Context, done: actions.Recorded) -> Json:
    t = done.transaction
    return {
        "record": views.transaction_out(t, book.company_of(db, t.company_id)),
        "position": views.position_out(db, ctx, done.position) if done.position else None,
        "risk_check": done.risk_check,
        "closed": done.closed,
        "stage_events": [views.stage_event_out(e) for e in done.events],
        "alerts": texts(done.alerts),
    }


@router.post("/transactions", status_code=status.HTTP_201_CREATED)
def record_transaction(body: TransactionIn, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    """Record a trade, a cash row or a dividend. A buy is never refused for breaking a rule:
    the risk layer's verdict comes back as ``risk_check`` and is stored on the record."""
    done = do(db, lambda: actions.record(db, ctx, _entry(body), user.username))
    return _recorded(db, ctx, done)


@router.post("/transactions/{transaction_id}/correct", status_code=status.HTTP_201_CREATED)
def correct_transaction(
    transaction_id: int, body: CorrectIn, db: DbSession, ctx: Ctx, user: CurrentUser
) -> Json:
    """Void a record (it stays, with the reason) and write the right one in its place."""
    old = get_or_404(db, Transaction, transaction_id, "record")
    if old.kind == "note":
        if not (body.text or "").strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A note needs some text.")
        entry = Entry("note", old.trade_date, old.company_id, reasoning=body.text or "")
    elif body.record is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Send the corrected record.")
    else:
        entry = _entry(body.record)
    done = do(
        db, lambda: actions.correct(db, ctx, old, entry, reason=body.reason, by=user.username)
    )
    return {**_recorded(db, ctx, done), "voided": views.transaction_out(old)}


@router.post("/notes", status_code=status.HTTP_201_CREATED)
def add_note(body: NoteIn, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    if body.company_id is not None:
        company_or_404(db, body.company_id)
    row = do(
        db,
        lambda: actions.add_note(
            db, ctx, text=body.text, by=user.username, company_id=body.company_id, day=body.day
        ),
    )
    return {"record": views.transaction_out(row, book.company_of(db, row.company_id))}


@router.get("/journal")
def get_journal(
    db: DbSession,
    kind: Annotated[str | None, Query(max_length=20, pattern=r"^[a-z_]+$")] = None,
    company: Annotated[int | None, Query(ge=1)] = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Json:
    """The log, newest first. ``kind``: a record kind, or buys, sales, cash, notes, lessons."""
    return views.journal(
        db, kind=kind, company_id=company, first=from_, last=to, limit=limit, offset=offset
    )


@router.get("/journal/stats")
def get_journal_stats(db: DbSession) -> Json:
    return views.journal_stats(db)


# --------------------------------------------------------------------- scanner and market


@router.get("/alerts")
def get_alerts(db: DbSession, limit: Annotated[int, Query(ge=1, le=200)] = 20) -> Json:
    return {"rows": [views.alert_out(a) for a in outbox.history(db, limit)]}


@router.get("/health")
def get_health(db: DbSession, ctx: Ctx) -> Json:
    """The scanner's state: the same structure as ``contrarian status --json``."""
    return scanner_status(db, ctx.settings, ctx.signals, ctx.now)


@router.get("/digest/latest")
def get_digest(db: DbSession) -> Json:
    return {"digest": views.digest_out(db, store.latest_digest(db))}


@router.get("/market")
def get_market(db: DbSession, ctx: Ctx) -> Json:
    return {"gauge": views.gauge_out(db, ctx.today)}


@router.put("/market/cape")
def put_cape(body: CapeIn, db: DbSession, ctx: Ctx) -> Json:
    """Type the Shiller P/E (the fallback when its file cannot be fetched)."""
    do(db, lambda: actions.type_gauge(db, ctx, body.value))
    return {"gauge": views.gauge_out(db, ctx.today)}


@router.get("/settings")
def get_settings(ctx: Ctx) -> Json:
    """The effective settings, read-only (they are environment variables)."""
    return views.settings_out(ctx)


@router.post("/research/{company_id}", status_code=status.HTTP_201_CREATED)
def request_research(company_id: int, db: DbSession, ctx: Ctx, user: CurrentUser) -> Json:
    """Queue a research note (when the step is on). The note is written outside the module."""
    company = company_or_404(db, company_id)
    try:
        note = research.request(db, ctx, company, "owner", user.username)
    except research.Off as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    db.commit()
    return {
        "queued": note is not None,
        "note": views.research_out(note) if note is not None else None,
        "rows": views.research_notes(db, company_id),
    }
