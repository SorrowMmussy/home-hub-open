"""EDGAR companyfacts / submissions parsing and the cached fetcher. All data is synthetic."""

import json
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from homehub_trading.data.edgar import (
    COMPANYFACTS,
    PRETAX,
    EdgarFundamentals,
    earnings_reaction_day,
    parse_companyfacts,
    parse_earnings_dates,
    parse_earnings_reaction_days,
)
from homehub_trading.http import FetchError
from homehub_trading.parsers import ParseError
from homehub_trading.sources.edgar import SUBMISSIONS, MissingContact
from tests.helpers import Web

D = date.fromisoformat
CIK = 42
K19, K20, K21 = "0001-20-000001", "0001-20-000002", "0001-21-000003"  # 10-K accessions
Q1 = "0001-20-000010"  # 10-Q accession


def row(
    end: str, val: object, filed: str, start: str | None = None, form: str = "10-K", accn: str = ""
) -> dict[str, Any]:
    r: dict[str, Any] = {"end": end, "val": val, "filed": filed, "form": form, "accn": accn}
    if start:
        r["start"] = start
    return r


def year(y: int, val: object, filed: str, accn: str = "") -> dict[str, Any]:
    return row(f"{y}-12-31", val, filed, start=f"{y}-01-01", accn=accn)


def companyfacts(gaap: dict[str, Any], dei: dict[str, Any] | None = None) -> bytes:
    def unit(concept: str) -> str:
        return "shares" if "Shares" in concept else "USD"

    def tax(concepts: dict[str, Any]) -> dict[str, Any]:
        return {c: {"label": c, "units": {unit(c): rows}} for c, rows in concepts.items()}

    facts = {"us-gaap": tax(gaap), "dei": tax(dei or {})}
    data = {"cik": CIK, "entityName": "Acme Synthetic Corp", "facts": facts}
    return json.dumps(data).encode()


# Acme: SalesRevenueNet until FY2017, RevenueFromContract... after; FY2019 restated in 2021.
ACME = companyfacts(
    {
        "SalesRevenueNet": [
            year(2016, 500, "2017-02-01"),
            year(2016, 500, "2018-02-01"),
            year(2017, 600, "2018-02-01"),
        ],
        "RevenueFromContractWithCustomerExcludingAssessedTax": [
            year(2017, 600, "2019-02-01"),
            year(2018, 800, "2019-02-01"),
            year(2018, 800, "2020-02-01", K19),
            year(2019, 1000, "2020-02-01", K19),
            row("2019-03-31", 250, "2019-05-01", start="2019-01-01", form="10-Q"),
            row("2019-12-31", 300, "2020-02-01", start="2019-10-01", accn=K19),  # Q4 in a 10-K
            year(2019, 950, "2021-02-01", K21),
            year(2020, 1200, "2021-02-01", K21),
        ],
        "NetIncomeLoss": [year(2019, 100, "2020-02-01", K19), year(2019, 90, "2021-02-01", K21)],
        "OperatingIncomeLoss": [year(2019, 200, "2020-02-01", K19)],
        "NetCashProvidedByUsedInOperatingActivities": [year(2019, 300, "2020-02-01", K19)],
        "PaymentsToAcquirePropertyPlantAndEquipment": [year(2019, 80, "2020-02-01", K19)],
        "DepreciationDepletionAndAmortization": [year(2019, 50, "2020-02-01", K19)],
        "StockholdersEquity": [
            row("2018-12-31", 400, "2019-02-01"),
            row("2019-12-31", 450, "2020-02-01", accn=K19),
            row("2018-12-31", 400, "2020-02-01", accn=K19),
            row("2020-03-31", 460, "2020-05-01", form="10-Q", accn=Q1),
            row("2020-12-31", 500, "2021-02-01", accn=K21),
        ],
        "LongTermDebt": [row("2019-12-31", 120, "2020-02-01", accn=K19)],
        "CommonStockSharesOutstanding": [row("2019-12-31", 9.0, "2020-02-01", accn=K19)],
    },
    dei={"EntityCommonStockSharesOutstanding": [row("2020-01-20", 10.0, "2020-02-01", accn=K19)]},
)


def test_annual_flows_only_and_tag_switch() -> None:
    view = parse_companyfacts(ACME, "ACME").asof(D("2021-03-01"))
    assert [(y.end.year, y.revenue) for y in view.years] == [
        (2016, 500),
        (2017, 600),
        (2018, 800),
        (2019, 950),
        (2020, 1200),
    ]
    assert all(y.end.month == 12 for y in view.years)  # the 10-Q and the 10-K's Q4 are ignored


