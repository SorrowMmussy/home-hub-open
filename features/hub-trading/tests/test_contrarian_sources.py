"""Sleeve D's company sources: filings, GDELT, provider news.

All companies, filings and articles are made up; no test touches the network.
"""

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_trading.config import TradingConfig
from homehub_trading.contrarian import sources as cs
from homehub_trading.contrarian.sources import (
    HOST_INTERVALS,
    ITEMS,
    RATE_LIMITED,
    CompanyBatch,
    CompanyFilings,
    CompanyGdelt,
    CompanyNews,
    SpiderState,
    Target,
    company_sources,
    gdelt_query,
    parse_filings,
    query_names,
    rotation,
    slot_number,
    slot_start,
    spider_state,
)
from homehub_trading.http import FetchError, PoliteClient
from homehub_trading.models import CrawlEvent
from homehub_trading.parsers import ParseError
from homehub_trading.sources import all_sources
from homehub_trading.sources.base import SourceSkipped
from homehub_trading.sources.gdelt import HOST_INTERVAL
from tests.dfakes import CONTACT, PathWeb
from tests.helpers import FakeClock

NOW = datetime(2026, 11, 21, 12, 0)
SEC_UA = f"HomeHub-Spider/0.1 {CONTACT}"
NORTHWIND = Target(1, "NWTL", "Northwind Tools", cik=1234567, exchange="Nasdaq")
BRIGHT = Target(2, "BRWL", "Brightwheel", cik=7654321, exchange="NYSE")
CEDAR = Target(3, "CDRM", "Cedar Mills", cik=5550001, exchange="NYSE")
GDELT_PATH = "api.gdeltproject.org/api/v2/doc/doc"
KEY = "sk-test-0123456789abcdef"


def idle() -> SpiderState:
    return SpiderState(running=False, last_gdelt_request=None)


def sec_path(target: Target) -> str:
    return f"data.sec.gov/submissions/CIK{target.cik:010d}.json"


def row(
    form: str,
    accession: str,
    accepted: str,
    document: str = "doc.htm",
    items: str = "",
    report: str = "",
) -> dict[str, str]:
    return {
        "form": form,
        "accessionNumber": accession,
        "acceptanceDateTime": accepted,
        "filingDate": accepted[:10],
        "primaryDocument": document,
        "items": items,
        "reportDate": report,
    }


def submissions(name: str, rows: Sequence[dict[str, str]]) -> bytes:
    columns = (
        "form",
        "accessionNumber",
        "acceptanceDateTime",
        "filingDate",
        "primaryDocument",
        "items",
        "reportDate",
    )
    recent = {c: [r[c] for r in rows] for c in columns}
    return json.dumps({"cik": "1", "name": name, "filings": {"recent": recent}}).encode()


def acc(n: int) -> str:
    return f"0001234567-26-{n:06d}"


# One week of Northwind's filings, newest first as the SEC lists them.
NORTHWIND_ROWS = [
    row("4", acc(212), "2026-11-20T23:10:00.000Z", "xslF345X05/form4-3.xml"),
    row("4", acc(211), "2026-11-20T22:40:00.000Z", "xslF345X05/form4-2.xml"),
    row("8-K", acc(210), "2026-11-20T21:30:00.000Z", "nwtl-8k.htm", "5.02,9.01"),
    row("SC 13D", acc(209), "2026-11-20T15:00:00.000Z", "sc13d.htm"),
    row("4/A", acc(208), "2026-11-19T21:45:00.000Z", "xslF345X05/form4-1.xml"),
    row("424B5", acc(207), "2026-11-19T12:00:00.000Z", "prosupp.htm"),
    row("S-3", acc(206), "2026-11-18T12:00:00.000Z", "s3.htm"),
    row("NT 10-K", acc(205), "2026-11-17T12:00:00.000Z", "nt10k.htm"),
    row("144", acc(204), "2026-11-17T11:00:00.000Z", "primary_doc.xml"),
    row("10-K", acc(203), "2026-11-16T12:00:00.000Z", "nwtl-10k.htm", report="2026-08-31"),
    row("10-Q", acc(202), "2026-11-15T12:00:00.000Z", "nwtl-10q.htm", report="2026-09-30"),
    row("8-K", acc(150), "2026-11-10T12:00:00.000Z", "old-8k.htm", "2.02,9.01"),  # too old
    row("4", acc(149), "2026-11-09T12:00:00.000Z", "xslF345X05/form4-0.xml"),  # too old
]
NORTHWIND_JSON = submissions("Northwind Tools, Inc.", NORTHWIND_ROWS)


def sec_requests(web: PathWeb) -> list[httpx.Request]:
    hosts = ("data.sec.gov", "www.sec.gov")
    return [r for r in web.requests if r.url.host in hosts and r.url.path != "/robots.txt"]


def robots_requests(web: PathWeb) -> list[str]:
    return [r.url.host for r in web.requests if r.url.path == "/robots.txt"]


def sleeps(client: PoliteClient) -> list[float]:
    assert isinstance(client.clock, FakeClock)
    return client.clock.sleeps


# ---------------------------------------------------------------------------- filings


