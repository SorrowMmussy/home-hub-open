"""The showroom: a whole made-up sleeve D on the Hub test database, for the UI's mock data.

Six holdings (one at its sell point, one near its target, one with a major thesis check and a
proposal, one in two tranches), a closed position with its lesson, two watched companies, a
scanner list over three tiers with a funnel, the market gauge, job runs, stories and notes.
Every company, number and story is made up. The clock is :data:`tests.dbook.NOW`.

:mod:`tests.test_contrarian_ui_fixtures` builds it, asks every GET route of the UI and keeps
the answers in ``ui/contrarian/mock/api/`` (the UI's tests and screenshots read them there).
"""

import math
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from homehub_trading.contrarian import actions, newsroom, stages, store
from homehub_trading.contrarian.actions import Entry
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.gauge import Reading
from homehub_trading.contrarian.models import Company, CompanyNews, Run, Snapshot
from homehub_trading.contrarian.screen import CRITERIA_NAMES
from homehub_trading.contrarian.tags import TagHit
from homehub_trading.contrarian.valuation import ValuationInputs
from tests import dbook
from tests.dbook import FRIDAY, NOW, D
from tests.test_contrarian_valuation import NORTHWIND

# symbol, name, shares (the levels scale with 100e6 / shares), price on Friday, tier
HELD = (
    ("NWTL", "Northwind Tools, Inc.", 100e6, 36.90, "gem"),
    ("BWHL", "Bluewhale Logistics Corp.", 50e6, 150.20, None),
    ("HLDS", "Harbor Lane Foods Co.", 80e6, 34.10, "gem"),
    ("CRSN", "Corsan Materials Inc.", 200e6, 34.05, None),
    ("PLMR", "Palomar Retail Group", 125e6, 22.40, "gem"),
    ("OKVL", "Oakvale Instruments Ltd.", 160e6, 19.10, "gem"),
)
WATCHED = (
    ("MRDN", "Meridian Paper Corp.", 90e6, 33.80, "gem"),
    ("SLTE", "Saltee Shipping Inc.", 70e6, 51.60, "near"),
    ("QRVA", "Quarava Systems Inc.", 140e6, 31.00, "on_sale"),
)
FOUND = (
    ("FNTX", "Fenton Textiles Inc.", 110e6, 26.40, "gem"),
    ("GRVS", "Grovers Hardware Co.", 95e6, 31.90, "gem"),
    ("KLMT", "Kilmont Brewing Co.", 60e6, 62.10, "near"),
    ("ASHB", "Ashbury Medical Supply", 75e6, 49.00, "near"),
    ("DNVR", "Danver Auto Parts Inc.", 130e6, 27.70, "near"),
    ("ELSM", "Elsmere Home Goods", 85e6, 44.60, "on_sale"),
    ("BRKW", "Brookway Packaging Corp.", 105e6, 36.20, "on_sale"),
    ("TSDL", "Teasdale Electric Co.", 150e6, 26.90, "on_sale"),
    ("WYLD", "Wyld Outdoor Brands", 120e6, 33.40, "on_sale"),
    ("CPRC", "Copperice Mining Ltd.", 65e6, 71.30, "on_sale"),
)
# universe members that dropped out of the funnel: (symbol, name, first failing step)
DROPPED = (
    ("HYPX", "Hypex Labs Inc.", "C1"),
    ("ZNTH", "Zenith Spirits Corp.", "C1"),
    ("MOLT", "Molten Glassworks", "C2"),
    ("RVRS", "Riverside Cinemas", "C2"),
    ("GLDN", "Golden Mile Hotels", "C5"),
    ("IRNW", "Ironwood Freight", "C3"),
    ("PNCL", "Pinnacle Pharma Ltd.", "C10"),
)
TIMING = {"FNTX": "capitulation", "KLMT": "double_bottom", "ELSM": "channel_low"}
TIMING |= {"WYLD": "falling_knife", "MRDN": "capitulation", "NWTL": "double_bottom"}
CAUTION = {"DNVR", "TSDL"}
NET_CASH = {"GRVS", "ASHB", "OKVL", "CPRC"}


