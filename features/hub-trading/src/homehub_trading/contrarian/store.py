"""Every read and write of sleeve D's tables.

The audit tables (:data:`~.models.AUDIT_TABLES`) are insert-and-read: the guard installed here
raises :class:`AuditError` on any update other than a write-once stamp, and on any delete,
whether it comes from a changed object or from an ``UPDATE``/``DELETE`` statement.

Nothing here commits: the caller owns the transaction (one per company in a job, one for a
whole dry run that is rolled back at the end).
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Delete, Update, delete, event, func, inspect, select
from sqlalchemy.orm import ORMExecuteState, Session, defer, load_only

from homehub_trading.contrarian import valuation as val
from homehub_trading.contrarian.gauge import Reading
from homehub_trading.contrarian.models import (
    AUDIT_TABLES,
    Company,
    Cursor,
    Digest,
    GaugeMonth,
    ManualPrice,
    Override,
    Run,
    Snapshot,
    SplitEvent,
    Task,
    ValuationVersion,
    WebCache,
)
from homehub_trading.contrarian.params import ValuationParams
from homehub_trading.data.bars import Split
from homehub_trading.dbwrite import SessionCache
from homehub_trading.models import ERROR_MAX, utcnow

RUNS_KEPT = 400  # newest rows per job
TASK_ATTEMPTS = 5
TASK_RETRY = timedelta(minutes=30)
REFRESH = "refresh"
TIER_ORDER = ("gem", "near", "on_sale", "approaching")  # then the companies without a tier


class AuditError(Exception):
    """Something tried to change or delete a row of an append-only table."""


# ---------------------------------------------------------------------------- the guard


def _check_flush(session: Session, _context: object, _instances: object) -> None:
    for obj in session.deleted:
        if type(obj) in AUDIT_TABLES:
            raise AuditError(f"{type(obj).__tablename__} is append-only: no delete")
    for obj in session.dirty:
        allowed = AUDIT_TABLES.get(type(obj))
        if allowed is None or not session.is_modified(obj):
            continue
        for attr in inspect(obj).attrs:
            history = attr.history
            if not history.has_changes():
                continue
            was = history.deleted[0] if history.deleted else None
            if attr.key not in allowed or was is not None:
                raise AuditError(
                    f"{type(obj).__tablename__}.{attr.key} cannot change: the table is append-only"
                )


def _check_statement(state: ORMExecuteState) -> None:
    statement = state.statement
    if not isinstance(statement, Update | Delete):
        return
    tables = {model.__table__ for model in AUDIT_TABLES}
    if statement.table in tables:
        name = getattr(statement.table, "name", "the table")
        raise AuditError(f"{name} is append-only: insert and read only")


event.listen(Session, "before_flush", _check_flush)
event.listen(Session, "do_orm_execute", _check_statement)


# ---------------------------------------------------------------------------- companies


def find_company(
    db: Session, *, cik: int | None = None, symbol: str | None = None, exchange: str | None = None
) -> Company | None:
    """By CIK, else by ticker (and exchange when given; the lowest id when several match)."""
    if cik:
        found = db.scalar(select(Company).where(Company.cik == cik))
        if found is not None:
            return found
    if symbol:
        query = select(Company).where(Company.symbol == symbol.upper()).order_by(Company.id)
        if exchange:
            query = query.where(Company.exchange == exchange)
        return db.scalars(query).first()
    return None


def upsert_company(
    db: Session,
    *,
    symbol: str,
    exchange: str,
    cik: int | None = None,
    **fields: Any,
) -> Company:
    """Insert a company or update the one with this CIK (else this ticker and exchange).
    ``fields`` with the value ``None`` are left as they are."""
    company = find_company(db, cik=cik) if cik else None
    if company is None:
        company = find_company(db, symbol=symbol, exchange=exchange)
    values = {k: v for k, v in fields.items() if v is not None}
    if company is None:
        company = Company(cik=cik, symbol=symbol.upper(), exchange=exchange, **values)
        db.add(company)
        db.flush()
        return company
    changed = False
    for name, value in {"cik": cik, **values}.items():
        if value is not None and getattr(company, name) != value:
            setattr(company, name, value)
            changed = True
    if changed:
        company.updated_at = utcnow()
    return company


def scan_list(db: Session) -> list[Company]:
    """The companies a job walks: tracked ones first (owner, then system), then the universe."""
    order = {"owner": 0, "system": 1, "none": 2}
    rows = db.scalars(
        select(Company).where(Company.in_universe.is_(True) | (Company.tracking != "none"))
    ).all()
    return sorted(rows, key=lambda c: (order.get(c.tracking, 2), c.symbol, c.id))


# ---------------------------------------------------------------------------- valuations


def current_version(db: Session, company_id: int) -> ValuationVersion | None:
    return db.scalars(
        select(ValuationVersion)
        .where(ValuationVersion.company_id == company_id)
        .order_by(ValuationVersion.version_no.desc())
        .limit(1)
    ).first()


def versions(db: Session, company_id: int) -> list[ValuationVersion]:
    return list(
        db.scalars(
            select(ValuationVersion)
            .where(ValuationVersion.company_id == company_id)
            .order_by(ValuationVersion.version_no)
        )
    )


def version_valuation(version: ValuationVersion) -> val.Valuation:
    """The stored result as a :class:`~.valuation.Valuation`."""
    out = dict(version.outputs)
    out["missing"], out["flags"] = tuple(out.get("missing", ())), tuple(out.get("flags", ()))
    return val.Valuation(**out)


def version_params(version: ValuationVersion) -> ValuationParams:
    """The valuation settings a version was computed with."""
    values: dict[str, Any] = {}
    for name, value in dict(version.params).items():
        values[name] = tuple(value) if isinstance(value, list) else value
    return ValuationParams(**values)


def recompute(version: ValuationVersion) -> val.Valuation:
    """Work a stored version out again from its own inputs, settings and rate."""
    inputs = val.ValuationInputs.from_json(version.inputs)
    return val.value(inputs, version_params(version), version.fx_rate)


def record_valuation(
    db: Session,
    company: Company,
    inputs: val.ValuationInputs,
    result: val.Valuation,
    *,
    params: Mapping[str, Any],
    params_version: str,
    accession: str = "",
    filing_date: date | None = None,
    form: str = "",
    period_end: date | None = None,
    cause: str | None = None,
    source: str | None = None,
    actor: str = "system",
    now: datetime | None = None,
    keep_unvalued: bool = False,
) -> ValuationVersion | None:
    """Write a new valuation version when something changed; otherwise nothing.

    Nothing is written when the model has no value and no typed fair value (the version before
    stays current), when the inputs hash and the settings version equal the current version's,
    or when this view is older than the current version (a catch-up run over a past session
    must not bring back the numbers from before a filing that is already valued).

    ``cause``/``source`` name what the caller knows happened (a split, an override); without
    them the trigger follows :func:`~.valuation.trigger_for`. ``keep_unvalued``: the owner's own
    change is recorded even when it leaves the company without a value (he cleared the fair
    values he had typed).
    """
    if result.status == "not_valued" and not keep_unvalued:
        return None
    digest = inputs.hash()
    current = current_version(db, company.id)
    if (
        current is not None
        and current.inputs_hash == digest
        and current.params_version == params_version
    ):
        return None
    if (
        current is not None
        and current.filing_date is not None
        and (filing_date is None or filing_date < current.filing_date)
    ):
        return None
    previous = (
        None
        if current is None
        else {"params_version": current.params_version, "accession": current.accession}
    )
    trigger = val.trigger_for(previous, params_version, accession, cause)
    if source is None:
        source = {"initial": accession, "filing": accession, "params": params_version}.get(
            trigger, ""
        )
    version = ValuationVersion(
        company_id=company.id,
        version_no=(current.version_no + 1) if current else 1,
        trigger=trigger,
        source=source,
        actor=actor,
        accession=accession,
        filing_date=filing_date,
        inputs=inputs.to_json(),
        inputs_hash=digest,
        params=dict(params),
        params_version=params_version,
        status=result.status,
        eps_cons=result.eps_cons,
        eps_base=result.eps_base,
        growth_cons=result.growth_cons,
        growth_base=result.growth_base,
        band=list(inputs.band) if inputs.band else None,
        pe_cons=result.pe_cons,
        pe_base=result.pe_base,
        fair_cons=result.fair_cons,
        fair_base=result.fair_base,
        buy_price=result.buy_price,
        sell_point=result.sell_point,
        flags=list(result.flags),
        currency=company.currency,
        fx_rate=result.fx,
        outputs=result.to_json(),
        reason=val.reason_for(
            trigger,
            result,
            dict(current.outputs) if current else None,
            form=form,
            period_end=period_end,
            source=source,
        ),
        created_at=now or utcnow(),
    )
    db.add(version)
    db.flush()
    return version


# ---------------------------------------------------------------------------- overrides


def add_override(
    db: Session,
    company_id: int,
    field: str,
    value: Any,
    *,
    reason: str,
    created_by: str,
    source_url: str = "",
    applies_until: str = "cleared",
) -> Override:
    val.Override(field, value)  # validates the field name
    if applies_until not in ("cleared", "next_annual"):
        raise ValueError("applies_until must be cleared or next_annual")
    if not reason.strip():
        raise ValueError("an override needs a reason")
    row = Override(
        company_id=company_id,
        field=field,
        value=value,
        reason=reason.strip(),
        source_url=source_url,
        applies_until=applies_until,
        created_by=created_by,
    )
    db.add(row)
    db.flush()
    return row


def clear_override(db: Session, override_id: int, cleared_by: str) -> Override | None:
    row = db.get(Override, override_id)
    if row is None or row.cleared_at is not None:
        return row
    row.cleared_at, row.cleared_by = utcnow(), cleared_by
    db.flush()
    return row


def active_overrides(
    db: Session, company_id: int, newest_annual_filed: date | None = None
) -> list[val.Override]:
    """The overrides in force: not cleared and, for "until the next annual report", no annual
    report filed after they were made."""
    rows = db.scalars(
        select(Override)
        .where(Override.company_id == company_id, Override.cleared_at.is_(None))
        .order_by(Override.id)
    )
    return [
        val.Override(r.field, r.value, r.id)
        for r in rows
        if not (
            r.applies_until == "next_annual"
            and newest_annual_filed is not None
            and newest_annual_filed > r.created_at.date()
        )
    ]


# ----------------------------------------------------------------- typed prices, splits


def add_manual_price(
    db: Session,
    company_id: int,
    day: date,
    price: float,
    *,
    entered_by: str,
    currency: str = "USD",
    reason: str = "",
) -> ManualPrice:
    if not price > 0:
        raise ValueError("a price must be above zero")
    row = ManualPrice(
        company_id=company_id,
        day=day,
        price=float(price),
        currency=currency,
        reason=reason,
        entered_by=entered_by,
    )
    db.add(row)
    db.flush()
    return row


def manual_prices(db: Session, company_id: int | None = None) -> dict[int, dict[date, float]]:
    """company id -> day -> the newest typed price of that day."""
    query = select(ManualPrice).order_by(ManualPrice.id)
    if company_id is not None:
        query = query.where(ManualPrice.company_id == company_id)
    out: dict[int, dict[date, float]] = {}
    for row in db.scalars(query):
        out.setdefault(row.company_id, {})[row.day] = row.price
    return out


def add_split(
    db: Session, company_id: int, ex_date: date, ratio: float, *, source: str, reason: str = ""
) -> SplitEvent | None:
    """Record a split. ``None`` when that company already has one on that day."""
    Split("", ex_date, ratio)  # validates the ratio
    known = db.scalar(
        select(SplitEvent).where(SplitEvent.company_id == company_id, SplitEvent.ex_date == ex_date)
    )
    if known is not None:
        return None
    row = SplitEvent(
        company_id=company_id, ex_date=ex_date, ratio=float(ratio), source=source, reason=reason
    )
    db.add(row)
    db.flush()
    return row


def splits_for(db: Session, company: Company) -> list[Split]:
    rows = db.scalars(
        select(SplitEvent).where(SplitEvent.company_id == company.id).order_by(SplitEvent.ex_date)
    )
    return [Split(company.symbol, r.ex_date, r.ratio) for r in rows]


# ---------------------------------------------------------------------------- snapshots


def save_snapshot(db: Session, company_id: int, **fields: Any) -> Snapshot:
    """Insert or replace a company's snapshot. Fields not given keep their value."""
    row = db.get(Snapshot, company_id)
    if row is None:
        row = Snapshot(company_id=company_id, **fields)
        db.add(row)
    else:
        changed = False
        for name, value in fields.items():
            if getattr(row, name) != value:
                setattr(row, name, value)
                changed = True
        if changed:
            row.updated_at = utcnow()
    db.flush()
    return row


