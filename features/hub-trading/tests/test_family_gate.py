"""Trading is the owner's: every route of both routers is closed to a person the owner has not
ticked Trading for, and such a person changes nothing.

The module declares ``grant`` / ``none``; the core gate does the closing. A ticked person gets
full access, writes included, under their own name. No cookie: the routes' own 401, as before.
Everything here is made up (the Northwind scene of :mod:`tests.dbook`, synthetic spider news).
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub.testing import add_user, assert_gated, client_for, grant, route_census
from sqlalchemy import Engine, MetaData, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import store
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.models import ManualPrice, Proposal, Transaction
from homehub_trading.models import HIGH, CalendarEvent, utcnow
from tests import dbook
from tests.conftest import USERNAME, FakeRunner
from tests.test_api import ROUTES as SPIDER_ROUTES
from tests.test_api import seed_news
from tests.test_contrarian_api import BASE, checked, holding, use
from tests.test_contrarian_api import ROUTES as CONTRARIAN_ROUTES

OWNER = USERNAME  # the conftest's first user, made without a role: the Hub's owner
OUTSIDER = "ann"
FORBIDDEN = {"detail": "module_forbidden"}
QUERY = {BASE + "/lookup": {"q": "North"}}  # the one list with a required query
# Every route the module registers: the spider's 7 and sleeve D's 37.
CENSUS = set(SPIDER_ROUTES) | {(m, BASE + p) for m, p in CONTRARIAN_ROUTES}


@pytest.fixture
def ctx(tmp_path: Path) -> Context:
    """Sleeve D's settings and clock, with the module's data dir under ``data/``."""
    return dbook.ctx(tmp_path / "data")


@pytest.fixture
def ids(app: FastAPI, factory: sessionmaker[Session], ctx: Context) -> dict[str, int]:
    """The owner's book on the test database: a holding with its buy, a guidance check with
    its story and proposal, an override; spider news and an event. Returns the path ids."""
    use(app, ctx)
    with factory() as db:
        company = holding(db, ctx)
        flag, news = checked(db, ctx, company)
        override = store.add_override(
            db, company.id, "margin_of_safety", 0.3, reason="made up", created_by=OWNER
        )
        db.commit()
        proposal = db.scalars(select(Proposal).where(Proposal.company_id == company.id)).one()
        buy = db.scalars(select(Transaction).where(Transaction.kind == "buy")).one()
        seed_news(db)
        db.add(
            CalendarEvent(
                source="alpha",
                external_id="e1",
                name="FOMC rate decision",
                category="macro",
                scheduled_at=utcnow(),
                importance=HIGH,
                url="",
            )
        )
        db.commit()
        return {
            "company_id": company.id,
            "override_id": override.id,
            "news_id": news.id,
            "flag_id": flag.id,
            "proposal_id": proposal.id,
            "transaction_id": buy.id,
        }


@pytest.fixture
def outsider(app: FastAPI) -> str:
    add_user(app, OUTSIDER)  # an adult, no tick for Trading
    return OUTSIDER


@pytest.fixture
def anon(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def engine_of(app: FastAPI) -> Engine:
    bind: Engine = app.state.session_factory.kw["bind"]
    return bind


def trading_rows(app: FastAPI) -> dict[str, list[tuple[Any, ...]]]:
    """Every ``trading_*`` table in the database: all its rows, in primary-key order."""
    engine = engine_of(app)
    meta = MetaData()
    meta.reflect(engine)
    out: dict[str, list[tuple[Any, ...]]] = {}
    with engine.connect() as conn:
        for name, table in sorted(meta.tables.items()):
            if name.startswith("trading_"):
                order = list(table.primary_key.columns) or list(table.columns)
                out[name] = [tuple(r) for r in conn.execute(select(table).order_by(*order))]
    return out


def seed_data_dir(root: Path) -> None:
    """Made-up files where the module keeps its own: ledger, outbox, bar cache, watchlist."""
    files = {
        "paper/ledger.json": '{"sleeves": {}}',
        "alerts/outbox.jsonl": '{"text": "made up"}\n',
        "cache/bars/XMPL.csv": "date,close\n2026-11-20,10\n",
        "hunter/watchlist.json": "[]",
    }
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def listing(root: Path) -> list[tuple[str, int]]:
    """Every file under ``root`` with its size."""
    return sorted(
        (p.relative_to(root).as_posix(), p.stat().st_size) for p in root.rglob("*") if p.is_file()
    )


Answers = dict[tuple[str, str], tuple[int, Any]]


def answers(client: TestClient, routes: set[tuple[str, str]], ids: dict[str, int]) -> Answers:
    """Status and JSON of every GET route, ids filled in."""
    out: Answers = {}
    for method, path in sorted(routes):
        if method == "GET":
            r = client.get(path.format(**ids), params=QUERY.get(path))
            out[(method, path)] = (r.status_code, r.json())
    return out


# ------------------------------------------------------------------------ declaration


def test_declared_grant_none(app: FastAPI) -> None:
    [trading] = [m for m in app.state.modules if m.name == "trading"]
    assert (trading.spec.access, trading.spec.spaces, trading.spec.grantable) == (
        "grant",
        "none",
        True,
    )


def test_census_counts_every_route_of_both_routers(app: FastAPI) -> None:
    census = route_census(app, "trading")
    assert census == CENSUS
    assert len(census) == 44
    registered = {
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/api/trading")
        for method in item
    }
    assert registered == census


# ---------------------------------------------------------------- an adult, no tick


def test_closed_to_an_adult_without_the_tick_and_nothing_is_written(
    app: FastAPI, ids: dict[str, int], outsider: str, ctx: Context, runner: FakeRunner
) -> None:
    seed_data_dir(ctx.signals.data_dir)
    rows, files = trading_rows(app), listing(ctx.signals.data_dir)
    assert all(rows[t] for t in ("trading_news_items", "trading_contrarian_transactions")), "seeded"

    assert_gated(app, "trading", outsider=outsider, params=ids, exempt={})
    # With a body that would be recorded, the answer is the same: the gate decides first.
    with client_for(app, outsider) as ann:
        writes = [
            ("POST", BASE + "/notes", {"text": "made up"}),
            (
                "PUT",
                f"{BASE}/companies/{ids['company_id']}/price",
                {"price": 1.0, "day": "2026-11-20"},
            ),
            ("POST", BASE + f"/proposals/{ids['proposal_id']}/accept", {"version_no": 1}),
            ("PUT", BASE + "/market/cape", {"value": 30.0}),
            ("POST", "/api/trading/spider/run", None),
        ]
        for method, path, body in writes:
            r = ann.request(method, path, json=body)
            assert (r.status_code, r.json()) == (403, FORBIDDEN), (method, path)

    assert runner.calls == []
    assert trading_rows(app) == rows
    assert listing(ctx.signals.data_dir) == files


def test_without_a_cookie_every_route_answers_401(
    app: FastAPI, anon: TestClient, ids: dict[str, int], runner: FakeRunner
) -> None:
    rows = trading_rows(app)
    for method, path in sorted(route_census(app, "trading")):
        assert anon.request(method, path.format(**ids)).status_code == 401, (method, path)
    assert runner.calls == []
    assert trading_rows(app) == rows


# ---------------------------------------------------------------- ticked, and the owner


def test_a_ticked_adult_reads_what_the_owner_reads_and_writes_under_her_name(
    app: FastAPI,
    ids: dict[str, int],
    outsider: str,
    factory: sessionmaker[Session],
    runner: FakeRunner,
) -> None:
    census = route_census(app, "trading")
    with client_for(app, OWNER) as owner:
        seen_by_owner = answers(owner, census, ids)
    assert {k: c for k, (c, _) in seen_by_owner.items() if c != 200} == {}
    assert seen_by_owner[("GET", BASE + "/holdings")][1]["rows"]
    assert seen_by_owner[("GET", "/api/trading/news")][1]

    grant(app, outsider, "trading")
    with client_for(app, outsider) as ann:
        assert answers(ann, census, ids) == seen_by_owner
        note = ann.post(BASE + "/notes", json={"text": "Ann's made-up note"})
        assert note.status_code == 201, note.text
        price = ann.put(
            BASE + f"/companies/{ids['company_id']}/price",
            json={"price": 29.5, "day": dbook.FRIDAY.isoformat()},
        )
        assert price.status_code == 200, price.text
        assert ann.post("/api/trading/spider/run").status_code == 202
    assert runner.calls == [False]

    with factory() as db:
        [row] = db.scalars(select(Transaction).where(Transaction.kind == "note")).all()
        assert row.created_by == outsider
        [typed] = db.scalars(select(ManualPrice)).all()
        assert typed.entered_by == outsider


def test_the_owner_is_unchanged(app: FastAPI, ids: dict[str, int], outsider: str) -> None:
    with client_for(app, OWNER) as owner:
        assert owner.get(BASE + "/holdings").status_code == 200
        r = owner.post(BASE + "/notes", json={"text": "The owner's made-up note"})
        assert r.status_code == 201, r.text
        assert r.json()["record"]["created_by"] == OWNER