def test_tag_switch_keeps_the_original_filing_visible() -> None:
    # FY2017 was first filed under SalesRevenueNet: visible from 2018, not only from the 2019 10-K.
    f = parse_companyfacts(ACME, "ACME")
    fy2017 = f.asof(D("2018-06-01")).latest
    assert fy2017 is not None and (fy2017.end, fy2017.revenue, fy2017.filed) == (
        D("2017-12-31"),
        600,
        D("2018-02-01"),
    )
    assert len([y for y in f.year_versions if y.end == D("2016-12-31")]) == 1  # no-op dropped


def test_point_in_time_restatement() -> None:
    f = parse_companyfacts(ACME, "ACME")
    before = f.asof(D("2020-01-15"))
    assert before.latest is not None and before.latest.end == D("2018-12-31")
    original = f.asof(D("2020-06-01")).latest
    assert original is not None and (original.revenue, original.net_income) == (1000, 100)
    restated = f.asof(D("2021-03-01")).years[-2]
    assert restated.end == D("2019-12-31") and restated.filed == D("2021-02-01")
    assert (restated.revenue, restated.net_income) == (950, 90)
    assert restated.operating_income == 200  # not re-reported: carried forward
    assert restated.capex == 80


def test_fcf_and_ebitda() -> None:
    fy = parse_companyfacts(ACME, "ACME").asof(D("2020-06-01")).latest
    assert fy is not None and fy.fcf == 220 and fy.ebitda == 250
    fy2018 = parse_companyfacts(ACME, "ACME").asof(D("2019-06-01")).latest
    assert fy2018 is not None and fy2018.fcf is None and fy2018.ebitda is None


def test_balance_latest_period_filed_by_the_day() -> None:
    f = parse_companyfacts(ACME, "ACME")
    assert f.asof(D("2019-01-15")).balance is None
    b = f.asof(D("2020-04-01")).balance
    assert b is not None and (b.end, b.equity, b.total_debt) == (D("2019-12-31"), 450, 120)
    assert b.shares == 10.0  # dei cover page, moved from 2020-01-20 to the filing's balance end
    q = f.asof(D("2020-06-01")).balance
    assert q is not None and (q.end, q.equity) == (D("2020-03-31"), 460)
    y = f.asof(D("2021-03-01")).balance
    # FY2020 reports no debt: the last known debt (2019-12-31, filed earlier) fills the gap
    assert y is not None and (y.end, y.equity, y.total_debt) == (D("2020-12-31"), 500, 120)
    assert not any(b.end == D("2020-01-20") for b in f.balance_versions)


def test_shares_fall_back_to_us_gaap() -> None:
    body = companyfacts(
        {
            "StockholdersEquity": [row("2020-12-31", 1, "2021-02-01", accn=K21)],
            "CommonStockSharesOutstanding": [row("2020-12-31", 7.0, "2021-02-01", accn=K21)],
        },
        dei={"EntityCommonStockSharesOutstanding": [row("2021-01-25", 8.0, "2021-02-01", "x")]},
    )
    b = parse_companyfacts(body, "X").asof(D("2021-03-01")).balance
    assert b is not None and b.shares == 7.0  # the dei row's accession matches no balance


@pytest.mark.parametrize(
    ("parts", "debt"),
    [
        ({"LongTermDebt": 100, "LongTermDebtCurrent": 10, "ShortTermBorrowings": 5}, 105),
        ({"LongTermDebt": 100, "DebtCurrent": 15, "CommercialPaper": 2}, 102),
        ({"LongTermDebtNoncurrent": 90, "LongTermDebtCurrent": 10, "CommercialPaper": 3}, 103),
        ({"LongTermDebtNoncurrent": 90}, 90),
        ({"LongTermDebtCurrent": 10, "ShortTermBorrowings": 4}, 14),
        ({"LongTermDebtNoncurrent": 90, "DebtCurrent": 15}, 105),
        ({"LongTermDebtNoncurrent": 90, "DebtCurrent": 15, "LongTermDebtCurrent": 10}, 100),
        ({"LongTermDebtNoncurrent": 90, "DebtCurrent": 15, "ShortTermBorrowings": 5}, 105),
        ({"ShortTermBorrowings": 5}, 5),
        ({}, None),
    ],
)
def test_debt_composition(parts: dict[str, float], debt: float | None) -> None:
    gaap = {c: [row("2020-12-31", v, "2021-02-01", accn=K21)] for c, v in parts.items()}
    gaap["StockholdersEquity"] = [row("2020-12-31", 1, "2021-02-01", accn=K21)]
    b = parse_companyfacts(companyfacts(gaap), "X").asof(D("2021-03-01")).balance
    assert b is not None and b.total_debt == debt


