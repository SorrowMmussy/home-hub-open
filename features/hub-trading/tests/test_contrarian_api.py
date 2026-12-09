"""Sleeve D's REST API under /api/trading/contrarian.

Every route on the real core app, on the Hub test database, with the settings and the clock of
:mod:`tests.dbook` (Monday 23 November 2026, capital 20,000, sleeve D 13 %). Every company and
number is made up.
"""

import itertools
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import newsroom, store, views
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    CompanyNews,
    Flag,
    ManualPrice,
    Transaction,
    ValuationVersion,
)
from tests import dbook
from tests.dbook import FRIDAY, NOW, PRICE, THESIS, TODAY, WHY, D, answers

BASE = "/api/trading/contrarian"


def company_row(db: Session, company_id: int) -> Company:
    row = db.get(Company, company_id)
    assert row is not None
    return row


# Every route, with an id of 1 where the path takes one.
ROUTES = [
    ("GET", "/summary"),
    ("GET", "/holdings"),
    ("GET", "/candidates"),
    ("GET", "/watchlist"),
    ("GET", "/lookup"),
    ("POST", "/companies"),
    ("GET", "/companies/{company_id}"),
    ("PATCH", "/companies/{company_id}"),
    ("GET", "/companies/{company_id}/valuations"),
    ("GET", "/companies/{company_id}/prices"),
    ("GET", "/companies/{company_id}/news"),
    ("GET", "/companies/{company_id}/journal"),
    ("GET", "/companies/{company_id}/research"),
    ("PUT", "/companies/{company_id}/thesis"),
    ("POST", "/companies/{company_id}/overrides"),
    ("DELETE", "/companies/{company_id}/overrides/{override_id}"),
    ("PUT", "/companies/{company_id}/price"),
    ("POST", "/companies/{company_id}/splits"),
    ("POST", "/company-news/{news_id}/dismiss"),
    ("GET", "/flags"),
    ("POST", "/flags/{flag_id}/resolve"),
    ("GET", "/proposals"),
    ("POST", "/proposals/{proposal_id}/accept"),
    ("POST", "/proposals/{proposal_id}/reject"),
    ("POST", "/plan"),
    ("POST", "/transactions"),
    ("POST", "/transactions/{transaction_id}/correct"),
    ("POST", "/notes"),
    ("GET", "/journal"),
    ("GET", "/journal/stats"),
    ("GET", "/alerts"),
    ("GET", "/health"),
    ("GET", "/digest/latest"),
    ("GET", "/market"),
    ("PUT", "/market/cape"),
    ("GET", "/settings"),
    ("POST", "/research/{company_id}"),
]


def url(path: str, **ids: int) -> str:
    """A route's path with its ids filled in (1 where none is given)."""
    names = ("company_id", "override_id", "news_id", "flag_id", "proposal_id", "transaction_id")
    return BASE + path.format(**{name: ids.get(name, 1) for name in names})


# ---------------------------------------------------------------------------- fixtures


@pytest.fixture
def ctx(tmp_path: Path) -> Context:
    return dbook.ctx(tmp_path)


def use(app: FastAPI, c: Context) -> None:
    """The settings and the clock the routes see."""
    app.state.contrarian_settings = (c.signals, c.settings)
    app.state.contrarian_now = lambda: c.now


@pytest.fixture
def api(app: FastAPI, client: TestClient, ctx: Context) -> TestClient:
    use(app, ctx)
    return client


@pytest.fixture
def db(factory: sessionmaker[Session]) -> Iterator[Session]:
    """A session of the test, apart from the app's own (commit to show the app a row)."""
    with factory() as session:
        yield session


def fresh(db: Session) -> Session:
    db.expire_all()
    return db


def northwind(db: Session, **fields: Any) -> Company:
    made = dbook.scene(db, **fields)
    db.commit()
    return made.company


def holding(db: Session, c: Context, **fields: Any) -> Company:
    """Northwind with its first tranche bought on 2 November at 30.10."""
    made = dbook.held(db, c, **fields)
    db.commit()
    return made.company


def ok(response: Any, code: int = 200) -> Any:
    assert response.status_code == code, response.text
    return response.json()


def buy_body(company: Company, **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "buy",
        "trade_date": TODAY.isoformat(),
        "company_id": company.id,
        "quantity": dbook.TRANCHE,
        "price": PRICE,
        "fx": 1.0,
        "reasoning": WHY,
        "checklist": answers(),
        "thesis": THESIS,
    }
    return body | fields


# ------------------------------------------------------------------- routes and login


def test_every_contrarian_route_is_listed_here(app: FastAPI) -> None:
    listed = {(m, BASE + p) for m, p in ROUTES}
    found = {
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith(BASE + "/")
        for method in item
    }
    assert found == listed


def test_every_route_needs_a_login(anon: TestClient, app: FastAPI, ctx: Context) -> None:
    use(app, ctx)
    for method, path in ROUTES:
        assert anon.request(method, url(path)).status_code == 401, (method, path)


def test_no_route_sets_a_stage_or_places_an_order() -> None:
    for _, path in ROUTES:
        assert "stage" not in path and "order" not in path, path


def test_a_fresh_install_answers_every_list_empty_ac05(api: TestClient) -> None:
    assert ok(api.get(BASE + "/holdings"))["rows"] == []
    assert ok(api.get(BASE + "/candidates"))["rows"] == []
    assert ok(api.get(BASE + "/watchlist"))["rows"] == []
    assert ok(api.get(BASE + "/journal"))["rows"] == []
    assert ok(api.get(BASE + "/flags"))["rows"] == []
    assert ok(api.get(BASE + "/proposals"))["rows"] == []
    assert ok(api.get(BASE + "/alerts"))["rows"] == []
    summary = ok(api.get(BASE + "/summary"))
    assert summary["attention"] == []
    assert summary["counts"] == {
        "holdings": 0,
        "sell_signals": 0,
        "buy_zone": 0,
        "candidates": 0,
        "watchlist": 0,
    }
    health = ok(api.get(BASE + "/health"))
    assert health == ok(api.get(BASE + "/health"))
    assert health["state"] == "idle" and health["alerts"] == [] and health["runs"] == {}
    assert health["sources"] == {} and health["as_of"] is None
    assert health["universe"]["companies"] == 0 and set(health["funnel"].values()) == {0}
    assert [c["state"] for c in health["checks"]] == ["idle", "idle", "idle", "ok"]
    assert ok(api.get(BASE + "/digest/latest")) == {"digest": None}
    assert ok(api.get(BASE + "/market")) == {"gauge": None}
    assert ok(api.get(BASE + "/journal/stats"))
    assert ok(api.get(BASE + "/settings"))


def test_without_the_migration_every_route_says_so(
    tmp_path: Path, template_db: Path, ctx: Context
) -> None:
    """A Hub database without the trading tables: 503 with the commands' own words."""
    from homehub.app import create_app

    from tests.conftest import PASSWORD, TRADING, USERNAME, make_settings, prepare_database

    folder = tmp_path / "bare"
    folder.mkdir()
    settings = make_settings(folder)
    prepare_database(settings, with_trading=False)
    app = create_app(settings, eps=[TRADING])
    use(app, ctx)
    with TestClient(app) as bare:
        login = {"username": USERNAME, "password": PASSWORD}
        assert bare.post("/api/auth/login", json=login).status_code == 200
        for path in ("/summary", "/holdings", "/health"):
            r = bare.get(BASE + path)
            assert r.status_code == 503, path
            assert "python -m homehub_trading migrate" in r.json()["detail"]


# -------------------------------------------------------------- an empty install


