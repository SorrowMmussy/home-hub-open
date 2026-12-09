"""Scenes for the sleeve D book tests: a company with a valuation and a snapshot, the clock and
the settings, and the owner's records. Everything is on the Hub test database alone (no jobs,
no data dir, no network), the way the web process sees it.

The default scene is Northwind Tools, the worked example (made up): conservative
value 37.95, base value and sell point 73.27, buy price 32.26, at a price of 30.10. The
scene's capital is 20,000 with 13 % of it for sleeve D and 0.5 % risk per trade (test numbers,
not the defaults): budget 2,600, risk per trade 100, planned position 294.91 in three tranches
of 98.30. Trades are typed at a rate of 1.0, so EUR = USD and the
arithmetic of a test can be read off its numbers.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import actions, book, store
from homehub_trading.contrarian.actions import Entry, Recorded
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    Snapshot,
    StageEvent,
    ValuationVersion,
)
from homehub_trading.contrarian.params import ContrarianParams, params_version, versioned
from homehub_trading.contrarian.valuation import ValuationInputs, value
from homehub_trading.data.calendar import trading_days
from homehub_trading.models import Base
from homehub_trading.settings import ContrarianSettings, SignalsSettings
from tests.test_contrarian_valuation import NORTHWIND

D = date.fromisoformat
NOW = datetime(2026, 11, 23, 12, 0)  # a Monday, noon UTC: Friday the 20th is the last close
TODAY = NOW.date()
FRIDAY = D("2026-11-20")
FIRST_BUY = D("2026-11-02")  # 15 sessions before NOW: the spacing of tranche 2 has passed
USER = "1"
PRICE = 30.10
TRANCHE = "3.26"  # shares: 98.13 at 30.10, just inside the planned 98.30
THESIS = {"thesis": "Tools are needed in every cycle; the fear is one bad quarter."}
WHY = "Crashed quality, the fear is overblown"
QUALITY = ("C1", "C2", "C3", "C4", "C5", "C8", "C10", "C11", "C12")


def sessions(start: date, n: int) -> date:
    """The trading day ``n`` sessions after ``start`` (itself a trading day)."""
    return trading_days(start, start + timedelta(days=2 * n + 10))[n]


def at(day: date, hour: int = 12, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute))


def ctx(
    tmp_path: Path,
    now: datetime = NOW,
    *,
    d_pct: float = 0.13,
    env: Mapping[str, str] | None = None,
    **signals: Any,
) -> Context:
    """Settings and the clock. ``env``: sleeve D's own settings as environment variables
    (``HUB_TRADING_TZ``, ``HUB_TRADING_D_MAX_TRACKED``, ...); ``signals``: the module's."""
    money = {"capital_eur": 20_000.0, "risk_per_trade": 0.005, **signals}
    return Context(
        SignalsSettings(data_dir=tmp_path, d_pct=d_pct, **money),
        ContrarianSettings.from_env(dict(env or {})),
        now,
    )


def later(c: Context, *, days: int = 0, hours: int = 0, to: datetime | None = None) -> Context:
    """The same settings at a later time."""
    return replace(c, now=to or c.now + timedelta(days=days, hours=hours))


def criteria(*failing: str, ids: Sequence[str] = QUALITY) -> list[dict[str, Any]]:
    """The screen's rows as a scan stores them: every hard check passes but ``failing``."""
    return [
        {
            "id": cid,
            "name": cid,
            "value": 1.0,
            "threshold": 0.0,
            "mode": "hard",
            "passed": cid not in failing,
            "note": "",
        }
        for cid in ids
    ]


@dataclass(frozen=True)
class Scene:
    company: Company
    version: ValuationVersion | None
    snapshot: Snapshot


def valued(
    db: Session,
    company: Company,
    inputs: ValuationInputs = NORTHWIND,
    *,
    accession: str = "0000004242-26-000001",
    filed: str = "2026-02-20",
    params: ContrarianParams | None = None,
) -> ValuationVersion | None:
    """A valuation version as the scan writes it after a 10-K."""
    p = params or ContrarianParams()
    return store.record_valuation(
        db,
        company,
        inputs,
        value(inputs, p.valuation),
        params=versioned(p)["valuation"],
        params_version=params_version(p),
        accession=accession,
        filing_date=D(filed),
        form="10-K",
        period_end=D("2025-12-31"),
        now=NOW,
    )