def test_filings_give_one_story_per_filing_that_matters_ac39() -> None:
    web = PathWeb()
    web.add(sec_path(NORTHWIND), NORTHWIND_JSON)
    batch = CompanyFilings([NORTHWIND], contact=CONTACT).fetch(web.client(), NOW)
    assert isinstance(batch, CompanyBatch)
    assert [s.draft.title for s in batch.stories] == [
        "Northwind Tools, Inc. (NWTL) 8-K: officer or director change",
        "Northwind Tools, Inc. (NWTL) SC 13D: activist stake reported",
        "Northwind Tools, Inc. (NWTL) 424B5: offering prospectus filed",
        "Northwind Tools, Inc. (NWTL) S-3: securities offering registered",
        "Northwind Tools, Inc. (NWTL) NT 10-K: late filing notice",
        "Northwind Tools, Inc. (NWTL) 10-K for the period to 31 Aug 2026",
        "Northwind Tools, Inc. (NWTL) 10-Q for the period to 30 Sep 2026",
        "Northwind Tools, Inc. (NWTL): insider Form 4 filings on 2026-11-20",
        "Northwind Tools, Inc. (NWTL): insider Form 4 filings on 2026-11-19",
    ]  # the old 8-K, the old Form 4 and form 144 are left out; two Form 4s a day are one story
    assert [s.form for s in batch.stories] == [
        "8-K",
        "SC 13D",
        "424B5",
        "S-3",
        "NT 10-K",
        "10-K",
        "10-Q",
        "4",
        "4",
    ]
    assert {s.origin for s in batch.stories} == {"filing"}
    assert {s.company_ids for s in batch.stories} == {(1,)}
    assert batch.news == [s.draft for s in batch.stories]  # a generic consumer still works
    assert (batch.not_modified, batch.errors, batch.note) == (False, {}, "")

    current = batch.stories[0]
    assert current.items == ("5.02", "9.01")
    assert current.draft.summary == "Items 5.02, 9.01"
    assert current.accession == current.draft.external_id == acc(210)
    assert current.draft.url == (
        "https://www.sec.gov/Archives/edgar/data/1234567/000123456726000210/nwtl-8k.htm"
    )
    assert current.draft.published_at == datetime(2026, 11, 20, 21, 30)
    assert list(current.draft.tickers) == ["NWTL"]
    assert all(s.draft.summary == "" and s.items == () for s in batch.stories[1:])
    assert [s.accession for s in batch.stories[1:7]] == [
        acc(n) for n in (209, 207, 206, 205, 203, 202)
    ]

    insider = batch.stories[7]
    assert insider.draft.external_id == "form4-1234567-2026-11-20"
    assert insider.draft.url == "https://www.sec.gov/edgar/browse/?CIK=1234567&owner=only"
    assert insider.draft.published_at == datetime(2026, 11, 20, 22, 40)  # the first of that day
    assert (insider.accession, insider.draft.default_category) == ("", "insider")


def test_no_story_and_no_request_points_under_cgi_bin_ac45() -> None:
    web = PathWeb()
    web.add(sec_path(NORTHWIND), NORTHWIND_JSON)
    batch = CompanyFilings([NORTHWIND], contact=CONTACT).fetch(web.client(), NOW)
    assert len(batch.stories) == 9
    assert not [s.draft.url for s in batch.stories if "/cgi-bin/" in s.draft.url]
    assert not [str(r.url) for r in web.requests if "/cgi-bin/" in str(r.url)]
    assert all(s.draft.url.startswith("https://www.sec.gov/") for s in batch.stories)


def test_every_sec_request_carries_the_contact_and_is_one_per_company_ac45() -> None:
    web = PathWeb()
    for target in (NORTHWIND, BRIGHT, CEDAR):
        web.add(sec_path(target), submissions(target.name, []))
    no_cik = Target(4, "NOCK", "No Cik Corp")
    source = CompanyFilings([CEDAR, NORTHWIND, no_cik, BRIGHT], contact=CONTACT)
    batch = source.fetch(web.client(), NOW)
    asked = sec_requests(web)
    assert [r.url.path for r in asked] == [
        "/submissions/CIK0001234567.json",
        "/submissions/CIK0007654321.json",
        "/submissions/CIK0005550001.json",
    ]  # one request a company with a CIK, in id order
    assert all(r.headers["User-Agent"] == SEC_UA for r in asked)
    assert robots_requests(web) == ["data.sec.gov"]  # robots.txt once per host
    assert batch.requests == 4 and batch.stories == []
    assert CONTACT not in repr(source)


@pytest.mark.parametrize("contact", ["", "   ", "not an address"])
def test_without_the_sec_contact_no_request_is_made(contact: str) -> None:
    web = PathWeb()
    web.add(sec_path(NORTHWIND), NORTHWIND_JSON)
    with pytest.raises(SourceSkipped, match="SEC contact not set: no filings"):
        CompanyFilings([NORTHWIND], contact=contact).fetch(web.client(), NOW)
    assert web.requests == []