def scale(shares: float) -> float:
    return 100e6 / shares


def inputs(shares: float) -> ValuationInputs:
    return replace(NORTHWIND, shares=shares)


def weekly(price: float, fall: float, seed: int, weeks: int = 261) -> list[list[Any]]:
    """Five years of made-up weekly closes ending at ``price``: up to a peak, then a crash."""
    out = []
    peak = price / (1 - fall)
    for k in range(weeks):
        t = k / (weeks - 1)
        base = (
            peak * (0.62 + 0.38 * t / 0.55)
            if t < 0.55
            else peak - (peak - price) * ((t - 0.55) / 0.45) ** 0.8
        )
        wiggle = 1 + 0.035 * math.sin(k * 0.37 + seed) + 0.02 * math.sin(k * 1.3 + seed * 2)
        close = price if k == weeks - 1 else round(base * wiggle, 2)
        out.append([(FRIDAY - timedelta(weeks=weeks - 1 - k)).isoformat(), close])
    return out


def financials(shares: float, seed: int) -> dict[str, Any]:
    k = scale(shares)
    years = []
    for n in range(10):
        end = date(2016 + n, 12, 31)
        revenue = (2_100e6 + 210e6 * n + 60e6 * math.sin(n + seed)) / k
        earnings = revenue * (0.095 + 0.01 * math.sin(n * 0.7 + seed))
        fcf = earnings * (1.05 + 0.15 * math.sin(n * 1.1 + seed))
        years.append(
            {
                "end": end.isoformat(),
                "revenue": round(revenue),
                "earnings": round(earnings),
                "fcf": round(fcf),
                "operating_cash_flow": round(fcf * 1.3),
            }
        )
    return {
        "years": years,
        "ttm": {
            "end": "2026-09-30",
            "revenue": round(4_000e6 / k),
            "earnings": round(467.4e6 / k),
            "fcf": round(450e6 / k),
            "operating_cash_flow": round(600e6 / k),
            "annual_only": False,
        },
        "balance": {
            "cash_and_investments": round(380e6 / k),
            "total_debt": round(820e6 / k),
            "net_debt": round(440e6 / k),
            "net_debt_to_ebitda": 0.6,
            "shares": shares,
            "dilution": -0.01,
        },
    }


def criteria_rows(failing: str | None = None) -> list[dict[str, Any]]:
    values = {
        "C1": (0.62, 0.5, "hard"),
        "C2": (0.09, 0.0, "hard"),
        "C3": (1.0, 1.0, "hard"),
        "C4": (5.0, 4.0, "hard"),
        "C5": (0.6, 3.0, "hard"),
        "C6": (0.0, 1.0, "score"),
        "C7": (-0.02, 0.10, "score"),
        "C8": (1.6, 10.0, "hard"),
        "C9": (7.9, 5.0, "score"),
        "C10": (1.15, 0.5, "hard"),
        "C11": (1.0, 1.0, "hard"),
        "C12": (0.0, 0.0, "hard"),
        "C13": (0.14, 0.10, "score"),
    }
    rows = []
    for cid, (value, threshold, mode) in values.items():
        rows.append(
            {
                "id": cid,
                "name": CRITERIA_NAMES[cid],
                "value": value,
                "threshold": threshold,
                "mode": mode,
                "passed": cid != failing and not (cid == "C6" and mode == "score"),
                "note": "",
            }
        )
    return rows