def test_a_fresh_install_without_a_budget_answers_empty_and_says_what_is_missing(
    app: FastAPI, client: TestClient, tmp_path: Path
) -> None:
    use(app, dbook.ctx(tmp_path, d_pct=0.0))
    holdings = ok(client.get(BASE + "/holdings"))
    assert holdings["rows"] == [] and holdings["as_of"] is None
    assert holdings["sleeve"]["has_budget"] is False
    assert holdings["sleeve"]["cash_eur"] is None
    assert (
        holdings["sleeve"]["note"] == "Set the sleeve's budget to see cash, sizes and risk checks."
    )
    health = ok(client.get(BASE + "/health"))
    assert health["sec_contact"] is False
    assert health["prices"] == {"provider": "manual", "note": "Prices: typed in"}
    assert health["universe"]["companies"] == 0
    candidates = ok(client.get(BASE + "/candidates"))
    assert candidates["rows"] == [] and candidates["total"] == 0
    assert set(candidates["funnel"].values()) == {0}


# --------------------------------------------------------------------------- holdings

HOLDING_KEYS = {
    "company",
    "stage",
    "signal",
    "quantity",
    "avg_cost",
    "cost_eur",
    "price",
    "value_eur",
    "weight",
    "pnl_eur",
    "pnl_pct",
    "sell_point",
    "to_sell_pct",
    "to_sell_abs",
    "progress",
    "stop",
    "to_stop_pct",
    "tranches",
    "flags",
    "proposals",
    "valuation_version_no",
    "plan_version_no",
    "size",
    "outside_plan",
}
SLEEVE_KEYS = {
    "value_eur",
    "cash_eur",
    "cash_weight",
    "invested_eur",
    "pnl_eur",
    "pnl_pct",
    "positions",
    "max_positions",
    "paused",
}


def test_holdings_has_the_shape_of_spec_7_6(api: TestClient, db: Session, ctx: Context) -> None:
    company = holding(db, ctx)
    body = ok(api.get(BASE + "/holdings"))
    assert body["as_of"] == FRIDAY.isoformat()
    assert set(body["sleeve"]) >= SLEEVE_KEYS
    [row] = body["rows"]
    assert set(row) >= HOLDING_KEYS, HOLDING_KEYS - set(row)
    assert row["company"] == {
        "id": company.id,
        "symbol": "NWTL",
        "name": "Northwind Tools, Inc.",
        "exchange": "NYSE",
        "currency": "USD",
    }
    assert (row["stage"], row["signal"]) == ("held", None)
    assert row["quantity"] == dbook.TRANCHE and isinstance(row["quantity"], str)
    assert row["price"] == {"value": PRICE, "as_of": "2026-11-20", "source": "csv", "stale": False}
    assert row["sell_point"] == pytest.approx(73.27, abs=0.005)
    assert row["stop"] == 16.56
    assert row["to_sell_pct"] == pytest.approx(73.27 / PRICE - 1, abs=1e-3)
    assert {"filled", "planned", "next_at", "next_open", "blocked_by"} <= set(row["tranches"])
    assert (row["tranches"]["filled"], row["tranches"]["planned"]) == (1, 3)
    assert row["tranches"]["next_at"] == 25.59
    assert row["tranches"]["next_open"] is False  # 30.10 is above the tranche level
    assert row["tranches"]["blocked_by"]
    assert (row["size"], row["plan_version_no"], row["valuation_version_no"]) == ("full", 1, 1)
    assert row["flags"] == [] and row["proposals"] == 0 and row["outside_plan"] == []
    for key in ("value_eur", "cost_eur", "pnl_eur", "weight", "progress", "to_stop_pct"):
        assert isinstance(row[key], float), key
    sleeve = body["sleeve"]
    assert sleeve["positions"] == 1 and sleeve["max_positions"] == 8
    assert sleeve["paused"] is False
    assert sleeve["value_eur"] == pytest.approx(sleeve["cash_eur"] + sleeve["invested_eur"])


def test_watchlist_lists_tracked_companies_without_a_position(
    api: TestClient, db: Session, ctx: Context
) -> None:
    holding(db, ctx)
    watched = northwind(
        db, symbol="ALDS", cik=5151, name="Alder Systems", core_name="Alder", tracking="owner"
    )
    rows = ok(api.get(BASE + "/watchlist"))["rows"]
    assert [r["company"]["id"] for r in rows] == [watched.id]
    assert rows[0]["tracking"] == "owner" and rows[0]["checks"] == 0


# ---------------------------------------------------------------- the planner (POST /plan)

PLAN_KEYS = {
    "tranche_no",
    "planned_position_eur",
    "tranche_eur",
    "quantity",
    "stop",
    "tranche_levels",
    "worst_loss_eur",
    "worst_loss_pct_capital",
    "decision",
    "checklist",
}


def test_plan_gives_the_sizes_the_stop_and_the_decision_and_writes_nothing(
    api: TestClient, db: Session
) -> None:
    company = northwind(db)
    before = dbook.dump(fresh(db))
    body = ok(api.post(BASE + "/plan", json={"company_id": company.id, "price": PRICE}))
    assert dbook.dump(fresh(db)) == before
    assert set(body) >= PLAN_KEYS
    assert body["tranche_no"] == 1
    assert (body["planned_position_eur"], body["tranche_eur"]) == (294.91, 98.30)
    assert body["stop"] == 16.56 and body["tranche_levels"] == [30.10, 25.59, 21.07]
    assert body["worst_loss_eur"] <= 100.01
    assert body["decision"]["allowed"] is True and body["decision"]["words"] == "Within the plan"
    assert {"allowed", "rule", "reason"} <= set(body["decision"])
    assert [row["item"] for row in body["checklist"]] == list(range(1, 8))
    assert all({"evidence", "prefill"} <= set(row) for row in body["checklist"])


def test_plan_names_the_rule_that_denies(api: TestClient, db: Session, ctx: Context) -> None:
    company = holding(db, ctx)
    body = ok(api.post(BASE + "/plan", json={"company_id": company.id, "price": PRICE}))
    assert body["tranche_no"] == 2
    assert body["decision"]["allowed"] is False
    assert body["decision"]["rule"] == "tranche_plan"
    assert body["decision"]["words"].startswith("Outside plan: tranche 2 needs a price")


def test_plan_without_a_budget_says_so_ac59(
    app: FastAPI, client: TestClient, db: Session, tmp_path: Path
) -> None:
    use(app, dbook.ctx(tmp_path, d_pct=0.0))
    company = northwind(db)
    before = dbook.dump(fresh(db))
    body = ok(client.post(BASE + "/plan", json={"company_id": company.id, "price": PRICE}))
    assert dbook.dump(fresh(db)) == before
    assert body["has_budget"] is False
    assert body["decision"]["words"] == "Sleeve D has no budget"
    assert body["decision"]["allowed"] is False


# ------------------------------------------------------------------------- recording


def test_a_buy_returns_the_record_the_position_and_the_risk_check(
    api: TestClient, db: Session
) -> None:
    company = northwind(db)
    body = ok(api.post(BASE + "/transactions", json=buy_body(company)), 201)
    assert {"record", "position", "risk_check"} <= set(body)
    assert body["risk_check"] == {"allowed": True, "rule": "ok", "reason": "within the plan"}
    assert body["record"]["kind"] == "buy" and body["record"]["quantity"] == dbook.TRANCHE
    assert body["record"]["tranche_no"] == 1
    assert body["position"]["company_id"] == company.id
    assert body["position"]["plan"]["stop"] == 16.56
    assert (
        fresh(db).scalar(select(Transaction.id).where(Transaction.kind == "buy"))
        == body["record"]["id"]
    )
    holdings = ok(api.get(BASE + "/holdings"))
    assert [r["company"]["symbol"] for r in holdings["rows"]] == ["NWTL"]