def scene(
    db: Session,
    symbol: str = "NWTL",
    *,
    cik: int | None = 4242,
    name: str = "Northwind Tools, Inc.",
    core_name: str = "Northwind Tools",
    price: float | None = PRICE,
    as_of: date = FRIDAY,
    tier: str | None = "gem",
    tracking: str = "none",
    inputs: ValuationInputs | None = NORTHWIND,
    extras: Mapping[str, Any] | None = None,
    **snapshot: Any,
) -> Scene:
    """A company, its valuation version and the snapshot a scan would have left.

    ``inputs`` ``None``: a company without filings (nothing valued). ``snapshot``: any column
    of the snapshot (``high_5y``, ``criteria``, ``flags``, ``stage``...).
    """
    company = store.upsert_company(
        db,
        symbol=symbol,
        exchange="NYSE",
        cik=cik,
        name=name,
        core_name=core_name,
        tracking=tracking,
        in_universe=True,
    )
    version = valued(db, company, inputs) if inputs is not None else None
    fields: dict[str, Any] = {
        "as_of": as_of,
        "price": price,
        "price_source": "csv" if price is not None else "",
        "tier": tier if version is not None else None,
        "criteria": criteria() if version is not None else [],
        "valuation_status": "valued" if version is not None else "not_valued:data",
        "fair_cons": version.fair_cons if version else None,
        "fair_base": version.fair_base if version else None,
        "buy_price": version.buy_price if version else None,
        "sell_point": version.sell_point if version else None,
        "valuation_version_id": version.id if version else None,
        "extras": {"fx_per_eur": 1.0, "price_day": as_of.isoformat(), **(extras or {})},
    }
    row = store.save_snapshot(db, company.id, **(fields | snapshot))
    return Scene(company, version, row)


def set_price(db: Session, company: Company, price: float, day: date = FRIDAY) -> Snapshot:
    """What a scan does to the snapshot when a new close arrives (no stage rules run)."""
    snapshot = db.get(Snapshot, company.id)
    assert snapshot is not None
    extras = {**(snapshot.extras or {}), "price_day": day.isoformat()}
    return store.save_snapshot(db, company.id, as_of=day, price=price, extras=extras)


def answers(*against: int, answer: str = "no") -> list[dict[str, Any]]:
    """The seven checklist answers: yes, but ``answer`` for the items in ``against``."""
    return [{"item": n, "answer": answer if n in against else "yes"} for n in range(1, 8)]


def entry(kind: str, company: Company | None = None, **fields: Any) -> Entry:
    """A record as the owner types it; trades default to today, a rate of 1.0 and a reason."""
    values: dict[str, Any] = {"trade_date": TODAY, "company_id": company.id if company else None}
    if kind in ("buy", "add", "trim", "sell"):
        values |= {"fx": 1.0, "reasoning": WHY}
    return Entry(kind, **(values | fields))


def buy(
    db: Session,
    c: Context,
    company: Company,
    *,
    price: float = PRICE,
    quantity: str = TRANCHE,
    day: date | None = None,
    thesis: Mapping[str, str] | None = THESIS,
    by: str = USER,
    **fields: Any,
) -> Recorded:
    """Record a buy. The thesis is sent with the first buy only."""
    first = book.open_position(db, company.id) is None
    return actions.record(
        db,
        c,
        entry(
            "buy",
            company,
            trade_date=day or c.today,
            quantity=quantity,
            price=price,
            thesis=thesis if first else None,
            **fields,
        ),
        by,
    )


def sell(
    db: Session,
    c: Context,
    company: Company,
    *,
    price: float,
    quantity: str,
    day: date | None = None,
    by: str = USER,
    **fields: Any,
) -> Recorded:
    """Record a sale (``lesson`` for the one that closes the position)."""
    return actions.record(
        db,
        c,
        entry("sell", company, trade_date=day or c.today, quantity=quantity, price=price, **fields),
        by,
    )


def cash(db: Session, c: Context, kind: str, amount: float, day: date | None = None) -> Recorded:
    return actions.record(
        db, c, Entry(kind, day or c.today, amount_eur=amount, reasoning="cash row"), USER
    )


def held(db: Session, c: Context, symbol: str = "NWTL", **scene_fields: Any) -> Scene:
    """A scene with its first tranche bought on :data:`FIRST_BUY` at 30.10."""
    made = scene(db, symbol, **scene_fields)
    buy(db, c, made.company, day=FIRST_BUY)
    return made


def count(db: Session, model: type[Any], **where: Any) -> int:
    query = select(func.count()).select_from(model)
    for name, wanted in where.items():
        query = query.where(getattr(model, name) == wanted)
    return int(db.scalar(query) or 0)


def alerts(db: Session, kind: str | None = None) -> list[Alert]:
    query = select(Alert).order_by(Alert.id)
    return list(db.scalars(query.where(Alert.kind == kind) if kind else query))


def stage_events(db: Session, company: Company) -> list[StageEvent]:
    return list(
        db.scalars(
            select(StageEvent).where(StageEvent.company_id == company.id).order_by(StageEvent.id)
        )
    )


def stages_of(db: Session, company: Company) -> list[tuple[str, str, str]]:
    """(stage, sell reason, cause) of every stage event of a company, oldest first."""
    return [(e.to_stage, e.reason, e.cause) for e in stage_events(db, company)]


def dump(db: Session, skip: Sequence[str] = ()) -> str:
    """Every row of every trading table as text (the spider's too), to compare before and
    after. ``skip``: table names without the ``trading_contrarian_`` prefix."""
    db.flush()
    out: dict[str, list[str]] = {}
    for table in Base.metadata.sorted_tables:
        name = table.name.removeprefix("trading_contrarian_")
        if name in skip:
            continue
        rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
        out[table.name] = [repr(tuple(row)) for row in rows]
    return json.dumps(out, indent=1, sort_keys=True)