def snapshots(
    db: Session, tier: str | None = None, *, light: bool = False
) -> list[tuple[Company, Snapshot]]:
    """(company, snapshot) of every scanned company: tier by tier, best first inside each.

    ``light`` loads only what the scanner's list filters, sorts and counts on (the JSON of a
    whole universe is slow to decode); :func:`fill` loads the rest of the rows on a page."""
    query = (
        select(Company, Snapshot)
        .join(Snapshot, Snapshot.company_id == Company.id)
        .where(Company.in_universe.is_(True) | (Company.tracking != "none"))
    )
    if tier is not None:
        query = query.where(Snapshot.tier == tier)
    if light:
        query = query.options(
            load_only(Company.symbol, Company.name, Company.in_universe),
            load_only(
                Snapshot.as_of,
                Snapshot.price,
                Snapshot.criteria,
                Snapshot.tier,
                Snapshot.score,
                Snapshot.rank,
            ),
        )
    rows = [(c, s) for c, s in db.execute(query).all()]
    order = {tier: n for n, tier in enumerate(TIER_ORDER)}
    return sorted(
        rows,
        key=lambda r: (order.get(r[1].tier or "", len(order)), r[1].rank or 10**9, r[0].symbol),
    )


def fill(db: Session, rows: Sequence[tuple[Company, Snapshot]]) -> None:
    """Load the columns a list row shows into ``light`` rows, in one query."""
    if not rows:
        return
    db.execute(
        select(Company, Snapshot)
        .join(Snapshot, Snapshot.company_id == Company.id)
        .where(Company.id.in_([c.id for c, _ in rows]))
        .options(defer(Snapshot.financials), defer(Snapshot.price_history))
        .execution_options(populate_existing=True)
    ).all()