def test_a_buy_outside_the_plan_is_saved_with_its_rule_and_one_risk_alert(
    api: TestClient, db: Session
) -> None:
    company = northwind(db)
    body = ok(api.post(BASE + "/transactions", json=buy_body(company, quantity="10")), 201)
    assert body["risk_check"]["allowed"] is False
    assert body["risk_check"]["rule"] == "size_cap"
    assert dbook.count(fresh(db), Alert, kind="risk") == 1
    [row] = ok(api.get(BASE + "/holdings"))["rows"]
    assert row["outside_plan"] == ["outside_plan: size_cap"]


def test_without_a_budget_a_buy_is_not_checked_writes_no_cash_row_and_no_alert_ac59(
    app: FastAPI, client: TestClient, db: Session, tmp_path: Path
) -> None:
    use(app, dbook.ctx(tmp_path, d_pct=0.0))
    one = northwind(db)
    two = northwind(db, symbol="ALDS", cik=5151, name="Alder Systems", core_name="Alder")
    first = ok(client.post(BASE + "/transactions", json=buy_body(one, quantity="3")), 201)
    ok(client.post(BASE + "/transactions", json=buy_body(two, quantity="1")), 201)
    assert first["risk_check"] == {
        "allowed": None,
        "rule": "",
        "reason": "not checked: no budget set",
    }
    db = fresh(db)
    assert dbook.count(db, Transaction, kind="cash_in") == 0
    assert dbook.count(db, Alert) == 0
    body = ok(client.get(BASE + "/holdings"))
    assert body["sleeve"]["cash_eur"] is None and body["sleeve"]["cash_weight"] is None
    weights = {r["company"]["symbol"]: r["weight"] for r in body["rows"]}
    assert weights == {"NWTL": 0.75, "ALDS": 0.25}  # shares of the invested value
    assert body["sleeve"]["note"] == "Set the sleeve's budget to see cash, sizes and risk checks."


def test_a_record_that_cannot_be_true_answers_422(api: TestClient, db: Session) -> None:
    company = northwind(db)
    for bad in (
        buy_body(company, quantity="0"),
        buy_body(company, quantity="lots"),
        buy_body(company, reasoning="short"),
        buy_body(company, kind="gift"),
        buy_body(company, price=-1),
        buy_body(company, leverage=2),
        {"kind": "buy"},
    ):
        assert api.post(BASE + "/transactions", json=bad).status_code == 422, bad
    assert dbook.count(fresh(db), Transaction) == 0