def test_an_unchanged_file_answers_304_and_gives_no_stories() -> None:
    def conditional(request: httpx.Request) -> httpx.Response:
        if request.headers.get("If-None-Match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=NORTHWIND_JSON, headers={"ETag": '"v1"'})

    web = PathWeb()
    web.add(sec_path(NORTHWIND), conditional)
    client = web.client()
    source = CompanyFilings([NORTHWIND], contact=CONTACT)
    first = source.fetch(client, NOW)
    assert (len(first.stories), first.not_modified) == (9, False)
    again = source.fetch(client, NOW + timedelta(minutes=30))
    assert (again.stories, again.news, again.not_modified) == ([], [], True)
    assert again.requests == 1  # robots.txt is remembered
    assert sec_requests(web)[1].headers["User-Agent"] == SEC_UA


def test_one_failing_company_does_not_stop_the_next() -> None:
    web = PathWeb()  # Northwind: 404 (no route)
    web.add(sec_path(BRIGHT), "<html>maintenance</html>")
    web.add(
        sec_path(CEDAR), submissions("Cedar Mills Co", [row("6-K", acc(1), "2026-11-20T10:00:00Z")])
    )
    batch = CompanyFilings([NORTHWIND, BRIGHT, CEDAR], contact=CONTACT).fetch(web.client(), NOW)
    assert [s.draft.title for s in batch.stories] == [
        "Cedar Mills Co (CDRM) 6-K: report of a foreign issuer"
    ]
    assert batch.stories[0].company_ids == (3,)
    assert batch.errors == {
        1: "HTTP 404 from data.sec.gov",
        2: "EDGAR answered unexpected JSON for BRWL",
    }
    assert len(sec_requests(web)) == 3 and batch.not_modified is False
    assert CONTACT not in json.dumps(batch.errors)


def test_when_every_company_fails_the_source_fails() -> None:
    web = PathWeb()
    web.add(sec_path(BRIGHT), "[]")
    with pytest.raises(ParseError, match="unexpected JSON for BRWL"):
        CompanyFilings([NORTHWIND, BRIGHT], contact=CONTACT).fetch(web.client(), NOW)
    with pytest.raises(FetchError, match="HTTP 404"):
        CompanyFilings([NORTHWIND], contact=CONTACT).fetch(web.client(), NOW)
    empty = CompanyFilings([], contact=CONTACT).fetch(web.client(), NOW)
    assert (empty.stories, empty.requests, empty.not_modified) == ([], 0, False)


@pytest.mark.parametrize(
    ("form", "items", "report", "title", "kept_form"),
    [
        ("8-K", "2.02,9.01", "", "8-K: results of operations", "8-K"),
        ("8-K/A", "1.01, 2.03", "", "8-K/A: material agreement, new debt or obligation", "8-K/A"),
        ("8-K", "9.01", "", "8-K: financial statements and exhibits", "8-K"),
        ("8-K", "", "", "8-K: filing", "8-K"),
        ("8-K", "<b>x</b>,7.77", "", "8-K: filing", "8-K"),
        ("10-K", "", "", "10-K: annual report", "10-K"),
        ("10-Q/A", "", "2026-06-30", "10-Q/A for the period to 30 Jun 2026", "10-Q/A"),
        ("20-F", "", "2025-12-31", "20-F for the period to 31 Dec 2025", "20-F"),
        ("40-F", "", "not a date", "40-F: annual report of a Canadian issuer", "40-F"),
        ("6-K/A", "", "2026-11-01", "6-K/A: report of a foreign issuer", "6-K/A"),
        ("NT 10-Q", "", "", "NT 10-Q: late filing notice", "NT 10-Q"),
        ("NT 10-K/A", "", "", "NT 10-K/A: late filing notice", "NT 10-K/A"),
        ("NT 10-Q/A", "", "", "NT 10-Q/A: late filing notice", "NT 10-Q/A"),
        ("S-3MEF", "", "", "S-3MEF: securities offering registered", "S-3MEF"),
        ("S-3ASR", "", "", "S-3ASR: securities offering registered", "S-3ASR"),
        ("S-3/A", "", "", "S-3/A: securities offering registered", "S-3/A"),
        ("424B2", "", "", "424B2: offering prospectus filed", "424B2"),
        ("SC 13D/A", "", "", "SC 13D/A: activist stake updated", "SC 13D/A"),
        ("SCHEDULE 13D", "", "", "SC 13D: activist stake reported", "SC 13D"),
        ("SCHEDULE 13D/A", "", "", "SC 13D/A: activist stake updated", "SC 13D/A"),
    ],
)
def test_filing_titles_are_written_by_rule(
    form: str, items: str, report: str, title: str, kept_form: str
) -> None:
    body = submissions(
        "Brightwheel Corp", [row(form, acc(7), "2026-11-20T10:00:00Z", items=items, report=report)]
    )
    (story,) = parse_filings(body, BRIGHT, NOW - timedelta(days=7))
    assert story.draft.title == f"Brightwheel Corp (BRWL) {title}"
    assert story.form == kept_form
    assert "earnings" in story.draft.tags if "2.02" in items else "earnings" not in story.draft.tags


def test_forms_that_are_not_news_to_a_holder_are_left_out() -> None:
    forms = ["144", "3", "5", "SC 13G", "SC 13G/A", "DEF 14A", "S-8", "10-KT", "NT 20-F", "CORRESP"]
    forms += ["S-3D", "S-3DPOS", "S-3D/A"]  # a dividend reinvestment plan is not an offering
    rows = [row(f, acc(i), "2026-11-20T10:00:00Z") for i, f in enumerate(forms)]
    assert (
        parse_filings(submissions("Brightwheel Corp", rows), BRIGHT, NOW - timedelta(days=7)) == []
    )


def test_the_item_map_names_every_8k_item() -> None:
    sections = {1: 5, 2: 6, 3: 3, 4: 2, 5: 8, 6: 6, 7: 1, 8: 1, 9: 1}
    expected = {f"{s}.{n:02d}" for s, count in sections.items() for n in range(1, count + 1)}
    assert set(ITEMS) == expected
    assert all(words and words == words.strip() for words in ITEMS.values())
    assert ITEMS["5.02"] == "officer or director change"


def test_filings_parser_survives_odd_rows() -> None:
    recent: dict[str, Any] = {
        "form": ["8-K", "8-K", "10-Q", "4", "8-K", None, "10-K"],
        "accessionNumber": ["../../etc", acc(2), acc(3), acc(4), acc(5), acc(6)],  # one short
        "acceptanceDateTime": ["2026-11-20T10:00:00Z", "2026-11-20T09:00:00Z", "", None, "junk"],
        "filingDate": ["2026-11-20", "2026-11-20", "2026-11-19", "2026-11-18", "junk"],
        "primaryDocument": ["a.htm", "../../cgi-bin/x?y=1", "q.htm", "f4.xml", "b.htm"],
        "items": "not a list",
    }
    body = json.dumps({"name": "  Cedar\n Mills  ", "filings": {"recent": recent}}).encode()
    stories = parse_filings(body, CEDAR, NOW - timedelta(days=7))
    assert [(s.form, s.accession, s.draft.url, s.draft.published_at) for s in stories] == [
        (  # a primary document that is not a plain file name: link to the filing's folder
            "8-K",
            acc(2),
            "https://www.sec.gov/Archives/edgar/data/5550001/000123456726000002/",
            datetime(2026, 11, 20, 9, 0),
        ),
        (  # no acceptance time: the filing day
            "10-Q",
            acc(3),
            "https://www.sec.gov/Archives/edgar/data/5550001/000123456726000003/q.htm",
            datetime(2026, 11, 19),
        ),
        (
            "4",
            "",
            "https://www.sec.gov/edgar/browse/?CIK=5550001&owner=only",
            datetime(2026, 11, 18),
        ),
    ]
    assert stories[0].draft.title == "Cedar Mills (CDRM) 8-K: filing"
    nameless = json.dumps({"filings": {"recent": {"form": ["4"], "filingDate": ["2026-11-20"]}}})
    (story,) = parse_filings(nameless.encode(), CEDAR, NOW - timedelta(days=7))
    assert story.draft.title == "Cedar Mills (CDRM): insider Form 4 filings on 2026-11-20"
    for bad in (
        b"",
        b"null",
        b"[1]",
        b'{"filings": {"recent": {"form": "8-K"}}}',
        b'{"filings": 3}',
    ):
        with pytest.raises(ParseError):
            parse_filings(bad, CEDAR, NOW)


# ------------------------------------------------------------------------------ gdelt


def targets(n: int) -> list[Target]:
    return [Target(i, f"T{i:03d}", f"Company {i:03d}") for i in range(1, n + 1)]


def slot_time(k: int) -> datetime:
    """The start of a 15-minute slot; slot 0 is one where 60 companies begin at the first group
    (its number since 1970 is a multiple of 5)."""
    return datetime(2026, 11, 21, 0, 30) + k * timedelta(minutes=15)


def test_the_rotation_covers_60_companies_within_75_minutes_ac44() -> None:
    sixty = targets(60)
    everyone = {t.id for t in sixty}
    for k in range(40):
        groups = rotation(sixty, slot_time(k))
        assert len(groups) == 3 and all(len(g) == 4 for g in groups)  # 3 queries, 4 names each
        window = [rotation(sixty, slot_time(k + j)) for j in range(5)]  # 5 slots = 75 minutes
        seen = [t.id for groups in window for g in groups for t in g]
        assert set(seen) == everyone and len(seen) == 60  # each company exactly once


def test_the_rotation_is_a_pure_function_of_the_slot_and_the_list() -> None:
    sixty = targets(60)
    at = slot_time(7)
    shuffled = sixty[30:] + sixty[:30][::-1]
    first = rotation(sixty, at)
    assert rotation(sixty, at) == first == rotation(shuffled, at)
    assert rotation(sixty, at + timedelta(minutes=14, seconds=59)) == first  # the same slot
    assert rotation(sixty, at + timedelta(minutes=15)) != first  # the next one
    assert rotation(sixty, at.replace(tzinfo=UTC)) == first
    assert first[0][0].id % 4 == 1 and [t.id for t in first[0]] == sorted(t.id for t in first[0])


@pytest.mark.parametrize(("n", "sizes"), [(0, []), (1, [1]), (5, [4, 1]), (12, [4, 4, 4])])
def test_a_short_list_is_asked_once_every_slot(n: int, sizes: list[int]) -> None:
    for k in range(6):
        groups = rotation(targets(n), slot_time(k))
        assert [len(g) for g in groups] == sizes
        assert [t.id for g in groups for t in g] == list(range(1, n + 1))


def test_the_rotation_with_61_companies_wraps_and_still_covers_everyone() -> None:
    many = targets(61)  # 16 groups, the last with one company
    for k in range(40):
        groups = rotation(many, slot_time(k))
        assert len(groups) == 3 and all(1 <= len(g) <= 4 for g in groups)
        ids = [t.id for g in groups for t in g]
        assert len(ids) == len(set(ids))
        window = {t.id for j in range(6) for g in rotation(many, slot_time(k + j)) for t in g}
        assert window == set(range(1, 62))  # 6 slots = 90 minutes
    last, first, second = rotation(many, slot_time(3))  # the 16th group, then it wraps
    assert (last, first, second) == (many[60:], many[:4], many[4:8])
    with pytest.raises(ValueError, match="positive"):
        rotation(many, NOW, per_query=0)


def test_the_query_quotes_the_names_and_ors_them_in_brackets() -> None:
    assert gdelt_query(["Northwind Tools", "Brightwheel", "Cedar Mills", "Dune & Sons"]) == (
        '("Northwind Tools" OR "Brightwheel" OR "Cedar Mills" OR "Dune & Sons") sourcelang:english'
    )
    assert gdelt_query(["Northwind Tools"]) == '"Northwind Tools" sourcelang:english'
    group = [
        NORTHWIND,
        Target(5, "QT", 'Say "Cheese" Foods'),  # a double quote would break out of the phrase
        Target(6, "AB", "AB"),  # too short for a GDELT phrase
        Target(7, "SP", "  Spaced \n Out  "),
    ]
    assert query_names(group) == [(1, "Northwind Tools"), (7, "Spaced Out")]


def articles(*pairs: tuple[str, str]) -> str:
    rows = [
        {"url": url, "title": title, "seendate": "20261121T113000Z", "domain": "news.example"}
        for url, title in pairs
    ]
    return json.dumps({"articles": rows})


def gdelt_web(answer: Callable[[int, httpx.Request], httpx.Response]) -> PathWeb:
    """A fake GDELT: ``answer`` gets the number of the query (1, 2, ...) and the request."""
    web = PathWeb()
    count = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return answer(count, request)

    web.add(GDELT_PATH, handle)
    return web


def ok(n: int, request: httpx.Request) -> httpx.Response:
    story = (f"https://news.example/story-{n}", f"Story {n} about a tracked company")
    return httpx.Response(200, content=articles(story))


def test_gdelt_asks_three_queries_of_four_names_with_a_two_hour_window_ac44() -> None:
    web = gdelt_web(ok)
    client = web.client(host_intervals=HOST_INTERVALS)
    named = [NORTHWIND, BRIGHT, CEDAR, *[Target(i, f"S{i}", f"Firm {i}") for i in range(4, 61)]]
    batch = CompanyGdelt(named, idle).fetch(client, slot_time(0))
    asked = [r for r in web.requests if r.url.path != "/robots.txt"]
    assert len(asked) == 3 and batch.requests == 4  # 3 queries and robots.txt
    assert {r.url.params["timespan"] for r in asked} == {"2h"}
    assert {(r.url.params["mode"], r.url.params["format"]) for r in asked} == {("artlist", "json")}
    assert asked[0].url.params["query"] == (
        '("Northwind Tools" OR "Brightwheel" OR "Cedar Mills" OR "Firm 4") sourcelang:english'
    )
    assert [s.company_ids for s in batch.stories] == [(1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12)]
    assert {s.origin for s in batch.stories} == {"gdelt"}
    assert batch.stories[0].draft.url == "https://news.example/story-1"
    assert batch.stories[0].draft.published_at == datetime(2026, 11, 21, 11, 30)
    assert batch.news == [s.draft for s in batch.stories] and batch.note == ""
    assert sleeps(client) == [6.0, 6.0, 6.0]  # one request every 6 s (robots.txt is one too)
    assert not [h for h in web.requests if "If-None-Match" in h.headers]


def test_a_late_run_asks_the_groups_of_the_slot_it_is_told_ac44() -> None:
    sixty = targets(60)
    k = slot_number(slot_time(4))
    assert slot_start(k) == slot_time(4) and slot_number(slot_time(4) + timedelta(minutes=14)) == k
    assert rotation(sixty, slot_start(k)) == rotation(sixty, slot_time(4))
    web = gdelt_web(ok)
    late = CompanyGdelt(sixty, idle, ask_slot=k - 1)  # slot k - 1 is still pending
    batch = late.fetch(
        web.client(host_intervals=HOST_INTERVALS), slot_time(4) + timedelta(minutes=5)
    )
    expected = [tuple(t.id for t in g) for g in rotation(sixty, slot_time(3))]
    assert [s.company_ids for s in batch.stories] == expected


def test_gdelt_leaves_unusable_names_out_and_drops_links_that_are_not_web_addresses() -> None:
    def answer(n: int, request: httpx.Request) -> httpx.Response:
        body = articles(("javascript:alert(1)", "Not a link"), ("https://news.example/a", "Kept"))
        return httpx.Response(200, content=body)

    web = gdelt_web(answer)
    odd = [NORTHWIND, Target(2, "AB", "AB"), Target(3, "QT", 'The "Q" Co')]
    batch = CompanyGdelt(odd, idle).fetch(web.client(), NOW)
    (request,) = [r for r in web.requests if r.url.path != "/robots.txt"]
    assert request.url.params["query"] == '"Northwind Tools" sourcelang:english'
    assert [(s.draft.title, s.company_ids) for s in batch.stories] == [("Kept", (1,))]
    nothing = PathWeb()
    empty = CompanyGdelt([Target(2, "AB", "AB")], idle).fetch(nothing.client(), NOW)
    assert (empty.stories, empty.requests, nothing.requests) == ([], 0, [])


@pytest.mark.parametrize(
    ("state", "message"),
    [
        (SpiderState(True, None), "the spider is running: company queries wait"),
        (SpiderState(True, NOW - timedelta(hours=1)), "the spider is running"),
        (SpiderState(False, NOW - timedelta(seconds=29)), "asked GDELT less than 30 s ago"),
        (SpiderState(False, NOW), "asked GDELT less than 30 s ago"),
        (SpiderState(False, NOW + timedelta(seconds=5)), "asked GDELT less than 30 s ago"),
    ],
)
def test_gdelt_makes_no_request_while_the_spider_is_busy_ac44(
    state: SpiderState, message: str
) -> None:
    web = gdelt_web(ok)
    with pytest.raises(SourceSkipped, match=message):
        CompanyGdelt(targets(8), lambda: state).fetch(web.client(), NOW)
    assert web.requests == []


@pytest.mark.parametrize("seconds", [30, 31, 3600])
def test_gdelt_asks_again_once_the_spider_has_been_quiet_for_30_s(seconds: int) -> None:
    web = gdelt_web(ok)
    state = SpiderState(False, NOW - timedelta(seconds=seconds))
    batch = CompanyGdelt(targets(3), lambda: state).fetch(web.client(), NOW)
    assert web.paths("api.gdeltproject.org") == ["/api/v2/doc/doc"]
    assert len(batch.stories) == 1


def test_a_429_ends_the_runs_queries_and_keeps_what_was_fetched_ac44() -> None:
    def answer(n: int, request: httpx.Request) -> httpx.Response:
        if n == 2:
            return httpx.Response(
                429, content=b"Please limit requests", headers={"Retry-After": "9"}
            )
        return ok(n, request)

    web = gdelt_web(answer)
    client = web.client()
    assert client.retries == 2
    batch = CompanyGdelt(targets(60), idle).fetch(client, slot_time(0))
    assert len(web.paths("api.gdeltproject.org")) == 2  # the 429 is not retried, query 3 not asked
    assert [(s.draft.title, s.company_ids) for s in batch.stories] == [
        ("Story 1 about a tracked company", (1, 2, 3, 4))
    ]
    assert batch.note == RATE_LIMITED == "rate limited (429): company queries ended for this run"
    assert client.retries == 2  # the client is handed back as it came
    # robots.txt, query 1, query 2: the host interval only, no backoff, no Retry-After wait
    assert sleeps(client) == [1.0, 1.0]


def test_a_429_on_the_first_query_gives_an_empty_batch_not_a_failure() -> None:
    web = gdelt_web(lambda n, request: httpx.Response(429))
    batch = CompanyGdelt(targets(60), idle).fetch(web.client(), slot_time(0))
    assert (batch.stories, batch.note) == ([], RATE_LIMITED)
    assert len(web.paths("api.gdeltproject.org")) == 1


def test_another_error_on_one_query_is_noted_and_the_next_is_asked() -> None:
    def answer(n: int, request: httpx.Request) -> httpx.Response:
        if n == 1:
            return httpx.Response(503)
        if n == 2:
            return httpx.Response(200, content=b"Your query was too long.")
        return ok(n, request)

    web = gdelt_web(answer)
    client = web.client()
    batch = CompanyGdelt(targets(60), idle).fetch(client, slot_time(0))
    assert len(web.paths("api.gdeltproject.org")) == 3
    assert [s.company_ids for s in batch.stories] == [(9, 10, 11, 12)]
    assert batch.note == (
        "query 1: HTTP 503 from api.gdeltproject.org; "
        "query 2: GDELT did not answer JSON: Your query was too long."
    )
    assert client.retries == 2

    def boom(n: int, request: httpx.Request) -> httpx.Response:
        raise RuntimeError("not a fetch error")

    broken = gdelt_web(boom).client()
    with pytest.raises(RuntimeError):
        CompanyGdelt(targets(4), idle).fetch(broken, NOW)
    assert broken.retries == 2  # restored even when the fetch blows up


def test_gdelt_stops_when_the_spider_starts_in_the_middle_of_a_run() -> None:
    web = gdelt_web(ok)
    states = [SpiderState(False, None), SpiderState(False, None), SpiderState(True, None)]
    batch = CompanyGdelt(targets(60), lambda: states.pop(0)).fetch(web.client(), slot_time(0))
    assert len(web.paths("api.gdeltproject.org")) == 2
    assert len(batch.stories) == 2 and batch.note == "the spider is running: company queries wait"


def event(run: str, kind: str, at: datetime, host: str | None = None) -> CrawlEvent:
    return CrawlEvent(run_id=run, ts=at, kind=kind, source="gdelt" if host else "", host=host)


def ago(seconds: int) -> datetime:
    return NOW - timedelta(seconds=seconds)


def test_spider_state_reads_the_spiders_run_log(session: Session) -> None:
    assert spider_state(session, NOW) == SpiderState(False, None)  # the spider never ran
    session.add_all(
        [
            event("run-a", "run-start", ago(900)),
            event("run-a", "request", ago(880), "api.gdeltproject.org"),
            event("run-a", "request", ago(870), "feeds.example.org"),
            event("run-a", "run-end", ago(860)),
            event("run-b", "run-start", ago(60)),
            event("run-b", "request", ago(20), "feeds.example.org"),
        ]
    )
    session.commit()
    assert spider_state(session, NOW) == SpiderState(True, ago(880))  # run-b has no end yet
    session.add(event("run-b", "request", ago(12), "api.gdeltproject.org"))
    session.add(event("run-b", "run-end", ago(5)))
    session.commit()
    assert spider_state(session, NOW) == SpiderState(False, ago(12))
    later = NOW + timedelta(hours=1)
    session.add(event("run-c", "run-start", NOW))  # a run that died: no end, silent for an hour
    session.commit()
    assert spider_state(session, NOW) == SpiderState(True, ago(12))
    assert spider_state(session, later) == SpiderState(False, ago(12))
    rows = session.scalar(select(func.count()).select_from(CrawlEvent))
    assert rows == 9 and not session.new and not session.dirty  # reading wrote nothing


def test_gdelt_keeps_out_of_the_spiders_way_by_its_run_log(session: Session) -> None:
    web = gdelt_web(ok)
    source = CompanyGdelt(targets(4), lambda: spider_state(session, clock["now"]))
    clock = {"now": NOW}
    session.add(event("run-a", "run-start", NOW - timedelta(seconds=50)))
    session.add(event("run-a", "request", NOW - timedelta(seconds=40), "api.gdeltproject.org"))
    session.commit()
    with pytest.raises(SourceSkipped, match="the spider is running"):
        source.fetch(web.client(), clock["now"])
    session.add(event("run-a", "run-end", NOW - timedelta(seconds=35)))
    session.commit()
    clock["now"] = NOW - timedelta(seconds=11)  # 29 s after the spider's GDELT request
    with pytest.raises(SourceSkipped, match="less than 30 s ago"):
        source.fetch(web.client(), clock["now"])
    assert web.requests == []
    clock["now"] = NOW - timedelta(seconds=9)  # 31 s after it
    assert len(source.fetch(web.client(), clock["now"]).stories) == 1
    assert len(web.paths("api.gdeltproject.org")) == 1


# --------------------------------------------------------------------------- provider


def eodhd_item(n: int, at: str) -> dict[str, Any]:
    return {
        "date": at,
        "title": f"Northwind story {n}",
        "content": f"Body of story {n}. <b>Plain text to the store.</b>",
        "link": f"https://wire.example/northwind-{n}",
        "symbols": ["NWTL.US"],
        "tags": ["EARNINGS"],
        "sentiment": {"polarity": 0.1, "neg": 0.0, "neu": 0.9, "pos": 0.1},
    }


def test_eodhd_news_sends_the_key_only_in_the_request_query() -> None:
    items = [eodhd_item(n, f"2026-11-21T{n:02d}:00:00+00:00") for n in range(12)]
    items.append(eodhd_item(98, "2026-11-18T09:00:00+00:00"))  # older than 2 days
    items.append({"date": "2026-11-21T11:30:00+00:00", "title": "No link"})
    items.append(eodhd_item(99, "2026-11-21T13:00:00+02:00") | {"link": "ftp://wire.example/x"})
    web = PathWeb()
    web.add("eodhd.com/api/news", json.dumps(items))
    source = CompanyNews([NORTHWIND], provider="eodhd", key=KEY)
    batch = source.fetch(web.client(), NOW)

    robots, request = web.requests
    assert robots.url.path == "/robots.txt" and KEY not in str(robots.url)
    assert dict(request.url.params) == {
        "s": "NWTL.US",
        "offset": "0",
        "limit": "10",
        "from": "2026-11-19",
        "to": "2026-11-21",
        "fmt": "json",
        "api_token": KEY,
    }
    assert KEY not in request.url.path and KEY not in json.dumps(dict(request.headers))
    assert KEY not in repr(batch) and KEY not in repr(source)

    assert [s.draft.title for s in batch.stories] == [
        f"Northwind story {n}" for n in range(11, 1, -1)
    ]  # the 10 newest of the last 2 days
    story = batch.stories[0]
    assert (story.origin, story.company_ids, story.form, story.accession) == (
        "provider",
        (1,),
        "",
        "",
    )
    assert story.draft.url == story.draft.external_id == "https://wire.example/northwind-11"
    assert story.draft.published_at == datetime(2026, 11, 21, 11, 0)
    assert story.draft.summary == "Body of story 11. <b>Plain text to the store.</b>"
    assert list(story.draft.tickers) == ["NWTL"]
    assert batch.news == [s.draft for s in batch.stories] and batch.requests == 2


def test_eodhd_news_asks_other_exchanges_by_their_code_and_share_classes_with_a_dash() -> None:
    web = PathWeb()
    web.add("eodhd.com/api/news", "[]")
    listed = [
        Target(1, "brk.b", "Hillside Holdings", exchange="NYSE"),
        Target(2, "HSL", "Hill", exchange="LSE"),
    ]
    batch = CompanyNews(listed, provider="eodhd", key=KEY).fetch(web.client(), NOW)
    asked = [r.url.params["s"] for r in web.requests if r.url.path != "/robots.txt"]
    assert asked == ["BRK-B.US", "HSL.LSE"] and batch.stories == []


def test_finnhub_news_skips_a_listing_outside_the_us() -> None:
    at = int(datetime(2026, 11, 21, 9, 0, tzinfo=UTC).timestamp())
    items = [
        {
            "category": "company",
            "datetime": at,
            "headline": "Brightwheel names a new finance chief",
            "id": 7001,
            "image": "",
            "related": "BRWL",
            "source": "Example Wire",
            "summary": "A short summary.",
            "url": "https://wire.example/brightwheel-cfo",
        },
        {"datetime": "soon", "headline": "No time given", "url": "https://wire.example/undated"},
        {"datetime": at - 3 * 86400, "headline": "Too old", "url": "https://wire.example/old"},
        {"datetime": at, "headline": "", "url": "https://wire.example/untitled"},
        "not a row",
    ]
    web = PathWeb()
    web.add("finnhub.io/api/v1/company-news", json.dumps(items))
    listed = [
        Target(1, "HSL", "Hillside", exchange="LSE"),
        BRIGHT,
        Target(3, "TOR", "Toronto Mills", exchange="TSX"),
        Target(4, "BRK-B", "Hillside Holdings", exchange="Nasdaq"),
    ]
    batch = CompanyNews(listed, provider="finnhub", key=KEY).fetch(web.client(), NOW)
    asked = [r for r in web.requests if r.url.path != "/robots.txt"]
    assert [dict(r.url.params) for r in asked] == [
        {"symbol": "BRWL", "from": "2026-11-19", "to": "2026-11-21", "token": KEY},
        {"symbol": "BRK.B", "from": "2026-11-19", "to": "2026-11-21", "token": KEY},
    ]
    assert [(s.draft.title, s.company_ids) for s in batch.stories[:2]] == [
        ("Brightwheel names a new finance chief", (2,)),
        ("No time given", (2,)),
    ]
    first = batch.stories[0].draft
    assert first.published_at == datetime(2026, 11, 21, 9, 0)
    assert (first.summary, first.url) == (
        "A short summary.",
        "https://wire.example/brightwheel-cfo",
    )
    assert batch.stories[1].draft.published_at is None
    assert {s.company_ids for s in batch.stories[2:]} == {(4,)} and len(batch.stories) == 4
    assert KEY not in repr(batch)


@pytest.mark.parametrize(
    ("provider", "key", "message"),
    [
        ("eodhd", "", "EODHD key not set"),
        ("finnhub", "  ", "Finnhub key not set"),
        ("newswire", KEY, "provider not known"),
        ("", KEY, "provider not known"),
    ],
)
def test_company_news_is_skipped_without_a_key_or_a_known_provider(
    provider: str, key: str, message: str
) -> None:
    web = PathWeb()
    with pytest.raises(SourceSkipped, match=message) as skipped:
        CompanyNews([NORTHWIND], provider=provider, key=key).fetch(web.client(), NOW)
    assert web.requests == [] and KEY not in str(skipped.value)


def test_one_companys_news_failing_does_not_stop_the_others() -> None:
    def by_symbol(request: httpx.Request) -> httpx.Response:
        symbol = request.url.params["s"]
        if symbol == "NWTL.US":
            return httpx.Response(404, content=f"no such ticker, api_token={KEY}".encode())
        if symbol == "BRWL.US":
            return httpx.Response(200, content=b'{"error": "try later"}')
        return httpx.Response(200, content=json.dumps([eodhd_item(1, "2026-11-21T10:00:00+00:00")]))

    web = PathWeb()
    web.add("eodhd.com/api/news", by_symbol)
    batch = CompanyNews([NORTHWIND, BRIGHT, CEDAR], provider="eodhd", key=KEY).fetch(
        web.client(), NOW
    )
    assert [s.company_ids for s in batch.stories] == [(3,)]
    assert batch.errors == {1: "HTTP 404 from eodhd.com", 2: "eodhd: unexpected answer"}
    assert KEY not in repr(batch) and len(web.paths("eodhd.com")) == 3

    with pytest.raises(FetchError, match="HTTP 404 from eodhd") as failed:
        CompanyNews([NORTHWIND], provider="eodhd", key=KEY).fetch(web.client(), NOW)
    assert KEY not in str(failed.value)


@pytest.mark.parametrize("status", [401, 402, 403, 429])
def test_a_refused_key_or_quota_ends_the_news_run(status: int) -> None:
    def by_symbol(request: httpx.Request) -> httpx.Response:
        if request.url.params["symbol"] == "NWTL":
            return httpx.Response(200, content=b"[]")
        return httpx.Response(status, content=b'{"error": "API limit reached."}')

    web = PathWeb()
    web.add("finnhub.io/api/v1/company-news", by_symbol)
    client = web.client(retries=0)
    batch = CompanyNews([NORTHWIND, BRIGHT, CEDAR], provider="finnhub", key=KEY).fetch(client, NOW)
    assert len(web.paths("finnhub.io")) == 2  # Cedar Mills is not asked
    assert batch.errors == {2: f"HTTP {status} from finnhub.io"}
    assert batch.note == f"HTTP {status} from finnhub.io: company news ended for this run"

    refused = PathWeb()
    refused.add("finnhub.io/api/v1/company-news", lambda r: httpx.Response(status))
    with pytest.raises(FetchError, match=f"HTTP {status}"):
        CompanyNews([NORTHWIND, BRIGHT], provider="finnhub", key=KEY).fetch(
            refused.client(retries=0), NOW
        )
    assert len(refused.paths("finnhub.io")) == 1


def test_a_key_echoed_by_the_provider_never_reaches_a_story() -> None:
    echo = eodhd_item(1, "2026-11-21T10:00:00+00:00") | {
        "link": f"https://wire.example/a?api_token={KEY}",
        "title": f"Leaked {KEY}",
        "content": f"token {KEY} in the body",
    }
    web = PathWeb()
    web.add("eodhd.com/api/news", json.dumps([echo]))
    batch = CompanyNews([NORTHWIND], provider="eodhd", key=f" {KEY} ").fetch(web.client(), NOW)
    (story,) = batch.stories
    assert KEY not in repr(batch)
    assert story.draft.url == "https://wire.example/a?api_token=REDACTED"
    assert web.requests[-1].url.params["api_token"] == KEY  # sent without the spaces


# --------------------------------------------------------------------------- registry


def test_company_sources_are_filings_gdelt_and_news_only_when_a_provider_is_named() -> None:
    plain = company_sources([NORTHWIND], sec_contact=CONTACT, spider_state=idle)
    assert [(s.name, s.kind, s.min_interval) for s in plain] == [
        ("company-filings", "news", timedelta(minutes=30)),
        ("company-gdelt", "news", timedelta(minutes=15)),
    ]
    keyed = company_sources(
        [NORTHWIND], sec_contact=CONTACT, spider_state=idle, news_provider=" EODHD ", news_key=KEY
    )
    assert [(s.name, s.min_interval) for s in keyed][2:] == [("company-news", timedelta(hours=1))]
    news = keyed[2]
    assert isinstance(news, CompanyNews) and news.provider == "eodhd"
    assert KEY not in repr(keyed) and CONTACT not in repr(keyed)


def test_the_company_sources_run_end_to_end_on_one_client() -> None:
    web = gdelt_web(ok)
    web.add(sec_path(NORTHWIND), NORTHWIND_JSON)
    web.add("eodhd.com/api/news", json.dumps([eodhd_item(1, "2026-11-21T10:00:00+00:00")]))
    client = web.client(host_intervals=HOST_INTERVALS)
    found = company_sources(
        [NORTHWIND], sec_contact=CONTACT, spider_state=idle, news_provider="eodhd", news_key=KEY
    )
    batches = [source.fetch(client, NOW) for source in found]
    assert [len(b.news) for b in batches] == [9, 1, 1]
    assert all(isinstance(b, CompanyBatch) for b in batches)
    urls = [str(r.url) for r in web.requests]
    assert not [u for u in urls if "/cgi-bin/" in u]
    assert [u for u in urls if KEY in u] == [
        u for u in urls if u.startswith("https://eodhd.com/api/news")
    ]


def test_the_spider_does_not_know_the_company_sources() -> None:
    names = {s.name for s in all_sources(TradingConfig())}
    assert not names & {"company-filings", "company-gdelt", "company-news"}
    assert HOST_INTERVALS == {
        "api.gdeltproject.org": 6.0,
        "data.sec.gov": 1.0,
        "www.sec.gov": 1.0,
    }
    assert HOST_INTERVALS["api.gdeltproject.org"] == HOST_INTERVAL
    assert cs.FORM4_PAGE.startswith("https://www.sec.gov/edgar/browse/")