def test_first_tag_wins_within_a_filing_and_malformed_rows_are_skipped() -> None:
    body = companyfacts(
        {
            "Revenues": [year(2020, 110, "2021-02-01")],
            "RevenueFromContractWithCustomerExcludingAssessedTax": [year(2020, 100, "2021-02-01")],
            "NetIncomeLoss": [
                year(2020, "lots", "2021-02-01"),
                year(2020, True, "2021-02-01"),
                {"end": "2020-12-31", "val": 5, "form": "10-K", "start": "2020-01-01"},
                row("2020-13-45", 5, "2021-02-01", start="2020-01-01"),
                "not a row",
                year(2020, 7, "2021-02-01"),
            ],
            "ProfitLoss": {"units": "nope"},
        }
    )
    fy = parse_companyfacts(body, "X").asof(D("2021-03-01")).latest
    assert fy is not None and (fy.revenue, fy.net_income) == (110, 7)


def test_53_week_year_counts_as_annual() -> None:
    body = companyfacts({"Revenues": [row("2021-01-02", 9, "2021-03-01", start="2019-12-29")]})
    fy = parse_companyfacts(body, "X").asof(D("2021-06-01")).latest
    assert fy is not None and fy.revenue == 9


@pytest.mark.parametrize(
    "body", [b"<html>busy</html>", b"[]", b'{"cik": 1}', b'{"facts": []}', b"\xff\xfe"]
)
def test_not_companyfacts_raises(body: bytes) -> None:
    with pytest.raises(ParseError):
        parse_companyfacts(body, "X")


def test_empty_facts_is_fine() -> None:
    f = parse_companyfacts(b'{"cik": "0000000042", "facts": {}}', "X")
    assert (f.cik, f.year_versions, f.balance_versions) == (42, [], [])


# ---------------------------------------------------------------------------- earnings days


def submissions(*filings: tuple[str, str, str, str]) -> bytes:
    """(form, items, filingDate, acceptanceDateTime) rows -> a submissions JSON."""
    keys = ("form", "items", "filingDate", "acceptanceDateTime")
    recent = {k: [f[i] for f in filings] for i, k in enumerate(keys)}
    return json.dumps({"cik": "42", "name": "Acme", "filings": {"recent": recent}}).encode()


SUBS = submissions(
    ("8-K", "2.02,9.01", "2024-02-01", "2024-02-01T21:30:33.000Z"),  # Thu 16:30 New York
    ("8-K", "5.02", "2024-03-01", "2024-03-01T08:00:00.000Z"),  # not earnings
    ("10-Q", "", "2024-05-02", "2024-05-02T18:00:00.000Z"),
    ("8-K", "2.02", "2024-04-25", "2024-04-25T11:00:00.000Z"),  # Thu 07:00 NY (EDT)
    ("8-K/A", "2.02", "2024-04-25", "2024-04-25T13:00:00.000Z"),  # same day: one entry
    ("8-K", "2.02", "2024-07-03", "2024-07-03T18:00:00.000Z"),  # 14:00 NY, after 13:00 close
    ("8-K", "2.02", "2024-08-02", "2024-08-02T20:05:00.000Z"),  # Fri 16:05 NY
    ("4", "", "2024-08-05", "2024-08-05T18:00:00.000Z"),
)


def test_earnings_dates_from_item_202_only() -> None:
    assert parse_earnings_dates(SUBS) == [
        D("2024-02-01"),
        D("2024-04-25"),
        D("2024-07-03"),
        D("2024-08-02"),
    ]


def test_earnings_reaction_days() -> None:
    assert parse_earnings_reaction_days(SUBS) == [
        D("2024-02-02"),
        D("2024-04-25"),
        D("2024-07-05"),  # July 4th closed
        D("2024-08-05"),  # Monday
    ]
    no_time = submissions(("8-K", "2.02", "2024-02-01", ""))
    assert parse_earnings_reaction_days(no_time) == [D("2024-02-02")]  # late, never early


def test_sec_acceptance_times_are_utc() -> None:
    # Apple's release at 16:30 New York shows as 21:30Z in winter and 20:30Z in summer
    from homehub_trading.data.edgar import sec_accepted

    winter = sec_accepted("2026-11-02T21:30:23.000Z")
    summer = sec_accepted("2026-07-30T20:30:28.000Z")
    assert winter is not None and earnings_reaction_day(winter) == D("2026-11-03")
    assert summer is not None and earnings_reaction_day(summer) == D("2026-07-31")
    midday = sec_accepted("2026-07-30T19:00:00.000Z")  # 15:00 New York: same day
    assert midday is not None and earnings_reaction_day(midday) == D("2026-07-30")