def test_a_sale_of_more_than_is_held_or_a_closing_sale_without_a_lesson_is_422(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = holding(db, ctx)
    sale = {
        "kind": "sell",
        "trade_date": TODAY.isoformat(),
        "company_id": company.id,
        "price": 31.0,
        "fx": 1.0,
        "reasoning": "Selling to test the rules",
        "sale_reason": "other",
    }
    assert api.post(BASE + "/transactions", json=sale | {"quantity": "9"}).status_code == 422
    assert (
        api.post(BASE + "/transactions", json=sale | {"quantity": dbook.TRANCHE}).status_code == 422
    )
    done = ok(
        api.post(
            BASE + "/transactions",
            json=sale | {"quantity": dbook.TRANCHE, "lesson": "Cut it short, learned nothing"},
        ),
        201,
    )
    assert done["closed"]
    assert ok(api.get(BASE + "/holdings"))["rows"] == []


def test_correct_voids_and_replaces_and_the_journal_keeps_the_void_row_ac60(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = northwind(db)
    first = ok(api.post(BASE + "/transactions", json=buy_body(company, quantity="2")), 201)
    holdings = ok(api.get(BASE + "/holdings"))
    before, sleeve_before = holdings["rows"][0], holdings["sleeve"]
    assert before["quantity"] == "2"
    tid = first["record"]["id"]
    body = {"reason": "Typed 2 shares, it was 3.26", "record": buy_body(company)}
    done = ok(api.post(BASE + f"/transactions/{tid}/correct", json=body), 201)
    assert done["voided"]["id"] == tid
    assert done["record"]["id"] != tid
    holdings = ok(api.get(BASE + "/holdings"))
    after, sleeve_after = holdings["rows"][0], holdings["sleeve"]
    assert after["quantity"] == dbook.TRANCHE
    assert after["cost_eur"] > before["cost_eur"]
    # the sleeve's totals follow: the extra cost left the cash, the value is the new quantity's
    paid = after["cost_eur"] - before["cost_eur"]
    assert sleeve_after["cash_eur"] == pytest.approx(sleeve_before["cash_eur"] - paid, abs=0.01)
    assert sleeve_after["cost_eur"] == pytest.approx(after["cost_eur"], abs=0.01)
    assert sleeve_after["invested_eur"] == pytest.approx(after["value_eur"], abs=0.01)
    assert after["plan_version_no"] == 2
    rows = ok(api.get(BASE + "/journal"))["rows"]
    void = next(r for r in rows if r["id"] == tid)
    assert void["void"] is True and void["voided_at"] == "2026-11-23T12:00:00+00:00"
    assert void["voided_reason"] == "Typed 2 shares, it was 3.26"
    assert void["quantity"] == "2"
    assert next(r for r in rows if r["id"] == done["record"]["id"])["corrects_id"] == tid
    # a record corrected already cannot be corrected again
    again = api.post(BASE + f"/transactions/{tid}/correct", json=body)
    assert again.status_code == 409
    assert api.post(BASE + "/transactions/999/correct", json=body).status_code == 404
    assert api.post(BASE + f"/transactions/{tid}/correct", json={"reason": "x"}).status_code in (
        409,
        422,
    )
    assert (
        api.post(BASE + f"/transactions/{done['record']['id']}/correct", json={}).status_code == 422
    )


# ------------------------------------------------------------- typed prices


def test_a_typed_price_writes_a_row_and_moves_the_stage_in_the_same_request(
    api: TestClient, db: Session
) -> None:
    company = northwind(db, price=None, tier=None, tracking="owner")
    body = {"price": 31.0, "day": FRIDAY.isoformat(), "reason": "From the broker's screen"}
    done = ok(api.put(BASE + f"/companies/{company.id}/price", json=body))
    db = fresh(db)
    [row] = db.scalars(select(ManualPrice)).all()
    assert (row.company_id, row.day, row.price, row.reason) == (
        company.id,
        FRIDAY,
        31.0,
        "From the broker's screen",
    )
    assert done["price"] == {"id": row.id, "day": "2026-11-20", "price": 31.0}
    assert done["stage"] == "buy_zone"  # 31.00 is under the buy price 32.26
    detail = ok(api.get(BASE + f"/companies/{company.id}"))
    assert detail["price"]["source"] == "manual"


def test_a_typed_price_at_the_stop_raises_the_stop_signal_and_its_alert_at_once(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = holding(db, ctx)
    body = {"price": 16.55, "day": FRIDAY.isoformat()}
    done = ok(api.put(BASE + f"/companies/{company.id}/price", json=body))
    assert (done["stage"], done["signal"]) == ("sell_signal", "stop")
    assert [e["to_stage"] for e in done["stage_events"]] == ["sell_signal"]
    [line] = done["alerts"]
    assert line.startswith("🔴 STOP NWTL $16.55 ≤ $16.56")
    assert [a.kind for a in dbook.alerts(fresh(db))] == ["stop"]
    [row] = ok(api.get(BASE + "/holdings"))["rows"]
    assert (row["stage"], row["signal"]) == ("sell_signal", "stop")
    summary = ok(api.get(BASE + "/summary"))
    assert summary["counts"]["sell_signals"] == 1
    assert summary["attention"][0]["kind"] == "stop"


def test_a_price_older_than_three_sessions_is_stale(
    api: TestClient, db: Session, ctx: Context
) -> None:
    """Monday the 23rd: a price of Wednesday the 18th is three sessions old, Tuesday's four."""
    company = holding(db, ctx, as_of=D("2026-11-18"))
    [row] = ok(api.get(BASE + "/holdings"))["rows"]
    assert row["price"]["stale"] is False
    dbook.set_price(fresh(db), company, PRICE, D("2026-11-17"))
    db.commit()
    [row] = ok(api.get(BASE + "/holdings"))["rows"]
    assert row["price"]["stale"] is True
    assert ok(api.get(BASE + "/watchlist"))["rows"] == []


def test_a_typed_price_for_a_day_to_come_or_at_zero_is_refused(
    api: TestClient, db: Session
) -> None:
    company = northwind(db)
    path = BASE + f"/companies/{company.id}/price"
    assert api.put(path, json={"price": 30.0, "day": "2026-11-24"}).status_code == 422
    assert api.put(path, json={"price": 0, "day": "2026-11-20"}).status_code == 422
    assert api.put(path, json={"price": 30.0}).status_code == 422
    assert (
        api.put(BASE + "/companies/999/price", json={"price": 1, "day": "2026-11-20"}).status_code
        == 404
    )
    assert dbook.count(fresh(db), ManualPrice) == 0


# ---------------------------------------------------------------------------- splits


def test_a_typed_split_writes_the_split_a_version_and_a_plan_version(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = holding(db, ctx)
    before = ok(api.get(BASE + "/holdings"))["rows"][0]
    body = {"ex_date": "2026-11-20", "ratio": 2, "reason": "2-for-1 split"}
    done = ok(api.post(BASE + f"/companies/{company.id}/splits", json=body), 201)
    assert done["split"]["ratio"] == 2 and done["split"]["ex_date"] == "2026-11-20"
    assert done["version"]["trigger"] == "split"
    assert done["plan"]["stop"] == pytest.approx(8.28, abs=0.005)
    after = ok(api.get(BASE + "/holdings"))["rows"][0]
    assert after["plan_version_no"] == 2
    assert after["stop"] == pytest.approx(8.28, abs=0.005)
    assert after["cost_eur"] == before["cost_eur"]
    assert api.post(BASE + "/companies/999/splits", json=body).status_code == 404
    bad = {"ex_date": "2026-11-20", "ratio": 0, "reason": "x"}
    assert api.post(BASE + f"/companies/{company.id}/splits", json=bad).status_code == 422


# ------------------------------------------------------------------ candidates

SCANNED = (
    # symbol, cik, name, tier, failing hard criteria, score
    ("NWTL", 4242, "Northwind Tools, Inc.", "gem", (), 81.0),
    ("ALDS", 5151, "Alder Systems Corp", "near", (), 70.0),
    ("BWHL", 6161, "Bluewheel Logistics", "on_sale", (), 55.0),
    ("CBFR", 7171, "Cobalt Fibre Inc", None, ("C2",), 40.0),
    ("DXTR", 8181, "Dexter Brands", None, ("C1",), 30.0),
    ("EVRG", 9191, "Evergrain Foods", None, ("C5",), 20.0),
)


def scanned(db: Session) -> dict[str, Company]:
    out = {}
    for rank, (symbol, cik, name, tier, failing, score) in enumerate(SCANNED, 1):
        made = dbook.scene(
            db,
            symbol,
            cik=cik,
            name=name,
            core_name=name.split()[0],
            tier=tier,
            criteria=dbook.criteria(*failing),
            score=score,
            rank=rank,
        )
        out[symbol] = made.company
    db.commit()
    return out


def test_the_funnel_is_nested_and_ends_at_the_gems_ac18(api: TestClient, db: Session) -> None:
    scanned(db)
    body = ok(api.get(BASE + "/candidates"))
    f = body["funnel"]
    steps = ["universe", "crashed", "growing", "cash_and_debt", "below_conservative", "buy_zone"]
    assert [f[s] for s in steps] == [6, 5, 4, 3, 2, 1]
    assert all(f[a] >= f[b] for a, b in itertools.pairwise(steps))
    gems = ok(api.get(BASE + "/candidates", params={"tier": "gem"}))["rows"]
    assert f["buy_zone"] == len(gems) == body["counts"]["gem"]
    assert [r["company"]["symbol"] for r in body["rows"]] == ["NWTL", "ALDS", "BWHL"]
    assert body["as_of"] == "2026-11-20" and body["priced"] is True and body["total"] == 3


def test_candidates_filter_by_tier_and_text_and_page(api: TestClient, db: Session) -> None:
    scanned(db)

    def symbols(**params: Any) -> list[str]:
        return [
            r["company"]["symbol"] for r in ok(api.get(BASE + "/candidates", params=params))["rows"]
        ]

    assert symbols(tier="near") == ["ALDS"]
    assert symbols(q="bluewheel") == ["BWHL"]
    assert symbols(q="nwt") == ["NWTL"]
    assert symbols(q="dexter") == []  # not listed: it fails C1
    assert symbols(limit=1, offset=1) == ["ALDS"]
    assert symbols(offset=5) == []
    for bad in ({"tier": "approaching"}, {"limit": 0}, {"limit": 201}, {"offset": -1}):
        assert api.get(BASE + "/candidates", params=bad).status_code == 422, bad


@pytest.mark.parametrize("priced", [True, False])
def test_candidates_load_light_rows_and_answer_the_same(
    factory: sessionmaker[Session], db: Session, ctx: Context, priced: bool
) -> None:
    """Three queries whatever the page size (the list, its page, the gauge), none of them
    reading the big JSON columns, and the rows and order of a full load."""
    for company in scanned(db).values():
        if not priced:
            store.save_snapshot(db, company.id, price=None)
    db.commit()
    full = {c.id: views.candidate_out(c, s) for c, s in store.snapshots(db)}
    names = [symbol for symbol, _, _, tier, _, _ in SCANNED if tier or not priced]

    statements: list[str] = []

    def note(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        statements.append(statement)

    with factory() as own:
        event.listen(own.get_bind(), "before_cursor_execute", note)
        try:
            body = views.candidates(own, ctx)
        finally:
            event.remove(own.get_bind(), "before_cursor_execute", note)
    assert body["priced"] is priced
    assert [r["company"]["symbol"] for r in body["rows"]] == names
    assert body["rows"] == [full[r["company"]["id"]] for r in body["rows"]]
    assert len(statements) == 3
    assert not any("price_history" in s or "financials" in s for s in statements)


def test_a_candidate_row_carries_its_numbers(api: TestClient, db: Session) -> None:
    scanned(db)
    row = ok(api.get(BASE + "/candidates", params={"tier": "gem"}))["rows"][0]
    assert row["buy_price"] == pytest.approx(32.26, abs=0.005)
    assert row["fair_cons"] == pytest.approx(37.95, abs=0.005)
    assert row["sell_point"] == pytest.approx(73.27, abs=0.005)
    assert row["vs_buy_price"] == pytest.approx(PRICE / row["buy_price"] - 1)
    assert row["rank"] == 1 and row["score"] == 81.0
    summary = ok(api.get(BASE + "/summary"))
    assert summary["counts"]["buy_zone"] == 1 and summary["counts"]["candidates"] == 3


# -------------------------------------------------------------------------- companies


def test_lookup_finds_by_ticker_or_name_exact_ticker_first(api: TestClient, db: Session) -> None:
    scanned(db)
    rows = ok(api.get(BASE + "/lookup", params={"q": "al"}))["rows"]
    assert rows[0]["symbol"] == "ALDS"
    assert {r["symbol"] for r in ok(api.get(BASE + "/lookup", params={"q": "foods"}))["rows"]} == {
        "EVRG"
    }
    assert ok(api.get(BASE + "/lookup", params={"q": "%"}))["rows"] == []
    assert api.get(BASE + "/lookup").status_code == 422
    assert api.get(BASE + "/lookup", params={"q": ""}).status_code == 422


def test_track_by_symbol_or_cik_and_add_one_the_sec_does_not_know(
    api: TestClient, db: Session
) -> None:
    companies = scanned(db)
    by_symbol = ok(api.post(BASE + "/companies", json={"symbol": "alds"}), 201)
    assert by_symbol["company"]["id"] == companies["ALDS"].id
    by_cik = ok(api.post(BASE + "/companies", json={"cik": 6161}), 201)
    assert by_cik["company"]["symbol"] == "BWHL"
    added = ok(
        api.post(
            BASE + "/companies",
            json={"symbol": "SAP", "exchange": "XETRA", "name": "Made-up SE", "currency": "EUR"},
        ),
        201,
    )
    assert added["company"]["currency"] == "EUR"
    tracking = {c.symbol: c.tracking for c in fresh(db).scalars(select(Company))}
    assert tracking["ALDS"] == tracking["BWHL"] == tracking["SAP"] == "owner"
    watched = ok(api.get(BASE + "/watchlist"))["rows"]
    assert [r["company"]["symbol"] for r in watched] == ["ALDS", "BWHL", "SAP"]
    assert api.post(BASE + "/companies", json={"symbol": "ZZZZ"}).status_code == 404
    assert api.post(BASE + "/companies", json={}).status_code == 422
    assert api.post(BASE + "/companies", json={"cik": -1}).status_code == 422
    assert api.post(BASE + "/companies", json={"symbol": "X", "extra": 1}).status_code == 422


def test_a_61st_watch_is_refused_with_a_message(
    app: FastAPI, client: TestClient, db: Session, tmp_path: Path
) -> None:
    use(app, dbook.ctx(tmp_path, env={"HUB_TRADING_D_MAX_TRACKED": "2"}))
    companies = scanned(db)
    for symbol in ("NWTL", "ALDS"):
        ok(client.post(BASE + "/companies", json={"symbol": symbol}), 201)
    r = client.post(BASE + "/companies", json={"symbol": "BWHL"})
    assert r.status_code == 409
    assert "The watchlist is full (2 companies)" in r.json()["detail"]
    assert company_row(fresh(db), companies["BWHL"].id).tracking == "none"


def test_patch_watches_unwatches_and_keeps_the_owners_words(api: TestClient, db: Session) -> None:
    company = northwind(db)
    path = BASE + f"/companies/{company.id}"
    body = ok(
        api.patch(
            path,
            json={
                "watch": True,
                "aliases": ["  Northwind ", "northwind", "NW Tools"],
                "negative_keywords": ["wind farm"],
            },
        )
    )
    db = fresh(db)
    row = company_row(db, company.id)
    assert row.tracking == "owner"
    assert row.aliases == ["Northwind", "NW Tools"] and row.negative_keywords == ["wind farm"]
    assert body["company"]["id"] == company.id
    ok(api.patch(path, json={"watch": False}))
    assert company_row(fresh(db), company.id).tracking == "none"
    events = [(e.to_stage, e.cause) for e in dbook.stage_events(fresh(db), company)]
    assert events == [("watching", "watch"), ("buy_zone", "price"), ("candidate", "unwatch")]
    assert api.patch(BASE + "/companies/999", json={"watch": True}).status_code == 404
    assert api.patch(path, json={"watch": "maybe"}).status_code == 422
    assert api.patch(path, json={"aliases": "one"}).status_code == 422


def test_the_company_page_and_its_history(api: TestClient, db: Session, ctx: Context) -> None:
    company = holding(db, ctx)
    detail = ok(api.get(BASE + f"/companies/{company.id}"))
    assert detail["company"]["symbol"] == "NWTL"
    assert company_row(fresh(db), company.id).opened_at == NOW  # the research pick skips it
    [v] = ok(api.get(BASE + f"/companies/{company.id}/valuations"))["rows"]
    assert (v["version_no"], v["trigger"]) == (1, "initial")
    prices = ok(api.get(BASE + f"/companies/{company.id}/prices", params={"range": "1y"}))
    assert isinstance(prices, dict)
    assert ok(api.get(BASE + f"/companies/{company.id}/news"))["rows"] == []
    journal = ok(api.get(BASE + f"/companies/{company.id}/journal"))
    assert [r["kind"] for r in journal["rows"]] == ["buy"]
    assert len(journal["positions"]) == 1 and len(journal["theses"]) == 1
    research = ok(api.get(BASE + f"/companies/{company.id}/research"))
    assert research == {"enabled": False, "rows": []}
    for sub in ("", "/valuations", "/prices", "/news", "/journal", "/research"):
        assert api.get(BASE + f"/companies/999{sub}").status_code == 404, sub
    assert (
        api.get(BASE + f"/companies/{company.id}/prices", params={"range": "9y"}).status_code == 422
    )
    assert (
        api.get(BASE + f"/companies/{company.id}/news", params={"kind": "rumour"}).status_code
        == 422
    )


# ------------------------------------------------------------------- thesis and inputs


def test_a_thesis_is_a_new_version_and_a_stale_one_answers_409(
    api: TestClient, db: Session
) -> None:
    company = northwind(db)
    path = BASE + f"/companies/{company.id}/thesis"
    first = ok(api.put(path, json={"thesis": "One bad quarter", "version_no": 0}))
    assert first["version_no"] == 1
    second = ok(api.put(path, json={"thesis": "Two bad quarters", "version_no": 1}))
    assert second["version_no"] == 2
    stale = api.put(path, json={"thesis": "Shown version one", "version_no": 1})
    assert stale.status_code == 409
    assert "version 2" in stale.json()["detail"]
    theses = ok(api.get(BASE + f"/companies/{company.id}/journal"))["theses"]
    assert [t["thesis"] for t in theses] == ["Two bad quarters", "One bad quarter"]
    assert api.put(path, json={"thesis": ""}).status_code == 422
    assert api.put(path, json={"thesis": "   "}).status_code == 422
    assert api.put(path, json={}).status_code == 422
    assert api.put(BASE + "/companies/999/thesis", json={"thesis": "x"}).status_code == 404


def test_an_override_writes_a_version_and_clearing_it_writes_another(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = northwind(db)
    path = BASE + f"/companies/{company.id}/overrides"
    body = {
        "field": "margin_of_safety",
        "value": 0.20,
        "reason": "Cyclical, want more room",
        "version_no": 1,
    }
    added = ok(api.post(path, json=body), 201)
    assert added["version"]["version_no"] == 2
    assert added["version"]["trigger"] == "override" and added["version"]["actor"] == "alice"
    assert added["version"]["buy_price"] < 32.26
    oid = added["override"]["id"]
    stale = api.post(path, json=body)  # shown version 1, it is at 2 now
    assert stale.status_code == 409
    assert api.delete(f"{path}/{oid}", params={"version_no": 1}).status_code == 409
    cleared = ok(api.delete(f"{path}/{oid}", params={"version_no": 2}))
    assert cleared["override"]["cleared_at"] is not None
    assert cleared["version"]["version_no"] == 3
    assert cleared["version"]["buy_price"] == pytest.approx(32.26, abs=0.005)
    assert api.delete(f"{path}/{oid}").status_code == 409  # cleared already
    assert api.delete(f"{path}/999").status_code == 404
    assert api.delete(BASE + f"/companies/999/overrides/{oid}").status_code == 404
    versions = ok(api.get(BASE + f"/companies/{company.id}/valuations"))["rows"]
    assert sorted(v["version_no"] for v in versions) == [1, 2, 3]


def test_an_override_another_companys_id_is_404(api: TestClient, db: Session) -> None:
    one = northwind(db)
    two = northwind(db, symbol="ALDS", cik=5151, name="Alder Systems", core_name="Alder")
    added = ok(
        api.post(
            BASE + f"/companies/{one.id}/overrides",
            json={"field": "guidance", "value": 0.05, "reason": "Investor day slide"},
        ),
        201,
    )
    r = api.delete(BASE + f"/companies/{two.id}/overrides/{added['override']['id']}")
    assert r.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"field": "nonsense", "value": 1, "reason": "why"},
        {"field": "margin_of_safety", "value": 1, "reason": ""},
        {"field": "margin_of_safety", "value": 0.2},
        {"field": "margin_of_safety", "value": 0.2, "reason": "why", "applies_until": "never"},
        {"field": "margin_of_safety", "value": 0.2, "reason": "why", "version_no": -1},
    ],
)
def test_an_override_that_cannot_be_applied_answers_422(
    api: TestClient, db: Session, body: dict[str, Any]
) -> None:
    company = northwind(db)
    assert api.post(BASE + f"/companies/{company.id}/overrides", json=body).status_code == 422
    assert dbook.count(fresh(db), ValuationVersion) == 1


# ------------------------------------------------------------- thesis checks and proposals


def story(db: Session, company: Company, title: str, key: str = "url:1") -> CompanyNews:
    row = CompanyNews(
        company_id=company.id,
        origin="gdelt",
        story_key=key,
        url="https://news.example/" + key,
        title=title,
        published_at=NOW,
        relevance=60,
        kind="about",
    )
    db.add(row)
    db.flush()
    return row


def checked(
    db: Session, c: Context, company: Company, title: str = "Northwind cuts guidance"
) -> tuple[Flag, CompanyNews]:
    """A major guidance check on a company, opened by one story (with its proposal when held)."""
    from homehub_trading.contrarian.tags import TagHit

    news = story(db, company, title)
    hit = TagHit("guidance", "major", "guidance cut", True, "words")
    flag, _, _ = newsroom.open_check(db, c, company, hit, news)
    db.commit()
    return flag, news


def test_a_major_check_on_a_holding_lists_with_its_proposal_and_accepting_writes_a_version(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = holding(db, ctx)
    flag, _ = checked(db, ctx, company)
    flags = ok(api.get(BASE + "/flags", params={"status": "open"}))["rows"]
    assert [(f["id"], f["tag"], f["severity"], f["story_count"]) for f in flags] == [
        (flag.id, "guidance", "major", 1)
    ]
    [proposal] = ok(api.get(BASE + "/proposals", params={"status": "open"}))["rows"]
    assert proposal["kind"] == "risk_discount"
    assert proposal["proposed_value"] == pytest.approx(73.27 * 0.9, abs=0.01)
    [row] = ok(api.get(BASE + "/holdings"))["rows"]
    assert row["proposals"] == 1 and row["flags"][0]["severity"] == "major"
    assert row["tranches"]["next_open"] is False
    path = BASE + f"/proposals/{proposal['id']}"
    assert api.post(path + "/accept", json={"version_no": 0}).status_code == 409
    done = ok(api.post(path + "/accept", json={"note": "Fair", "version_no": 1}))
    v = done["version"]
    assert (v["trigger"], v["actor"], v["version_no"]) == ("proposal", "alice", 2)
    assert v["sell_point"] == pytest.approx(73.27 * 0.9, abs=0.01)
    assert done["proposal"]["status"] == "accepted"
    assert api.post(path + "/accept", json={}).status_code == 409  # decided already
    assert api.post(path + "/reject", json={}).status_code == 409
    assert (
        ok(api.get(BASE + "/proposals", params={"status": "accepted"}))["rows"][0]["id"]
        == (proposal["id"])
    )


def test_rejecting_a_proposal_writes_no_version(api: TestClient, db: Session, ctx: Context) -> None:
    company = holding(db, ctx)
    checked(db, ctx, company)
    [proposal] = ok(api.get(BASE + "/proposals"))["rows"]
    path = BASE + f"/proposals/{proposal['id']}/reject"
    assert api.post(path, json={"version_no": 5}).status_code == 409
    done = ok(api.post(path, json={"note": "Priced in already", "version_no": 1}))
    assert done["version"] is None and done["proposal"]["status"] == "rejected"
    assert dbook.count(fresh(db), ValuationVersion) == 1
    assert api.post(BASE + "/proposals/999/accept", json={}).status_code == 404
    assert api.post(BASE + "/proposals/999/reject", json={}).status_code == 404
    bad = BASE + f"/proposals/{proposal['id']}/accept"
    assert api.post(bad, json={"value": -1}).status_code == 422
    assert api.post(bad, json={"what": 1}).status_code == 422
    assert api.get(BASE + "/proposals", params={"status": "maybe"}).status_code == 422


def test_resolving_a_check_broken_raises_the_thesis_break_signal(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = holding(db, ctx)
    flag, _ = checked(db, ctx, company)
    path = BASE + f"/flags/{flag.id}/resolve"
    assert api.post(path, json={"outcome": "broken"}).status_code == 422  # a note is required
    assert api.post(path, json={"outcome": "gone", "note": "x"}).status_code == 422
    done = ok(api.post(path, json={"outcome": "broken", "note": "The cut is structural"}))
    assert done["flag"]["status"] == "resolved" and done["flag"]["outcome"] == "broken"
    assert [e["to_stage"] for e in done["stage_events"]] == ["sell_signal"]
    assert done["alerts"][0].startswith("🔴 THESIS BREAK NWTL")
    [row] = ok(api.get(BASE + "/holdings"))["rows"]
    assert (row["stage"], row["signal"]) == ("sell_signal", "thesis_break")
    assert api.post(path, json={"outcome": "intact", "note": "again"}).status_code == 409
    assert (
        api.post(BASE + "/flags/999/resolve", json={"outcome": "intact", "note": "x"}).status_code
        == 404
    )
    assert ok(api.get(BASE + "/flags", params={"status": "resolved"}))["rows"][0]["id"] == flag.id
    assert api.get(BASE + "/flags", params={"status": "maybe"}).status_code == 422


def test_dismissing_a_story_closes_the_check_it_alone_opened(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = northwind(db, tracking="owner")
    flag, news = checked(db, ctx, company, "Northwind Tools cuts its outlook")
    news_rows = ok(api.get(BASE + f"/companies/{company.id}/news"))["rows"]
    assert [n["id"] for n in news_rows] == [news.id]
    done = ok(api.post(BASE + f"/company-news/{news.id}/dismiss"))
    assert done["closed_checks"] == [flag.id] and done["news"]["dismissed"] is True
    assert ok(api.get(BASE + "/flags", params={"status": "open"}))["rows"] == []
    again = ok(api.post(BASE + f"/company-news/{news.id}/dismiss"))
    assert again["closed_checks"] == []
    assert api.post(BASE + "/company-news/999/dismiss").status_code == 404


# ------------------------------------------------------------------ notes and journal


def test_notes_and_the_journal_filters_and_stats(
    api: TestClient, db: Session, ctx: Context
) -> None:
    company = holding(db, ctx)
    note = ok(
        api.post(
            BASE + "/notes", json={"text": "Listened to the Q3 call", "company_id": company.id}
        ),
        201,
    )
    assert note["record"]["kind"] == "note" and note["record"]["company"]["symbol"] == "NWTL"
    ok(api.post(BASE + "/notes", json={"text": "Portfolio thought"}), 201)
    assert api.post(BASE + "/notes", json={"text": ""}).status_code == 422
    assert api.post(BASE + "/notes", json={"text": "x", "company_id": 999}).status_code == 404

    def kinds(**params: Any) -> list[str]:
        return [r["kind"] for r in ok(api.get(BASE + "/journal", params=params))["rows"]]

    assert sorted(kinds()) == ["buy", "cash_in", "note", "note"]
    assert kinds(kind="notes") == ["note", "note"]
    assert kinds(kind="buys") == ["buy"]
    assert kinds(kind="cash") == ["cash_in"]
    assert kinds(company=company.id, kind="notes") == ["note"]
    assert kinds(**{"from": "2026-11-03"}) == ["note", "note"]
    assert kinds(to="2026-11-02", kind="buys") == ["buy"]
    assert kinds(limit=1) and len(kinds(limit=1)) == 1
    assert api.get(BASE + "/journal", params={"kind": "Buy!"}).status_code == 422
    assert api.get(BASE + "/journal", params={"from": "yesterday"}).status_code == 422
    old = note["record"]["id"]
    fixed = ok(
        api.post(
            BASE + f"/transactions/{old}/correct", json={"reason": "typo", "text": "Q3 call: fine"}
        ),
        201,
    )
    assert fixed["record"]["reasoning"] == "Q3 call: fine"
    assert (
        api.post(
            BASE + f"/transactions/{fixed['record']['id']}/correct", json={"reason": "x"}
        ).status_code
        == 422
    )
    stats = ok(api.get(BASE + "/journal/stats"))
    assert isinstance(stats, dict) and stats


# --------------------------------------------------------------- scanner, market, settings


def test_alerts_digest_market_and_settings(api: TestClient, db: Session, ctx: Context) -> None:
    company = holding(db, ctx)
    api.put(BASE + f"/companies/{company.id}/price", json={"price": 16.0, "day": "2026-11-20"})
    [alert] = ok(api.get(BASE + "/alerts"))["rows"]
    assert alert["kind"] == "stop" and alert["essential"] is True and alert["status"] == "pending"
    assert api.get(BASE + "/alerts", params={"limit": 0}).status_code == 422
    gauge = ok(api.put(BASE + "/market/cape", json={"value": 37.8}))["gauge"]
    assert gauge["value"] == 37.8 and gauge["typed_in"] is True
    assert ok(api.get(BASE + "/market"))["gauge"]["value"] == 37.8
    assert api.put(BASE + "/market/cape", json={"value": 0}).status_code == 422
    assert api.put(BASE + "/market/cape", json={"value": 500}).status_code == 422
    assert api.put(BASE + "/market/cape", json={}).status_code == 422
    settings = ok(api.get(BASE + "/settings"))
    assert settings["d_pct"] == 0.13 and settings["plan"]["max_positions"] == 8
    assert settings["kill_drawdown"] == 0.25
    assert ok(api.get(BASE + "/digest/latest")) == {"digest": None}


def test_settings_say_whether_a_secret_is_set_and_never_give_it_out(
    app: FastAPI, client: TestClient, tmp_path: Path
) -> None:
    env = {"HUB_TRADING_EOD_PROVIDER": "massive", "HUB_TRADING_MASSIVE_API_KEY": "mk-SECRET-1"}
    c = dbook.ctx(
        tmp_path, env=env, sec_contact="Someone someone@example.org", alert_cmd="/opt/SECRET-send"
    )
    use(app, c)
    text = client.get(BASE + "/settings").text
    for secret in ("mk-SECRET-1", "someone@example.org", "SECRET-send"):
        assert secret not in text
    settings = client.get(BASE + "/settings").json()
    assert settings["sec_contact_set"] is True and settings["alerts"]["command_set"] is True
    assert settings["prices"]["provider"] == "massive"
    for path in ("/health", "/summary"):
        assert "mk-SECRET-1" not in client.get(BASE + path).text


def test_research_is_refused_while_off_and_queued_once_while_on(
    app: FastAPI, client: TestClient, db: Session, tmp_path: Path
) -> None:
    use(app, dbook.ctx(tmp_path))
    company = northwind(db)
    off = client.post(BASE + f"/research/{company.id}")
    assert off.status_code == 409 and "HUB_TRADING_D_RESEARCH=1" in off.json()["detail"]
    use(app, dbook.ctx(tmp_path, env={"HUB_TRADING_D_RESEARCH": "1"}))
    first = ok(client.post(BASE + f"/research/{company.id}"), 201)
    assert first["queued"] is True and len(first["rows"]) == 1
    again = ok(client.post(BASE + f"/research/{company.id}"), 201)
    assert again["queued"] is False and len(again["rows"]) == 1
    assert client.post(BASE + "/research/999").status_code == 404


# ------------------------------------------------------- every route: 404 and 422

TODAY_S = TODAY.isoformat()
# A body each write accepts, so that an unknown id is what answers.
BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("POST", "/companies"): {"symbol": "NWTL"},
    ("PATCH", "/companies/{company_id}"): {"watch": True},
    ("PUT", "/companies/{company_id}/thesis"): {"thesis": "The fear is overblown"},
    ("POST", "/companies/{company_id}/overrides"): {
        "field": "guidance",
        "value": 0.05,
        "reason": "Investor day",
    },
    ("PUT", "/companies/{company_id}/price"): {"price": 30.0, "day": "2026-11-20"},
    ("POST", "/companies/{company_id}/splits"): {
        "ex_date": "2026-11-20",
        "ratio": 2,
        "reason": "2-for-1",
    },
    ("POST", "/flags/{flag_id}/resolve"): {"outcome": "intact", "note": "Still fine"},
    ("POST", "/proposals/{proposal_id}/accept"): {"note": "ok"},
    ("POST", "/proposals/{proposal_id}/reject"): {"note": "no"},
    ("POST", "/plan"): {"company_id": 999, "price": 30.0},
    ("POST", "/transactions"): {
        "kind": "cash_in",
        "trade_date": TODAY_S,
        "amount_eur": 100.0,
    },
    ("POST", "/transactions/{transaction_id}/correct"): {"reason": "typo", "text": "fixed"},
    ("POST", "/notes"): {"text": "A note"},
    ("PUT", "/market/cape"): {"value": 30.0},
}
WITH_ID = [(m, p) for m, p in ROUTES if "{" in p]


@pytest.mark.parametrize(("method", "path"), WITH_ID, ids=[f"{m} {p}" for m, p in WITH_ID])
def test_an_unknown_id_answers_404(api: TestClient, method: str, path: str) -> None:
    r = api.request(
        method,
        url(
            path,
            **dict.fromkeys(("company_id",), 999),
            override_id=999,
            news_id=999,
            flag_id=999,
            proposal_id=999,
            transaction_id=999,
        ),
        json=BODIES.get((method, path)),
    )
    assert r.status_code == 404, r.text


def test_plan_for_an_unknown_company_answers_404(api: TestClient) -> None:
    assert api.post(BASE + "/plan", json={"company_id": 999, "price": 30.0}).status_code == 404


@pytest.mark.parametrize(("method", "path"), list(BODIES), ids=[f"{m} {p}" for m, p in BODIES])
def test_a_body_that_does_not_fit_answers_422(
    api: TestClient, db: Session, method: str, path: str
) -> None:
    northwind(db)
    before = dbook.dump(fresh(db))
    bads: tuple[Any, ...] = ({**(BODIES[(method, path)] or {}), "unexpected": 1}, [], "text")
    for bad in bads:
        r = api.request(method, url(path), json=bad)
        assert r.status_code == 422, (bad, r.text)
    assert dbook.dump(fresh(db)) == before


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "cash_in", "trade_date": TODAY_S},  # no amount
        {"kind": "dividend", "trade_date": TODAY_S, "amount_eur": -5},
        {"kind": "buy", "trade_date": TODAY_S},  # no company, quantity, price
        {"kind": "buy", "trade_date": "2026-13-01", "company_id": 1},
        {"kind": "sell", "trade_date": TODAY_S, "company_id": 1, "quantity": "1", "price": 1},
    ],
)
def test_records_that_cannot_be_true_answer_422(
    api: TestClient, db: Session, body: dict[str, Any]
) -> None:
    northwind(db)
    assert api.post(BASE + "/transactions", json=body).status_code == 422, body


def test_cash_rows_and_dividends_are_recorded(api: TestClient, db: Session) -> None:
    company = northwind(db)
    for kind, amount in (("cash_in", 500.0), ("cash_out", 200.0)):
        body = {"kind": kind, "trade_date": TODAY_S, "amount_eur": amount}
        ok(api.post(BASE + "/transactions", json=body), 201)
    dividend = {"kind": "dividend", "trade_date": TODAY_S, "company_id": company.id}
    ok(api.post(BASE + "/transactions", json={**dividend, "amount_eur": 10.0}), 201)
    sleeve = ok(api.get(BASE + "/holdings"))["sleeve"]
    # the owner started with a cash row of his own: no budget row is invented next to it,
    # and the summary shows the difference as a hint
    assert sleeve["cash_eur"] == pytest.approx(310.0)
    assert sleeve["budget_hint"] == "Budget is EUR 2,600, cash rows add up to EUR 300"
    rows = ok(api.get(BASE + "/journal", params={"kind": "cash"}))["rows"]
    assert sorted(r["kind"] for r in rows) == ["cash_in", "cash_out", "dividend"]
    assert api.post(BASE + "/transactions", json={**dividend, "amount_eur": -1}).status_code == 422
    too_much = {"kind": "cash_out", "trade_date": TODAY_S, "amount_eur": 1000.0}
    assert api.post(BASE + "/transactions", json=too_much).status_code == 422


# ------------------------------------------------------------------ limits


def test_a_system_tracked_company_gives_way_first_when_the_owner_tracks_one_more(
    app: FastAPI, client: TestClient, db: Session, tmp_path: Path
) -> None:
    use(app, dbook.ctx(tmp_path, env={"HUB_TRADING_D_MAX_TRACKED": "2"}))
    companies = scanned(db)
    for symbol, tracking in (("ALDS", "system"), ("BWHL", "system")):
        companies[symbol].tracking = tracking
    db.commit()
    ok(client.post(BASE + "/companies", json={"symbol": "NWTL"}), 201)  # BWHL ranks lower
    now = {s: company_row(fresh(db), c.id).tracking for s, c in companies.items()}
    assert (now["NWTL"], now["ALDS"], now["BWHL"]) == ("owner", "system", "none")
    ok(client.post(BASE + "/companies", json={"symbol": "CBFR"}), 201)
    assert company_row(fresh(db), companies["ALDS"].id).tracking == "none"
    refused = client.post(BASE + "/companies", json={"symbol": "DXTR"})
    assert refused.status_code == 409  # only the owner's own are left
    assert "The watchlist is full (2 companies)" in refused.json()["detail"]
    assert company_row(fresh(db), companies["DXTR"].id).tracking == "none"


def test_an_unanswered_proposal_expires_after_30_days_and_cannot_be_answered_then(
    app: FastAPI, client: TestClient, db: Session, ctx: Context
) -> None:
    use(app, ctx)
    company = holding(db, ctx)
    checked(db, ctx, company)
    [proposal] = ok(client.get(BASE + "/proposals", params={"status": "open"}))["rows"]
    assert newsroom.expire_proposals(fresh(db), NOW + timedelta(days=29, hours=23)) == 0
    # overdue, but the daily job has not closed it yet: the owner is told it expired
    use(app, dbook.later(ctx, days=30))
    path = BASE + f"/proposals/{proposal['id']}"
    for answer in ("/accept", "/reject"):
        r = client.post(path + answer, json={"note": "late", "version_no": 1})
        assert r.status_code == 409 and "expired" in r.json()["detail"], answer
    assert dbook.count(fresh(db), ValuationVersion) == 1
    assert newsroom.expire_proposals(fresh(db), NOW + timedelta(days=30)) == 1
    db.commit()
    [expired] = ok(client.get(BASE + "/proposals", params={"status": "expired"}))["rows"]
    assert expired["id"] == proposal["id"]
    r = client.post(path + "/accept", json={"note": "late"})
    assert r.status_code == 409 and r.json()["detail"] == "This proposal is expired already."


def test_a_third_research_note_in_one_local_day_waits_for_the_next(
    db: Session, tmp_path: Path
) -> None:
    from homehub_trading.contrarian import research

    env = {"HUB_TRADING_D_RESEARCH": "1", "HUB_TRADING_TZ": "Europe/Athens"}
    # Monday 22:30 UTC is already Tuesday 00:30 in Athens
    night = dbook.ctx(tmp_path, datetime(2026, 11, 23, 22, 30), env=env)
    companies = scanned(db)
    for symbol in ("NWTL", "ALDS", "BWHL"):
        assert research.request(db, night, companies[symbol], "owner") is not None
    first, second = (research.next_request(db, night) for _ in range(2))
    assert first is not None and second is not None
    tuesday = dbook.later(night, to=datetime(2026, 11, 24, 20, 0))  # 22:00 Tuesday, local
    assert research.next_request(db, tuesday) is None  # two today: the third waits
    wednesday = dbook.later(night, to=datetime(2026, 11, 24, 22, 5))  # 00:05 Wednesday, local
    third = research.next_request(db, wednesday)
    assert third is not None and third["company"]["symbol"] == "BWHL"


# ------------------------------------------- happy paths: digest, journal stats


def test_the_latest_digest_is_the_newest_week_with_its_line_and_body(
    api: TestClient, db: Session
) -> None:
    from homehub_trading.contrarian import store

    store.save_digest(db, "2026-W47", {"new_gems": []}, "🗓 Contrarian week 47", NOW)
    line = "🗓 Contrarian week 48: 2 new gems, 1 dropped, 6 held"
    store.save_digest(db, "2026-W48", {"new_gems": ["NWTL", "ALDS"]}, line, NOW)
    db.commit()
    digest = ok(api.get(BASE + "/digest/latest"))["digest"]
    assert (digest["iso_week"], digest["line"]) == ("2026-W48", line)
    assert digest["body"]["new_gems"] == ["NWTL", "ALDS"] and "scanner" in digest["body"]
    assert digest["created_at"] == "2026-11-23T12:00:00+00:00"


def test_journal_stats_count_a_closed_position_with_its_numbers(
    api: TestClient, db: Session, ctx: Context
) -> None:
    made = dbook.held(db, ctx)
    dbook.sell(db, ctx, made.company, price=40.0, quantity=dbook.TRANCHE, lesson="Fair value.")
    db.commit()
    stats = ok(api.get(BASE + "/journal/stats"))
    assert (stats["count"], stats["winners"], stats["win_share"]) == (1, 1, 1.0)
    assert stats["realized_eur"] == pytest.approx(3.26 * (40.0 - 30.10), abs=0.01)
    assert stats["average_gain_pct"] == pytest.approx(40.0 / 30.10 - 1, abs=1e-3)
    assert stats["average_loss_pct"] is None and stats["average_days_held"] == 21.0
    [closed] = stats["closed"]
    assert closed["company"]["symbol"] == "NWTL" and closed["days_held"] == 21
    assert closed["lesson"] == "Fair value." and closed["rule_breaks"] == []
    assert sum(g["count"] for g in stats["by_exit_reason"].values()) == 1


def test_the_funnel_counts_only_screened_universe_members_ac18(
    api: TestClient, db: Session
) -> None:
    from homehub_trading.contrarian import store

    scanned(db)
    abroad = store.upsert_company(
        db,
        symbol="SAP",
        exchange="XETRA",
        name="SAP SE",
        core_name="SAP",
        tracking="owner",
        in_universe=False,
    )
    store.save_snapshot(db, abroad.id, as_of=FRIDAY, price=180.0, criteria=[])
    dbook.scene(db, "NEWB", cik=9393, name="Newborn Labs", core_name="Newborn", inputs=None)
    db.commit()
    f = ok(api.get(BASE + "/candidates"))["funnel"]
    steps = ["universe", "crashed", "growing", "cash_and_debt", "below_conservative", "buy_zone"]
    assert [f[s] for s in steps] == [6, 5, 4, 3, 2, 1]  # neither is counted as passing
    assert ok(api.get(BASE + "/health"))["funnel"] == f
