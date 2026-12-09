"""A small made-up market for the sleeve D job tests: a fake SEC, a fake price feed, a clock.

Seven companies, each there for a reason:

- NWTL  quality, crashed 65 % from last year's high: the gem
- FRGN  the same story, based in China: caution flag
- STDY  quality at its high: nothing to see
- LOSS  loses money: not valued
- BANK  a bank (SIC 6022): never in the universe
- TINY  revenue under the floor: registered, not in the universe
- SMLL  far under the floor: never fetched
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.jobs import Scanner
from homehub_trading.data.bars import DailyBar
from homehub_trading.data.edgar import FLOWS
from homehub_trading.models import Base
from homehub_trading.settings import ContrarianSettings, SignalsSettings
from tests.dcompany import Co, bars, build, path
from tests.dfakes import CONTACT, Clock, FakeProvider, PathWeb, submissions, to_companyfacts
from tests.test_contrarian_io import ECB_XML, ie_data

FRIDAY = date(2026, 11, 20)  # the last session of the price fixtures
MONDAY_NOON = datetime(2026, 11, 23, 12, 0)  # UTC: before the US open, Friday is the last close
CRASH = path((1500, 30.0), (950, 75.0), (250, 26.0))
STEADY = path((1, 20.0), (2699, 60.0))
SHORT = tuple(STEADY[-400:])  # enough for the price floors of a company outside the universe


@dataclass(frozen=True)
class Listed:
    co: Co
    name: str
    exchange: str = "NYSE"
    sic: int = 3559
    country: str = ""
    closes: tuple[float, ...] = ()
    # recent filings as ``submissions`` lists them (see ``dfakes.filing``): news for a holder
    filings: tuple[Mapping[str, str], ...] = ()


COMPANIES: dict[str, Listed] = {
    "NWTL": Listed(Co("NWTL", 4242, quarters=3), "Northwind Tools, Inc.", closes=tuple(CRASH)),
    "FRGN": Listed(
        Co("FRGN", 4249, quarters=3),
        "Lotus Gear Holdings Ltd",
        "Nasdaq",
        country="China",
        closes=tuple(c * 1.02 for c in CRASH),
    ),
    "STDY": Listed(Co("STDY", 4243, quarters=3), "Steady Works Corp", closes=tuple(STEADY)),
    "LOSS": Listed(
        Co("LOSS", 4248, margin=-0.03, quarters=3), "Lossmaker Inc", closes=tuple(CRASH)
    ),
    "BANK": Listed(Co("BANK", 4244), "Brightwater Bank Corp", sic=6022, closes=SHORT),
    "TINY": Listed(Co("TINY", 4247, revenue0=260e6 / 1.07**9), "Tiny Parts Co", closes=SHORT),
    "SMLL": Listed(Co("SMLL", 4246, revenue0=50e6), "Smallfry Inc"),
}


def dump(factory: sessionmaker[Session], skip: tuple[str, ...] = ("runs", "cursors")) -> str:
    """Every row of sleeve D's tables as text, to compare a database before and after."""
    out: dict[str, list[str]] = {}
    with factory() as db:
        for table in Base.metadata.sorted_tables:
            name = table.name.removeprefix("trading_contrarian_")
            if name == table.name or name in skip:
                continue
            rows = db.execute(select(table).order_by(*table.primary_key.columns)).all()
            out[name] = [repr(tuple(row)) for row in rows]
    return json.dumps(out, indent=1, sort_keys=True)