def company(
    db: Session,
    symbol: str,
    name: str,
    shares: float,
    price: float,
    tier: str | None,
    *,
    seed: int,
    tracking: str = "none",
    rank: int | None = None,
) -> Company:
    fall = 0.48 + 0.04 * (seed % 5)
    extras: dict[str, Any] = {
        "old_price_text": f"back to its {2018 + seed % 3} price · revenue "
        f"{1.9 + 0.1 * (seed % 6):.1f}\N{MULTIPLICATION SIGN}",
        "caution": symbol in CAUTION,
        "net_cash": symbol in NET_CASH,
        "growth_3y": round(0.06 + 0.01 * (seed % 5), 3),
        "roic": round(0.11 + 0.01 * (seed % 4), 3),
        "implied_sentence": "The price assumes earnings fall 6.7 % a year for 5 years.",
    }
    made = dbook.scene(
        db,
        symbol,
        cik=5000 + seed,
        name=name,
        core_name=name.split(" ")[0],
        price=price,
        tier=tier,
        tracking=tracking,
        inputs=inputs(shares),
        extras=extras,
        drawdown=fall,
        high_5y=round(price / (1 - fall), 2),
        sma200=round(price * 1.12, 2),
        years_back=round(5.5 + seed % 4 * 0.8, 2),
        revenue_multiple=round(1.9 + 0.1 * (seed % 6), 2),
        flags=[TIMING[symbol]] if symbol in TIMING else [],
        score=round(78 - seed * 1.7, 1),
        rank=rank,
        criteria=criteria_rows(),
        implied_growth=-0.067,
        financials=financials(shares, seed),
        price_history=weekly(price, fall, seed),
        market_value=price * shares,
    )
    return made.company


def quantity(eur: float, price: float) -> str:
    return f"{math.floor(eur / price * 10_000) / 10_000:.4f}".rstrip("0").rstrip(".")


def story(
    db: Session,
    target: Company,
    title: str,
    key: str,
    at: datetime,
    *,
    tags: list[tuple[str, str, str]],
    kind: str = "about",
    origin: str = "gdelt",
    form: str = "",
) -> CompanyNews:
    row = CompanyNews(
        company_id=target.id,
        origin=origin,
        story_key=key,
        url="https://news.example/" + key,
        title=title,
        published_at=at,
        relevance=60 if kind == "about" else 30,
        kind=kind,
        tags=[{"tag": t, "severity": sev, "label": label} for t, sev, label in tags],
        form=form,
    )
    db.add(row)
    db.flush()
    return row


def runs(db: Session) -> None:
    for job, key, started, minutes, counts in (
        ("daily", "2026-11-20", datetime(2026, 11, 21, 7, 12), 14, {"companies": 1842, "gems": 4}),
        ("weekly", "2026-W47", datetime(2026, 11, 22, 3, 0), 41, {"companies": 1842}),
        ("events", "2026-11-23T11:45", datetime(2026, 11, 23, 11, 45), 1, {"stories": 3}),
    ):
        db.add(
            Run(
                job=job,
                run_key=key,
                status="ok",
                counts=counts,
                started_at=started,
                finished_at=started + timedelta(minutes=minutes),
            )
        )