# ---------------------------------------------------------------------------- gauge


def save_gauge(db: Session, readings: Iterable[Reading]) -> int:
    """Upsert monthly readings; returns how many rows were added or changed."""
    known = {row.month: row for row in db.scalars(select(GaugeMonth))}
    changed = 0
    for r in readings:
        row = known.get(r.month)
        if row is None:
            db.add(GaugeMonth(month=r.month, value=r.value, source=r.source))
            changed += 1
        elif row.value != r.value or row.source != r.source:
            row.value, row.source, row.updated_at = r.value, r.source, utcnow()
            changed += 1
    db.flush()
    return changed


def gauge_readings(db: Session) -> list[Reading]:
    rows = db.scalars(select(GaugeMonth).order_by(GaugeMonth.month))
    return [Reading(r.month, r.value, r.source) for r in rows]


# ---------------------------------------------------------------------------- runs


def find_run(db: Session, job: str, key: str) -> Run | None:
    return db.scalar(select(Run).where(Run.job == job, Run.run_key == key))


def begin_run(
    db: Session,
    job: str,
    key: str,
    now: datetime,
    force: bool = False,
    stale_error: str = "the run did not finish (crash or kill)",
) -> Run | None:
    """Start (or restart) the run of ``key``. ``None`` when it already finished ``ok`` and
    ``force`` is off. Runs still marked ``running``, of any job, are closed as failed: the
    caller holds the job lock every contrarian job takes, so a crash or a kill left them."""
    for stale in db.scalars(select(Run).where(Run.status == "running")):
        stale.status, stale.finished_at = "failed", now
        stale.error = stale_error
    run = find_run(db, job, key)
    if run is not None and run.status == "ok" and not force:
        return None
    if run is None:
        run = Run(job=job, run_key=key)
        db.add(run)
    run.status, run.started_at, run.finished_at, run.error, run.counts = (
        "running",
        now,
        None,
        None,
        {},
    )
    db.flush()
    return run