def test_earnings_reaction_day_time_zones() -> None:
    assert earnings_reaction_day(datetime(2024, 2, 1, 20, 59, tzinfo=UTC)) == D("2024-02-01")
    assert earnings_reaction_day(datetime(2024, 2, 1, 21, 0, tzinfo=UTC)) == D("2024-02-02")
    assert earnings_reaction_day(datetime(2024, 2, 1, 21, 0)) == D("2024-02-02")  # naive = UTC
    assert earnings_reaction_day(datetime(2024, 2, 3, 12, 0, tzinfo=UTC)) == D("2024-02-05")


def test_submissions_not_json_raises() -> None:
    with pytest.raises(ParseError):
        parse_earnings_dates(b'{"filings": {}}')


# --------------------------------------------------------------------------------- the cache

T0 = datetime(2026, 11, 2, 12, 0)
FACTS_URL = COMPANYFACTS.format(cik=CIK)
SUBS_URL = SUBMISSIONS.format(cik=CIK)


class Now:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> datetime:
        return self.t


def fetcher(tmp_path: Path, contact: str = "ops@example.com") -> tuple[Web, Now, EdgarFundamentals]:
    web, now = Web(), Now()
    web.add(FACTS_URL, ACME)
    web.add(SUBS_URL, SUBS)
    return web, now, EdgarFundamentals(web.client(), contact, tmp_path, now=now)


def hits(web: Web, url: str) -> int:
    return web.urls().count(url)


def test_cache_fresh_then_stale(tmp_path: Path) -> None:
    web, now, edgar = fetcher(tmp_path)
    assert edgar.get("ACME", CIK).asof(D("2021-03-01")).years[-1].revenue == 1200
    assert web.requests[-1].headers["User-Agent"].endswith("ops@example.com")
    assert (tmp_path / "edgar/companyfacts/CIK0000000042.json").read_bytes() == ACME
    now.t = T0 + timedelta(days=6)
    edgar.get("ACME", CIK)
    assert hits(web, FACTS_URL) == 1
    now.t = T0 + timedelta(days=8)
    edgar.get("ACME", CIK)
    assert hits(web, FACTS_URL) == 2
    assert not list((tmp_path / "edgar/companyfacts").glob("*.tmp"))