def gauge(db: Session) -> None:
    readings = []
    for n in range(12 * 45):
        month = date(1981 + n // 12, n % 12 + 1, 1)
        if month > date(2026, 10, 1):
            break
        value = 9 + 20 * (n / 540) + 6 * math.sin(n / 40)
        readings.append(Reading(month, round(value, 1)))
    readings.append(Reading(date(2026, 11, 1), 37.8))
    store.save_gauge(db, readings)


def build(db: Session, c: Context) -> dict[str, Company]:
    """Write the showroom. Returns its companies by symbol."""
    made: dict[str, Company] = {}
    seed = 0
    for symbol, name, shares, price, tier in HELD + WATCHED + FOUND:
        seed += 1
        tracking = "owner" if (symbol, name, shares, price, tier) in WATCHED else "none"
        made[symbol] = company(
            db, symbol, name, shares, price, tier, seed=seed, tracking=tracking, rank=None
        )
    for symbol, name, failing in DROPPED:
        seed += 1
        row = company(db, symbol, name, 100e6, 40.0, None, seed=seed)
        store.save_snapshot(db, row.id, criteria=criteria_rows(failing), tier=None)
        made[symbol] = row
    # ranks within each tier, by score as the scan would
    for tier in ("gem", "near", "on_sale"):
        rows = [(s, made[s]) for s, _, _, _, t in HELD + WATCHED + FOUND if t == tier]
        for n, (_, row) in enumerate(rows, start=1):
            store.save_snapshot(db, row.id, rank=n)
    # trevin: bought in 2025, sold at its sell point this spring, the lesson kept
    seed += 1
    trevin = company(db, "TRVN", "Trevin Chemicals Corp.", 100e6, 70.10, None, seed=seed)
    made["TRVN"] = trevin
    dbook.cash(db, c, "cash_in", 2600.0, day=D("2025-01-06"))
    dbook.buy(db, c, trevin, price=30.40, quantity=quantity(98.0, 30.40), day=D("2025-02-03"))
    dbook.buy(db, c, trevin, price=25.20, quantity=quantity(98.0, 25.20), day=D("2025-04-07"))
    dbook.sell(
        db,
        c,
        trevin,
        price=58.90,
        quantity=str((float(quantity(98.0, 30.40)) + float(quantity(98.0, 25.20))).__round__(4)),
        day=D("2026-03-16"),
        sale_reason="sell_point",
        lesson="Adding at the second level was the right call: the fear passed within a year.",
    )
    # the six holdings: first tranche at the buy zone, a second one for Palomar
    first = {"NWTL": 31.20, "BWHL": 64.10, "HLDS": 38.60, "CRSN": 15.80, "PLMR": 25.10}
    first |= {"OKVL": 20.05}
    days = {"NWTL": "2026-11-12", "BWHL": "2025-09-08", "HLDS": "2026-06-15"}
    days |= {"CRSN": "2025-11-03", "PLMR": "2026-05-04", "OKVL": "2026-10-19"}
    for symbol, price in first.items():
        dbook.buy(
            db,
            c,
            made[symbol],
            price=price,
            quantity=quantity(98.0, price),
            day=D(days[symbol]),
            thesis={
                "thesis": f"{made[symbol].name} earns real cash through the cycle; the market "
                "prices in a decline that its order book does not show.",
                "fear_narrative": "One weak quarter and a sector sell-off.",
                "management_note": "Founder-led, buys back shares only below fair value.",
            },
        )
    dbook.buy(db, c, made["PLMR"], price=21.30, quantity=quantity(98.0, 21.30), day=D("2026-08-17"))
    dbook.buy(db, c, made["CRSN"], price=13.40, quantity=quantity(98.0, 13.40), day=D("2026-01-12"))
    actions.record(
        db,
        c,
        Entry("dividend", D("2026-09-30"), company_id=made["OKVL"].id, amount_eur=3.40),
        dbook.USER,
    )
    # where the prices of Friday put each holding
    for symbol in ("BWHL", "CRSN"):
        snap = db.get(Snapshot, made[symbol].id)
        assert snap is not None
        stages.apply(db, c, made[symbol], session=FRIDAY, price=snap.price)
    # news on the holdings and a major thesis check with its proposal on Harbor Lane
    at = NOW - timedelta(hours=3)
    news = story(
        db,
        made["HLDS"],
        "Harbor Lane Foods cuts its guidance for 2027",
        "hlds-guidance",
        at,
        tags=[("guidance", "major", "guidance cut")],
    )
    hit = TagHit("guidance", "major", "guidance cut", True, "words")
    newsroom.open_check(db, c, made["HLDS"], hit, news)
    story(
        db,
        made["NWTL"],
        "Northwind Tools wins a five-year supply contract",
        "nwtl-contract",
        NOW - timedelta(days=1),
        tags=[],
    )
    story(
        db,
        made["OKVL"],
        "Oakvale Instruments files its quarterly report",
        "okvl-10q",
        NOW - timedelta(days=2),
        tags=[("earnings", "minor", "results out")],
        origin="filing",
        form="10-Q",
    )
    story(
        db,
        made["PLMR"],
        "Palomar Retail names a new chief financial officer",
        "plmr-cfo",
        NOW - timedelta(days=4),
        tags=[("management", "minor", "management change")],
    )
    story(
        db,
        made["BWHL"],
        "Bluewhale Logistics shares hit a five-year high",
        "bwhl-high",
        NOW - timedelta(days=5),
        tags=[],
    )
    story(
        db,
        made["CRSN"],
        "Retail sector roundup: Corsan among movers",
        "crsn-roundup",
        NOW - timedelta(days=6),
        tags=[],
        kind="mention",
    )
    runs(db)
    gauge(db)
    db.flush()
    return made