@dataclass
class World:
    factory: sessionmaker[Session]
    data_dir: Path
    listed: dict[str, Listed] = field(default_factory=lambda: dict(COMPANIES))
    clock: Clock = field(default_factory=lambda: Clock(MONDAY_NOON))
    web: PathWeb = field(default_factory=PathWeb)
    env: dict[str, str] = field(default_factory=dict)
    contact: str = CONTACT
    d_pct: float = 0.0  # sleeve D's share of capital (0 = no budget, as on a new install)
    alert_cmd: str = ""  # HUB_TRADING_ALERT_CMD ("" = lines are printed, nothing is marked)

    def __post_init__(self) -> None:
        self.provider = FakeProvider(
            {s: bars(x.closes, FRIDAY) for s, x in self.listed.items() if x.closes}
        )
        self.web.add("www.sec.gov/files/company_tickers_exchange.json", self._tickers)
        for tag in FLOWS["revenue"]:
            for year in (2024, 2025):
                self.web.add(
                    f"data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{year}.json", self._revenue
                )
        for quarter in ("2026Q4I", "2026Q3I", "2026Q2I"):
            self.web.add(
                f"data.sec.gov/api/xbrl/frames/us-gaap/Assets/USD/CY{quarter}.json", self._assets
            )
        for item in self.listed.values():
            self.publish(item)
        self.web.add("www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml", ECB_XML)
        self.web.add("shillerdata.com/", '<a href="/files/ie_data.xls?ver=3">data</a>')
        self.web.add("shillerdata.com/files/ie_data.xls", ie_data())

    # ---------------------------------------------------------------- the fake SEC

    def publish(self, item: Listed) -> None:
        """Put (or replace) a company's filings on the fake SEC."""
        self.listed[item.co.symbol] = item
        cik = f"CIK{item.co.cik:010d}.json"
        self.web.add(f"data.sec.gov/api/xbrl/companyfacts/{cik}", to_companyfacts(build(item.co)))
        self.web.add(
            f"data.sec.gov/submissions/{cik}",
            submissions(item.name, item.sic, item.country, recent=item.filings),
        )

    def file(self, symbol: str, *rows: Mapping[str, str]) -> None:
        """The company's ``submissions`` list these filings (newest first), replacing the
        ones it listed before."""
        self.publish(replace(self.listed[symbol], filings=tuple(rows)))

    def _tickers(self, request: httpx.Request) -> httpx.Response:
        rows: list[list[Any]] = [[x.co.cik, x.name, s, x.exchange] for s, x in self.listed.items()]
        rows.append([9999, "Counter Traded Co", "OTCC", "OTC"])
        return httpx.Response(
            200, json={"fields": ["cik", "name", "ticker", "exchange"], "data": rows}
        )

    def _revenue(self, request: httpx.Request) -> httpx.Response:
        tag, period = request.url.path.split("/")[5], request.url.path.split("/")[7]
        year = int(period[2:6])
        rows = [
            {"cik": x.co.cik, "end": f"{year}-12-31", "val": x.co.revenue(year)}
            for x in self.listed.values()
            if tag == "Revenues" and x.co.first_year <= year <= x.co.last_year
        ]
        return httpx.Response(200, json={"data": rows})

    def _assets(self, request: httpx.Request) -> httpx.Response:
        period = request.url.path.split("/")[7]
        quarter = int(period[7])
        rows = []
        for x in self.listed.values():
            if x.co.quarters >= quarter and x.co.last_year == 2025 and quarter < 4:
                end = date(2026, 3 * quarter, 30 if quarter in (2, 3) else 31)
                rows.append({"cik": x.co.cik, "end": end.isoformat(), "val": 1e9})
        return httpx.Response(200, json={"data": rows})

    # ---------------------------------------------------------------- the jobs

    @property
    def signals(self) -> SignalsSettings:
        return SignalsSettings(
            data_dir=self.data_dir,
            sec_contact=self.contact,
            d_pct=self.d_pct,
            alert_cmd=self.alert_cmd,
        )

    def ctx(self) -> Context:
        """The settings and the time, as the owner's actions take them (the same budget the
        scanner of this world uses)."""
        return Context(self.signals, ContrarianSettings.from_env(self.env), self.clock())

    def scanner(self, **kwargs: Any) -> Scanner:
        kwargs.setdefault("provider", self.provider)
        kwargs.setdefault("strict", True)  # a request under the database's write lock fails
        kwargs.setdefault("sleep", lambda _: None)
        if kwargs["provider"] is None:
            del kwargs["provider"]
        return Scanner(
            self.factory,
            self.signals,
            ContrarianSettings.from_env(self.env),
            now=self.clock,
            client=self.web.client(),
            **kwargs,
        )

    def add_session(self, day: date, closes: dict[str, float], volume: float = 1e6) -> None:
        """One more trading day on the price feed (open = the close before)."""
        for symbol, close in closes.items():
            prev = self.provider.bars[symbol][-1].close
            self.provider.bars[symbol].append(
                DailyBar(
                    day, prev, max(prev, close) * 1.004, min(prev, close) * 0.996, close, volume
                )
            )

    def new_quarter(self, symbol: str, **changes: Any) -> None:
        """The company files again: more quarters, or other numbers."""
        item = self.listed[symbol]
        self.publish(replace(item, co=replace(item.co, **changes)))


def new_world(folder: Path, **kwargs: Any) -> World:
    """A world of its own: a fresh migrated database and data dir under ``folder``."""
    from homehub.core.db import make_engine, make_session_factory

    from tests.conftest import make_settings, prepare_database

    folder.mkdir(parents=True, exist_ok=True)
    settings = make_settings(folder)
    prepare_database(settings)
    return World(make_session_factory(make_engine(settings)), folder / "data", **kwargs)