def finish_run(
    db: Session,
    run: Run,
    status: str,
    now: datetime,
    counts: Mapping[str, Any] | None = None,
    error: str | None = None,
) -> None:
    run.status, run.finished_at = status, now
    run.counts = dict(counts or {})
    run.error = error[:ERROR_MAX] if error else None
    db.flush()
    old = db.scalars(
        select(Run.id).where(Run.job == run.job).order_by(Run.id.desc()).offset(RUNS_KEPT)
    ).all()
    if old:
        db.execute(delete(Run).where(Run.id.in_(old)))


def done_keys(db: Session, job: str) -> set[str]:
    return set(db.scalars(select(Run.run_key).where(Run.job == job, Run.status == "ok")))


def last_runs(db: Session) -> dict[str, Run]:
    """The newest run of each job."""
    out: dict[str, Run] = {}
    for run in db.scalars(select(Run).order_by(Run.started_at, Run.id)):
        out[run.job] = run
    return out


def requests_on(db: Session, day: date) -> dict[str, int]:
    """Requests per host made by the runs that started on ``day`` (UTC)."""
    start = datetime(day.year, day.month, day.day)
    used: dict[str, int] = {}
    for run in db.scalars(
        select(Run).where(Run.started_at >= start, Run.started_at < start + timedelta(days=1))
    ):
        for host, n in (run.counts or {}).get("requests", {}).items():
            used[host] = used.get(host, 0) + int(n)
    return used