def test_not_modified_reuses_the_file(tmp_path: Path) -> None:
    web, now, edgar = fetcher(tmp_path)

    def etagged(request: httpx.Request) -> httpx.Response:
        if request.headers.get("If-None-Match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=ACME, headers={"ETag": '"v1"'})

    web.routes[FACTS_URL] = etagged
    edgar.get("ACME", CIK)
    now.t = T0 + timedelta(days=8)
    assert edgar.get("ACME", CIK).asof(D("2021-03-01")).years[-1].revenue == 1200
    now.t = T0 + timedelta(days=9)
    edgar.get("ACME", CIK)  # the 304 refreshed the age
    assert hits(web, FACTS_URL) == 2


def test_fetch_failure_falls_back_to_cache(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    web, now, edgar = fetcher(tmp_path)
    edgar.get("ACME", CIK)
    now.t = T0 + timedelta(days=8)
    web.add(FACTS_URL, b"", status=503)
    with caplog.at_level(logging.WARNING):
        assert edgar.get("ACME", CIK).asof(D("2021-03-01")).years[-1].revenue == 1200
    assert "cached copy" in caplog.text
    web.add(FACTS_URL, b"<html>maintenance</html>")  # a 200 that is not JSON: cache kept
    edgar.get("ACME", CIK)
    assert (tmp_path / "edgar/companyfacts/CIK0000000042.json").read_bytes() == ACME


def test_fetch_failure_without_cache_raises(tmp_path: Path) -> None:
    web, _, edgar = fetcher(tmp_path)
    web.add(FACTS_URL, b"", status=404)
    with pytest.raises(FetchError):
        edgar.get("ACME", CIK)
    web.add(FACTS_URL, b"<html></html>")
    with pytest.raises(ParseError):
        edgar.get("ACME", CIK)


def test_earnings_days_cached(tmp_path: Path) -> None:
    web, _, edgar = fetcher(tmp_path)
    assert edgar.earnings_days("ACME", CIK)[0] == D("2024-02-02")
    edgar.earnings_days("ACME", CIK)
    assert hits(web, SUBS_URL) == 1
    assert (tmp_path / "edgar/submissions/CIK0000000042.json").exists()


@pytest.mark.parametrize("contact", ["", "not an e-mail"])
def test_missing_contact_makes_no_request(tmp_path: Path, contact: str) -> None:
    web, _, edgar = fetcher(tmp_path, contact)
    with pytest.raises(MissingContact):
        edgar.get("ACME", CIK)
    with pytest.raises(MissingContact):
        edgar.earnings_days("ACME", CIK)
    assert web.requests == []


def test_debt_tags_of_other_filers_and_current_only_quarters() -> None:
    k25, q25 = "0000-25-k", "0000-25-q"
    body = companyfacts(
        {
            # Oracle-style: notes payable in the 10-K, only the current part in the next 10-Q
            "LongTermNotesPayable": [row("2025-05-31", 120.0, "2025-06-20", accn=k25)],
            "NotesPayableCurrent": [
                row("2025-05-31", 7.0, "2025-06-20", accn=k25),
                row("2025-08-31", 8.0, "2025-09-10", form="10-Q", accn=q25),
            ],
            "StockholdersEquity": [
                row("2025-05-31", 20.0, "2025-06-20", accn=k25),
                row("2025-08-31", 21.0, "2025-09-10", form="10-Q", accn=q25),
            ],
        }
    )
    f = parse_companyfacts(body, "ORCL")
    june = f.asof(D("2025-07-01")).balance
    sept = f.asof(D("2025-09-15")).balance
    assert june is not None and june.total_debt == 127.0
    assert sept is not None and (sept.end, sept.total_debt) == (D("2025-08-31"), 128.0)
    ko = companyfacts(
        {
            "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities": [
                row("2025-12-31", 41.5, "2026-02-20", accn=k25)
            ],
            "CommercialPaper": [row("2025-12-31", 0.5, "2026-02-20", accn=k25)],
        }
    )
    b = parse_companyfacts(ko, "KO").asof(D("2026-03-01")).balance
    assert b is not None and b.total_debt == 42.0


def test_ebit_falls_back_to_pretax_income_plus_interest() -> None:
    k = "0000-21-k"
    body = companyfacts(
        {
            "Revenues": [year(2020, 500.0, "2021-02-01", accn=k)],
            PRETAX[0]: [year(2020, 90.0, "2021-02-01", accn=k)],
            "InterestExpense": [year(2020, 10.0, "2021-02-01", accn=k)],
        }
    )
    fy = parse_companyfacts(body, "X").asof(D("2021-03-01")).latest
    assert fy is not None and fy.operating_income == 100.0


def test_a_later_refiling_of_the_year_end_does_not_hide_it_from_the_quarters_between() -> None:
    # The 10-K reports long-term and current notes; the 10-Qs only the current part. Next
    # year's 10-K re-reports the old year end: the quarters in between must still get the
    # long-term part of the 10-K that was known when they were filed.
    body = companyfacts(
        {
            "LongTermNotesPayable": [
                row("2024-05-31", 760, "2024-06-20"),
                row("2024-05-31", 760, "2025-06-18"),  # comparative in the next 10-K
                row("2025-05-31", 850, "2025-06-18"),
            ],
            "NotesPayableCurrent": [
                row("2024-05-31", 106, "2024-06-20"),
                row("2024-05-31", 106, "2025-06-18"),
                row("2024-08-31", 92, "2024-09-10", form="10-Q"),
                row("2024-11-30", 82, "2024-12-10", form="10-Q"),
                row("2025-05-31", 70, "2025-06-18"),
                row("2025-08-31", 91, "2025-09-10", form="10-Q"),
            ],
            "StockholdersEquity": [
                row("2024-08-31", 100, "2024-09-10", form="10-Q"),
                row("2024-08-31", 100, "2025-09-10", form="10-Q"),  # the roll-forward a year on
            ],
        }
    )
    f = parse_companyfacts(body, "NOTE")
    debt = {b.end.isoformat(): b.total_debt for b in f.asof(D("2026-01-01")).balances}
    assert debt == {
        "2024-05-31": 866,
        "2024-08-31": 852,  # 760 carried + 92, not 92 alone
        "2024-11-30": 842,
        "2025-05-31": 920,
        "2025-08-31": 941,  # the newer year end's long-term part
    }
    # point in time: the August 2024 quarter never sees the 2025 year end's notes
    assert f.asof(D("2024-10-01")).balance.total_debt == 852  # type: ignore[union-attr]
