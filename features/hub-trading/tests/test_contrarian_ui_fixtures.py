"""The UI's mock data is what the real API answers.

``ui/contrarian/mock/api/*.json`` hold the answers of every GET route the UI reads, for two
made-up scenes: ``empty`` (a fresh install) and ``showroom`` (:mod:`tests.dshow`). The
UI's tests, the mock server of the screenshots and the types in ``ui/contrarian/types.ts`` are
built on them, so this test fails the moment an answer of the API changes shape or value.

Write them again after a deliberate change of the API:
``HUB_TRADING_WRITE_UI_FIXTURES=1 uv run pytest tests/test_contrarian_ui_fixtures.py``.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian.book import Context
from tests import dbook, dshow

BASE = "/api/trading/contrarian"
OUT = Path(__file__).resolve().parents[1] / "ui" / "contrarian" / "mock" / "api"
WRITE = os.environ.get("HUB_TRADING_WRITE_UI_FIXTURES") == "1"
LISTS = (
    "/summary",
    "/holdings",
    "/candidates",
    "/candidates?tier=gem",
    "/candidates?tier=near",
    "/candidates?tier=on_sale",
    "/watchlist",
    "/journal",
    "/journal/stats",
    "/flags?status=open",
    "/proposals?status=open",
    "/alerts?limit=20",
    "/health",
    "/market",
    "/settings",
)
PER_COMPANY = ("", "/valuations", "/prices?range=5y", "/news", "/journal", "/research")


def ask(api: TestClient, path: str) -> Any:
    response = api.get(BASE + path)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def answers(
    api: TestClient, company_ids: list[int], plans: list[tuple[int, float]]
) -> dict[str, Any]:
    out: dict[str, Any] = {f"GET {p}": ask(api, p) for p in LISTS}
    for cid in company_ids:
        for tail in PER_COMPANY:
            out[f"GET /companies/{cid}{tail}"] = ask(api, f"/companies/{cid}{tail}")
    for cid, price in plans:
        response = api.post(BASE + "/plan", json={"company_id": cid, "price": price})
        assert response.status_code == 200, response.text
        out[f"POST /plan {cid}"] = response.json()
    return out


def check(name: str, got: dict[str, Any]) -> None:
    path = OUT / f"{name}.json"
    text = json.dumps(got, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    if WRITE:
        OUT.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"{path} missing: run with HUB_TRADING_WRITE_UI_FIXTURES=1"
    kept = json.loads(path.read_text(encoding="utf-8"))
    for key in sorted(set(kept) | set(got)):
        assert kept.get(key) == json.loads(json.dumps(got.get(key))), (
            f"{name}: {key} differs from the API; write the fixtures again"
        )


@pytest.fixture
def ctx(tmp_path: Path) -> Context:
    return dbook.ctx(tmp_path)


@pytest.fixture
def api(app: FastAPI, client: TestClient, ctx: Context) -> TestClient:
    app.state.contrarian_settings = (ctx.signals, ctx.settings)
    app.state.contrarian_now = lambda: ctx.now
    return client


def test_the_empty_install_answers_are_the_ui_fixtures(api: TestClient) -> None:
    check("empty", answers(api, [], []))


def test_the_showroom_answers_are_the_ui_fixtures(
    api: TestClient, factory: sessionmaker[Session], ctx: Context
) -> None:
    with factory() as db:
        made = dshow.build(db, ctx)
        db.commit()
        ids = {s: c.id for s, c in made.items()}
    notes = (
        ("NWTL", "2026-11-18", "Read the 10-Q: orders up 4 %, the fear is about one customer."),
        (None, "2026-11-20", "Market expensive again; keeping a third in cash is fine."),
    )
    for symbol, day, text in notes:
        body = {"text": text, "day": day, "company_id": ids[symbol] if symbol else None}
        assert api.post(BASE + "/notes", json=body).status_code == 201
    shown = [ids[s] for s in ("NWTL", "BWHL", "HLDS", "CRSN", "PLMR", "OKVL", "TRVN")]
    shown += [ids[s] for s in ("MRDN", "SLTE", "QRVA", "FNTX", "GRVS", "KLMT", "DNVR")]
    plans = [(ids["MRDN"], 33.8), (ids["FNTX"], 26.4), (ids["NWTL"], 36.9), (ids["DNVR"], 27.7)]
    check("showroom", answers(api, shown, plans))