# ---------------------------------------------------------------------------- tasks


def enqueue(db: Session, company_id: int, kind: str = REFRESH) -> bool:
    """Queue a refresh for a company. ``False`` when one is already waiting."""
    key = f"{kind}:{company_id}"
    task = db.scalar(select(Task).where(Task.dedupe_key == key))
    if task is None:
        db.add(Task(kind=kind, company_id=company_id, dedupe_key=key))
        db.flush()
        return True
    if task.state == "queued":
        return False
    task.state, task.attempts, task.run_after, task.error = "queued", 0, None, None
    task.updated_at = utcnow()
    return True


def due_tasks(
    db: Session, now: datetime, kind: str = REFRESH, limit: int | None = None
) -> list[Task]:
    query = (
        select(Task)
        .where(Task.kind == kind, Task.state == "queued")
        .where(Task.run_after.is_(None) | (Task.run_after <= now))
        .order_by(Task.id)
    )
    return list(db.scalars(query.limit(limit) if limit else query))


def queue_length(db: Session, kind: str = REFRESH) -> int:
    count = db.scalar(
        select(func.count()).select_from(Task).where(Task.kind == kind, Task.state == "queued")
    )
    return int(count or 0)


def task_done(task: Task, now: datetime) -> None:
    task.state, task.error, task.updated_at = "done", None, now


def task_failed(task: Task, error: str, now: datetime) -> None:
    """Count the attempt; after five the task is failed, before that it waits and retries."""
    task.attempts += 1
    task.error, task.updated_at = error[:ERROR_MAX], now
    if task.attempts >= TASK_ATTEMPTS:
        task.state = "failed"
    else:
        task.run_after = now + TASK_RETRY


# ---------------------------------------------------------------------------- cursors


def get_cursor(db: Session, name: str) -> str:
    row = db.get(Cursor, name)
    return row.value if row else ""


def set_cursor(db: Session, name: str, value: str) -> None:
    row = db.get(Cursor, name)
    if row is None:
        db.add(Cursor(name=name, value=value))
    elif row.value != value:
        row.value, row.updated_at = value, utcnow()
    db.flush()


def table_counts(db: Session, models: Sequence[type[Any]]) -> dict[str, int]:
    return {
        m.__tablename__: int(db.scalar(select(func.count()).select_from(m)) or 0) for m in models
    }


# ---------------------------------------------------------------------------- digests


def save_digest(
    db: Session, iso_week: str, body: Mapping[str, Any], line: str, now: datetime
) -> Digest:
    """Insert or replace the digest of one ISO week."""
    row = db.scalar(select(Digest).where(Digest.iso_week == iso_week))
    if row is None:
        row = Digest(iso_week=iso_week, body=dict(body), line=line, created_at=now)
        db.add(row)
    elif row.body != dict(body) or row.line != line:
        row.body, row.line = dict(body), line
    db.flush()
    return row


def latest_digest(db: Session, before: str | None = None) -> Digest | None:
    """The newest digest (before the ISO week ``before`` when given)."""
    query = select(Digest).order_by(Digest.iso_week.desc()).limit(1)
    if before is not None:
        query = query.where(Digest.iso_week < before)
    return db.scalars(query).first()


# ----------------------------------------------------------------------- the web cache


class WebCacheStore(SessionCache):
    """Validators (ETag, Last-Modified) and robots.txt bodies in sleeve D's own table, written
    when the caller's transaction commits (:class:`~homehub_trading.dbwrite.SessionCache`):
    when storing the stories of a fetch fails, its new ETag is rolled back with them and the
    next run reads the document again, and a request never runs inside a write transaction
    the cache opened. Apart from the spider's cache, so neither hides a "not modified" answer
    from the other."""

    def __init__(self, db: Session) -> None:
        super().__init__(db, WebCache)
