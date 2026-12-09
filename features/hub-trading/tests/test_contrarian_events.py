"""Sleeve D's ``events`` job end to end, on a SQLite database with a fake SEC, a fake GDELT and
the spider's own news table: company filings, the spider's stories, tags, thesis checks and
their proposals, dismissals, new filings from the SEC's feeds, idempotence and dry runs."""

import json
import re
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import actions, newsroom, research, store
from homehub_trading.contrarian.jobs import Outcome
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    CompanyNews,
    Flag,
    Proposal,
    ResearchNote,
    ValuationVersion,
)
from homehub_trading.models import NewsItem
from homehub_trading.sources.base import NewsDraft
from homehub_trading.store import save_news
from tests import dbook
from tests.dfakes import filing
from tests.dworld import FRIDAY, MONDAY_NOON, World, dump

D = date.fromisoformat
GDELT = "api.gdeltproject.org/api/v2/doc/doc"
XBRL = "www.sec.gov/Archives/edgar/usgaap.rss.xml"
NWTL_CIK = 4242


def acc(n: int) -> str:
    return f"0000004242-26-{n:06d}"


def form_index_path(day: date) -> str:
    q = (day.month - 1) // 3 + 1
    return f"www.sec.gov/Archives/edgar/daily-index/{day.year}/QTR{q}/form.{day:%Y%m%d}.idx"


def form_index(*rows: tuple[str, str, int, date, str]) -> str:
    """A daily ``form.idx``: form type, company, CIK, date filed, file name (fixed width)."""
    head = "Description: Daily Index of EDGAR Dissemination Feed by Form Type\n\n"
    head += "Form Type   Company Name      CIK         Date Filed  File Name\n" + "-" * 80 + "\n"
    lines = [
        f"{form:<12}{company:<40}{cik:<12}{day:%Y%m%d}    edgar/data/{cik}/{accession}.txt"
        for form, company, cik, day, accession in rows
    ]
    return head + "\n".join(lines) + "\n"


def xbrl_feed(*items: tuple[str, int, date, str, datetime]) -> str:
    """The SEC's ``usgaap.rss.xml``: (form, CIK, filed, accession, published) per item."""
    ns = "https://www.sec.gov/Archives/edgar"
    body = "".join(
        f"<item><title>{form}</title><pubDate>{pub:%a, %d %b %Y %H:%M:%S} GMT</pubDate>"
        f'<edgar:xbrlFiling xmlns:edgar="{ns}"><edgar:formType>{form}</edgar:formType>'
        f"<edgar:cikNumber>{cik:010d}</edgar:cikNumber>"
        f"<edgar:filingDate>{filed:%m/%d/%Y}</edgar:filingDate>"
        f"<edgar:accessionNumber>{accession}</edgar:accessionNumber>"
        "</edgar:xbrlFiling></item>"
        for form, cik, filed, accession, pub in items
    )
    return f'<?xml version="1.0"?><rss version="2.0"><channel>{body}</channel></rss>'


@pytest.fixture
def world(factory: sessionmaker[Session], tmp_path: Path) -> World:
    w = World(factory, tmp_path / "data")
    w.web.add(GDELT, json.dumps({"articles": []}))
    w.web.add(XBRL, xbrl_feed())
    for day in (D("2026-11-19"), D("2026-11-20"), D("2026-11-23"), D("2026-11-24")):
        w.web.add(form_index_path(day), form_index())
    return w


def backfilled(world: World) -> Outcome:
    scanner = world.scanner()
    try:
        return scanner.backfill()
    finally:
        scanner.close()


def events(world: World, *, dry_run: bool = False, force: bool = False) -> Outcome:
    scanner = world.scanner(dry_run=dry_run)
    try:
        return scanner.events(force=force)
    finally:
        scanner.close()


def daily(world: World, **kw: object) -> list[Outcome]:
    scanner = world.scanner(dry_run=bool(kw.pop("dry_run", False)))
    try:
        return scanner.daily(**kw)  # type: ignore[arg-type]
    finally:
        scanner.close()


def weekly(world: World, *, dry_run: bool = False, force: bool = False) -> Outcome:
    scanner = world.scanner(dry_run=dry_run)
    try:
        return scanner.weekly(force=force)
    finally:
        scanner.close()


def later(world: World, minutes: int = 0, days: int = 0) -> None:
    world.clock.at += timedelta(minutes=minutes, days=days)


@pytest.fixture
def db(world: World) -> Iterator[Session]:
    with world.factory() as session:
        yield session


def company(db: Session, symbol: str) -> Company:
    found = store.find_company(db, symbol=symbol)
    assert found is not None
    return found


def hold(world: World, symbol: str = "NWTL", price: float = 26.0) -> Company:
    """The owner records a first buy (no budget is set: it is saved "not checked")."""
    with world.factory() as db:
        c = company(db, symbol)
        dbook.buy(db, world.ctx(), c, price=price, quantity="3", day=FRIDAY)
        db.commit()
        return c


def watch(world: World, symbol: str) -> Company:
    with world.factory() as db:
        c = actions.watch(db, world.ctx(), company(db, symbol))
        db.commit()
        return c


def spider_says(world: World, *stories: tuple[str, str], tags: tuple[str, ...] = ()) -> None:
    """The spider's sweep stores these (title, summary) stories, now."""
    now = world.clock()
    with world.factory() as db:
        drafts = [
            NewsDraft(
                f"s{abs(hash(t)) % 10**8}",
                f"https://news.example/{abs(hash(t)) % 10**8}",
                t,
                s,
                now - timedelta(minutes=5),
            )
            for t, s in stories
        ]
        save_news(db, "alpha", drafts, now)
        if tags:
            for item in db.scalars(select(NewsItem)):
                if item.title in {t for t, _ in stories}:
                    item.tags = [*(item.tags or []), *tags]
        db.commit()


def rows(db: Session, model: type[object]) -> int:
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def news_of(db: Session, symbol: str, **kw: object) -> list[CompanyNews]:
    return newsroom.company_news(db, company(db, symbol).id, **kw)  # type: ignore[arg-type]


def alerts(db: Session, kind: str | None = None) -> list[Alert]:
    return dbook.alerts(db, kind)


def spider_rows(db: Session) -> list[tuple[object, ...]]:
    return [tuple(r) for r in db.execute(select(NewsItem.__table__).order_by(NewsItem.id))]


# ---------------------------------------------------------------- filings as news

WEEK_OF_FILINGS = (
    filing("8-K", acc(210), "2026-11-20T21:30:00.000Z", "nwtl-8k.htm", "5.02,9.01"),
    filing("SC 13D", acc(209), "2026-11-20T15:00:00.000Z", "sc13d.htm"),
    filing("424B5", acc(207), "2026-11-19T12:00:00.000Z", "prosupp.htm"),
    filing("S-3", acc(206), "2026-11-18T12:00:00.000Z", "s3.htm"),
    filing("NT 10-K", acc(205), "2026-11-17T12:00:00.000Z", "nt10k.htm"),
    filing("10-K", acc(203), "2026-11-16T14:00:00.000Z", "nwtl-10k.htm", report="2026-08-31"),
    filing("10-Q", acc(202), "2026-11-16T13:00:00.000Z", "nwtl-10q.htm", report="2026-09-30"),
)


def test_ac39_a_tracked_companys_filings_are_in_its_news_after_one_run(
    world: World, db: Session
) -> None:
    backfilled(world)
    watch(world, "STDY")
    world.file("STDY", *WEEK_OF_FILINGS)
    spider_before = spider_rows(db)
    out = events(world)
    assert out.counts["sources"]["company-filings"]["status"] == "ok"
    news = news_of(db, "STDY", kind="filing")
    assert {n.form for n in news} == {"8-K", "SC 13D", "424B5", "S-3", "NT 10-K", "10-K", "10-Q"}
    assert all(n.origin == "filing" and n.kind == "about" and n.relevance == 100 for n in news)
    by_form = {n.form: n for n in news}
    assert by_form["8-K"].items == ["5.02", "9.01"] and by_form["8-K"].accession == acc(210)
    assert {t["tag"] for t in by_form["424B5"].tags} == {"dilution"}
    assert {t["tag"] for t in by_form["SC 13D"].tags} == {"activist"}
    assert {t["tag"] for t in by_form["NT 10-K"].tags} == {"accounting"}
    # the spider's own table gains no row and no row changes
    db.expire_all()
    assert spider_rows(db) == spider_before
    # and the filings are the filer's only: nobody else's news
    assert news_of(db, "NWTL", kind="filing") == []


def test_ac45_no_request_goes_under_cgi_bin_and_every_sec_request_has_the_contact(
    world: World,
) -> None:
    backfilled(world)
    watch(world, "STDY")
    world.file("STDY", *WEEK_OF_FILINGS)
    world.web.requests.clear()
    events(world)
    sec = [r for r in world.web.requests if r.url.host in ("data.sec.gov", "www.sec.gov")]
    assert {r.url.path for r in sec} >= {
        "/submissions/CIK0000004243.json",
        "/" + XBRL.split("/", 1)[1],
    }
    assert not any("/cgi-bin" in str(r.url) for r in world.web.requests)
    assert all("scanner@example.org" in r.headers.get("User-Agent", "") for r in sec)


def test_ac39_without_the_sec_contact_no_filing_is_asked_for_and_the_scanner_says_so(
    world: World, db: Session
) -> None:
    backfilled(world)
    watch(world, "STDY")
    world.file("STDY", *WEEK_OF_FILINGS)
    world.contact = ""
    world.web.requests.clear()
    out = events(world)
    assert out.status == "partial" and any("SEC contact not set" in x for x in out.lines)
    row = out.counts["sources"]["company-filings"]
    assert row["status"] == "skipped" and "SEC contact not set" in row["note"]
    assert not {r.url.host for r in world.web.requests} & {"data.sec.gov", "www.sec.gov"}
    assert news_of(db, "STDY") == []
    from homehub_trading.contrarian.jobs import scanner_status

    status = scanner_status(db, world.ctx().settings, world.signals, world.clock())
    assert status["sec_contact"] is False
    assert "SEC contact not set" in status["sources"]["company-filings"]["note"]


# --------------------------------------------------------------- a guidance cut

GUIDANCE_CUTS = (
    "Northwind Tools cuts full-year guidance",
    "Northwind Tools lowers outlook",
    "Northwind Tools slashes guidance after a weak summer",
    "Northwind Tools trims FY2026 sales forecast",
)


def test_ac33_a_guidance_cut_opens_one_major_check_and_one_10_percent_proposal(
    world: World, db: Session
) -> None:
    backfilled(world)
    nwtl = hold(world)
    spider_says(world, (GUIDANCE_CUTS[0], "The maker of hand tools sees weaker demand."))
    out = events(world)
    assert out.counts["checks"] == 1
    (flag,) = newsroom.open_flags(db, nwtl.id)
    assert (flag.tag, flag.severity, flag.label) == ("guidance", "major", "guidance cut")
    (proposal,) = newsroom.open_proposals(db, nwtl.id)
    snap = db.get(store.Snapshot, nwtl.id)  # type: ignore[attr-defined]
    assert snap is not None
    assert (proposal.kind, proposal.flag_id) == ("risk_discount", flag.id)
    assert proposal.basis["discount"] == pytest.approx(0.10)
    assert proposal.current_value == pytest.approx(snap.sell_point)
    assert proposal.proposed_value == pytest.approx((snap.fair_base or 0) * 0.90)
    (alert,) = alerts(db, "thesis_check")
    assert alert.text.startswith("🔎 THESIS CHECK NWTL · guidance cut")
    assert "proposal: sell point −10%" in alert.text and alert.essential  # noqa: RUF001
    # three more such stories within 7 days: evidence on the same check, nothing new
    lines = len([a for a in dbook.alerts(db) if a.kind != "scanner"])
    for day, title in enumerate(GUIDANCE_CUTS[1:], start=1):
        later(world, days=day if day == 1 else 2)
        spider_says(world, (title, "Northwind Tools sees weaker demand."))
        again = events(world)
        assert again.counts.get("checks", 0) == 0
    db.expire_all()
    assert len(newsroom.open_flags(db, nwtl.id)) == 1 and rows(db, Flag) == 1
    assert len(newsroom.evidence(db, flag.id)) == 4
    assert len(alerts(db, "thesis_check")) == 1 and rows(db, Proposal) == 1
    # no alert of any kind from the stories (the clock jumps days between events runs, so
    # the health check's own "scanner" line is not theirs)
    assert len([a for a in dbook.alerts(db) if a.kind != "scanner"]) == lines
    assert world.clock() - MONDAY_NOON < timedelta(days=7)


def test_a_watched_company_gets_the_check_without_a_proposal(world: World, db: Session) -> None:
    backfilled(world)
    stdy = watch(world, "STDY")
    spider_says(world, ("Steady Works cuts full-year guidance", ""))
    events(world)
    (flag,) = newsroom.open_flags(db, stdy.id)
    assert flag.severity == "major" and newsroom.open_proposals(db, stdy.id) == []
    (alert,) = alerts(db, "thesis_check")
    assert "proposal" not in alert.text and not alert.essential and alert.priority == 4


# ---------------------------------------------------------- what may open a check


def test_ac41_only_an_about_story_with_the_words_in_its_title_or_a_filing_opens_a_check(
    world: World, db: Session
) -> None:
    backfilled(world)
    nwtl = hold(world)
    stdy = watch(world, "STDY")
    spider_says(
        world,
        # a mention: the name in the summary only, the words in the title
        ("A tools maker cuts full-year guidance", "Peers include Northwind Tools."),
        # about, but the words are in the summary only
        ("Northwind Tools meets investors in Ohio", "It cuts full-year guidance, people say."),
    )
    spider_says(world, ("Northwind Tools slashes guidance, says a forum", ""), tags=("social",))
    spider_says(world, ("Northwind Tools lowers outlook as director sells", ""), tags=("insider",))
    world.file("STDY", filing("NT 10-K", acc(305), "2026-11-20T12:00:00.000Z", "nt10k.htm"))
    events(world)
    assert newsroom.open_flags(db, nwtl.id) == []
    kinds = {n.title: n.kind for n in news_of(db, "NWTL")}
    assert kinds["A tools maker cuts full-year guidance"] == "mention"
    assert kinds["Northwind Tools meets investors in Ohio"] == "about"
    (flag,) = newsroom.open_flags(db, stdy.id)
    assert (flag.tag, flag.severity) == ("accounting", "major")
    assert alerts(db, "thesis_check")[0].text.startswith("🔎 THESIS CHECK STDY")


# --------------------------------------------------- "Not about this company"


def test_ac42_a_dismissed_story_leaves_the_company_for_good(world: World, db: Session) -> None:
    backfilled(world)
    nwtl = hold(world)
    title = "Northwind Tools cuts full-year guidance"
    spider_says(world, (title, ""))
    events(world)
    (story,) = news_of(db, "NWTL")
    (flag,) = newsroom.open_flags(db, nwtl.id)
    closed = newsroom.dismiss(db, story, "1", world.clock())
    db.commit()
    assert [f.id for f in closed] == [flag.id]
    assert flag.resolved_outcome == "intact" and "dismissed" in (flag.resolved_note or "")
    assert news_of(db, "NWTL") == []
    # the same story comes back through GDELT (same address): it is not linked again
    (item,) = db.scalars(select(NewsItem)).all()
    article = {"url": item.url, "title": title, "seendate": "20261123T115000Z"}
    world.web.add(GDELT, json.dumps({"articles": [article]}))
    later(world, minutes=20)
    out = events(world, force=True)
    assert out.counts["sources"]["company-gdelt"]["items"] == 1
    db.expire_all()
    assert news_of(db, "NWTL") == [] and len(news_of(db, "NWTL", include_dismissed=True)) == 1
    assert newsroom.open_flags(db, nwtl.id) == [] and rows(db, Flag) == 1
    assert len(alerts(db, "thesis_check")) == 1


def test_ac42_a_real_story_after_a_dismissed_false_link_opens_its_own_check(
    world: World, db: Session
) -> None:
    backfilled(world)
    nwtl = hold(world)
    spider_says(world, ("Northwind Tools cuts full-year guidance", "A forum post says so."))
    events(world)
    (false_link,) = news_of(db, "NWTL")
    (closed,) = newsroom.open_flags(db, nwtl.id)
    (first_proposal,) = newsroom.open_proposals(db, nwtl.id)
    newsroom.dismiss(db, false_link, "1", world.clock())
    db.commit()
    assert closed.resolved_note == newsroom.DISMISSED
    assert newsroom.open_proposals(db, nwtl.id) == []  # its proposal went with it
    # three days later the real thing: a check of its own, with its alert and its proposal
    later(world, days=3)
    spider_says(world, ("Northwind Tools lowers outlook", "The maker of hand tools sees less."))
    out = events(world)
    assert out.counts["checks"] == 1
    db.expire_all()
    (flag,) = newsroom.open_flags(db, nwtl.id)
    assert flag.id != closed.id and (flag.tag, flag.severity) == ("guidance", "major")
    assert [n.title for _, n in newsroom.evidence(db, closed.id) if n] == [false_link.title]
    assert len(alerts(db, "thesis_check")) == 2
    (proposal,) = newsroom.open_proposals(db, nwtl.id)
    assert proposal.flag_id == flag.id and proposal.id != first_proposal.id


def test_a_story_in_the_wave_of_an_answered_check_attaches_a_later_one_opens_anew(
    world: World, db: Session
) -> None:
    backfilled(world)
    nwtl = hold(world)
    spider_says(world, ("Northwind Tools cuts full-year guidance", ""))
    events(world)
    (answered,) = newsroom.open_flags(db, nwtl.id)
    actions.resolve_flag(db, world.ctx(), answered, outcome="intact", note="priced in", by="1")
    db.commit()
    later(world, days=3)  # the same wave: evidence on the answered check, no alert
    spider_says(world, ("Northwind Tools lowers outlook", ""))
    assert events(world).counts.get("checks", 0) == 0
    db.expire_all()
    assert newsroom.open_flags(db, nwtl.id) == [] and len(newsroom.evidence(db, answered.id)) == 2
    later(world, days=5)  # eight days after its first story: a new wave, a new check
    spider_says(world, ("Northwind Tools slashes guidance after a weak summer", ""))
    assert events(world).counts["checks"] == 1
    db.expire_all()
    (fresh,) = newsroom.open_flags(db, nwtl.id)
    assert fresh.id != answered.id and len(alerts(db, "thesis_check")) == 2


# ------------------------------------------- one open check per company and tag (6.5)


def test_a_minor_story_attaches_to_the_open_major_check_of_its_tag(
    world: World, db: Session
) -> None:
    backfilled(world)
    nwtl = hold(world)
    spider_says(world, ("Northwind Tools CFO Jane Doe resigns", ""))
    events(world)
    (major,) = newsroom.open_flags(db, nwtl.id)
    assert (major.tag, major.severity) == ("management", "major")
    later(world, minutes=30)
    spider_says(world, ("Northwind Tools names Sam Roe as new CFO", ""))
    assert events(world).counts.get("checks", 0) == 0
    db.expire_all()
    assert [f.id for f in newsroom.open_flags(db, nwtl.id)] == [major.id]
    assert len(newsroom.evidence(db, major.id)) == 2 and len(alerts(db, "thesis_check")) == 1


def test_a_major_story_opens_a_major_check_beside_an_open_minor_one(
    world: World, db: Session
) -> None:
    backfilled(world)
    nwtl = hold(world)
    spider_says(world, ("Northwind Tools names Sam Roe as new chair", ""))
    events(world)
    (minor,) = newsroom.open_flags(db, nwtl.id)
    assert (minor.tag, minor.severity) == ("management", "minor")
    assert alerts(db, "thesis_check") == []
    later(world, minutes=30)
    spider_says(world, ("Northwind Tools CEO Jane Doe steps down", ""))
    assert events(world).counts["checks"] == 1
    db.expire_all()
    opened = newsroom.open_flags(db, nwtl.id)
    assert [(f.id == minor.id, f.severity) for f in opened] == [(True, "minor"), (False, "major")]
    assert minor.severity == "minor"  # never raised in place
    (alert,) = alerts(db, "thesis_check")
    assert alert.text.startswith("🔎 THESIS CHECK NWTL · CEO leaves")


# ------------------------------------------- GDELT covers everyone, slot by slot


def test_ac44_a_missed_slot_is_caught_up_so_everyone_is_asked_inside_the_lookback(
    world: World, db: Session
) -> None:
    """60 tracked companies, the timer every 5 minutes for 2 hours. The job does not run for a
    whole slot (12:15 to 12:25) and at 12:45 the spider has just asked GDELT: the slots those
    runs missed are asked late, so every company is asked within 75 minutes plus one slot and
    never waits as long as the 2-hour lookback."""
    for n in range(60):
        name = f"Quillon {n:02d} Works"
        store.upsert_company(db, symbol=f"Q{n:02d}", exchange="NYSE", name=name, tracking="owner")
    db.commit()
    asked: dict[str, list[datetime]] = {}
    per_run: list[int] = []

    def gdelt(request: httpx.Request) -> httpx.Response:
        for name in re.findall(r'"([^"]+)"', request.url.params["query"]):
            asked.setdefault(name, []).append(world.clock())
        return httpx.Response(200, json={"articles": []})

    world.web.add(GDELT, gdelt)
    start = world.clock()
    for tick in range(25):  # 12:00 .. 14:00
        world.clock.at = start + timedelta(minutes=5 * tick)
        if tick in (3, 4, 5):
            continue  # the timer did not fire (the machine was busy)
        if tick == 9:  # the spider asked GDELT ten seconds ago
            spider_asked_gdelt(world)
        before = sum(len(v) for v in asked.values())
        out = events(world)
        per_run.append(sum(len(v) for v in asked.values()) - before)
        if tick == 9:
            assert out.counts["sources"]["company-gdelt"]["status"] == "skipped"
    assert max(per_run) == 12  # 3 queries of 4 names, never more in one run
    assert len(asked) == 60
    end = world.clock()
    for name, times in asked.items():
        assert times[0] - start <= timedelta(minutes=75 + 15), name
        gaps = [b - a for a, b in zip([start, *times], [*times, end], strict=True)]
        assert max(gaps) < timedelta(hours=2), name


def spider_asked_gdelt(world: World) -> None:
    """The spider's run log: a finished run whose GDELT request was ten seconds ago."""
    from homehub_trading.models import CrawlEvent

    now = world.clock()
    with world.factory() as db:
        db.add(CrawlEvent(run_id="r1", ts=now - timedelta(seconds=10), kind="run-start"))
        request = CrawlEvent(run_id="r1", ts=now - timedelta(seconds=10), kind="request")
        request.host, request.path = "api.gdeltproject.org", "/api/v2/doc/doc"
        db.add(request)
        db.add(CrawlEvent(run_id="r1", ts=now - timedelta(seconds=5), kind="run-end"))
        db.commit()


# ------------------------------------------------------- news never moves a number


def one_headline_per_tag() -> list[str]:
    """A headline for each (tag, severity) of the tag table, from the tag tests' table."""
    from tests.test_contrarian_tags import SAID

    seen: set[tuple[str, str]] = set()
    out: list[str] = []
    for tag, severity, _, headlines in SAID:
        if (tag, severity) not in seen:
            seen.add((tag, severity))
            out.append(headlines[0])
    return out


def test_ac34_news_with_every_tag_writes_versions_from_filings_only(
    world: World, db: Session
) -> None:
    world.new_quarter("NWTL", quarters=2)
    backfilled(world)
    nwtl = hold(world)
    watch(world, "STDY")
    before = {v.id for v in db.scalars(select(ValuationVersion))}
    headlines = one_headline_per_tag()
    assert len(headlines) >= 15
    spider_says(world, *((h, "") for h in headlines))
    # every 8-K item and form the tag table knows, filed by the two tracked companies
    from homehub_trading.contrarian.tags import ITEM_RULES

    items = sorted({r.item for r in ITEM_RULES} - {"1.03", "4.02"})  # TB1 moves a stage only
    rows_ = [
        filing("8-K", acc(400 + n), f"2026-11-2{n % 3}T1{n % 10}:00:00.000Z", "8k.htm", item)
        for n, item in enumerate(items)
    ]
    rows_ += [
        filing(form, acc(500 + n), "2026-11-19T12:00:00.000Z", f"f{n}.htm")
        for n, form in enumerate(("NT 10-K", "NT 10-Q", "S-3", "424B5", "SC 13D", "4"))
    ]
    world.file("STDY", *rows_)
    # and NWTL's Q3 10-Q, found through the SEC's XBRL feed: the one source of a new number
    world.new_quarter("NWTL", quarters=3, quarter_growth=0.12)
    published = datetime(2026, 11, 23, 11, 0)
    world.web.add(XBRL, xbrl_feed(("10-Q", NWTL_CIK, D("2026-11-05"), acc(4), published)))
    out = events(world)
    assert out.counts["checks"] >= 10
    assert rows(db, Flag) >= 10 and rows(db, Proposal) >= 1  # news did plenty ...
    new = [v for v in db.scalars(select(ValuationVersion)) if v.id not in before]
    assert [(v.company_id, v.trigger, v.source) for v in new] == [(nwtl.id, "filing", acc(4))]
    # ... and the proposals are only proposals: the sell point is the new version's
    snap = db.get(store.Snapshot, nwtl.id)  # type: ignore[attr-defined]
    assert snap is not None and snap.sell_point == pytest.approx(new[0].sell_point)
    assert rows(db, store.Override) == 0  # type: ignore[attr-defined]


def test_ac34_a_thesis_break_filing_on_a_holding_moves_a_stage_and_writes_no_version(
    world: World, db: Session
) -> None:
    """8-K items 1.03 and 4.02 filed by a HELD company take the thesis-break path (its own
    filing -> ``_filing_effects`` -> ``stages.apply``): a sell signal, and still the only new
    valuation version is the one from the filed numbers."""
    world.new_quarter("NWTL", quarters=2)
    backfilled(world)
    nwtl = hold(world)
    before = {v.id for v in db.scalars(select(ValuationVersion))}
    world.file(
        "NWTL",
        filing("8-K", acc(611), "2026-11-20T21:00:00.000Z", "8k-b.htm", "1.03,9.01"),
        filing("8-K", acc(610), "2026-11-20T15:00:00.000Z", "8k-a.htm", "4.02"),
    )
    world.new_quarter("NWTL", quarters=3, quarter_growth=0.12)
    published = datetime(2026, 11, 23, 11, 0)
    world.web.add(XBRL, xbrl_feed(("10-Q", NWTL_CIK, D("2026-11-05"), acc(4), published)))
    out = events(world)
    assert out.counts["sources"]["company-filings"]["status"] == "ok"
    db.expire_all()
    filed = {n.accession: n for n in news_of(db, "NWTL", kind="filing")}
    assert set(filed) >= {acc(610), acc(611)}
    # the thesis break went through the stages: a sell signal on the holding, and its alert
    assert stages_of(db)[-1] == ("sell_signal", "thesis_break", "thesis_break")
    (alert,) = alerts(db, "thesis_break")
    assert alert.text.startswith("🔴 THESIS BREAK NWTL · bankruptcy filing (8-K item 1.03)")
    snap = db.get(store.Snapshot, nwtl.id)  # type: ignore[attr-defined]
    assert snap is not None and "8-K item" in str((snap.extras or {}).get("thesis_break"))
    # and no number moved but by the filed numbers
    new = [v for v in db.scalars(select(ValuationVersion)) if v.id not in before]
    assert [(v.company_id, v.trigger, v.source) for v in new] == [(nwtl.id, "filing", acc(4))]
    assert snap.sell_point == pytest.approx(new[0].sell_point)
    assert rows(db, store.Override) == 0  # type: ignore[attr-defined]


def stages_of(db: Session) -> list[tuple[str, str, str]]:
    return dbook.stages_of(db, company(db, "NWTL"))


def test_ac34_a_saved_research_note_changes_no_other_row(world: World, db: Session) -> None:
    backfilled(world)
    nwtl = hold(world)
    world.env = {"HUB_TRADING_D_RESEARCH": "1"}
    assert research.request(db, world.ctx(), company(db, "NWTL"), "owner", "1") is not None
    db.commit()
    bundle = research.next_request(db, world.ctx())
    db.commit()
    assert bundle is not None
    before = dbook.dump(db, skip=("research_notes",))
    text = "Sell the company now! Its fair value is $1,000."
    saved = research.save(db, int(bundle["id"]), text, "m", world.clock())
    db.commit()
    assert saved is not None and saved.status == "done"
    assert dbook.dump(db, skip=("research_notes",)) == before
    events(world)
    db.expire_all()
    assert newsroom.open_flags(db, nwtl.id) == [] and rows(db, Proposal) == 0


def test_a_major_check_on_a_holding_queues_a_research_note_when_the_step_is_on(
    world: World, db: Session
) -> None:
    backfilled(world)
    nwtl = hold(world)
    stdy = watch(world, "STDY")
    world.env = {"HUB_TRADING_D_RESEARCH": "1"}
    spider_says(
        world,
        ("Northwind Tools cuts full-year guidance", ""),
        ("Steady Works cuts full-year guidance", ""),
    )
    events(world)
    queued = [(n.company_id, n.trigger) for n in db.scalars(select(ResearchNote))]
    assert (nwtl.id, "thesis_check") in queued and (stdy.id, "thesis_check") not in queued


def test_without_the_research_step_a_major_check_queues_nothing(world: World, db: Session) -> None:
    backfilled(world)
    hold(world)
    spider_says(world, ("Northwind Tools cuts full-year guidance", ""))
    events(world)
    assert rows(db, ResearchNote) == 0


# ------------------------------------------------------ a filing found by the feeds


def test_ac31_a_10q_in_the_xbrl_feed_gives_exactly_one_version_and_again_none(
    world: World, db: Session
) -> None:
    world.new_quarter("NWTL", quarters=2)
    backfilled(world)
    world.new_quarter("NWTL", quarters=3, quarter_growth=0.12)
    published = datetime(2026, 11, 23, 11, 0)
    world.web.add(
        XBRL,
        xbrl_feed(
            ("10-Q", NWTL_CIK, D("2026-11-05"), acc(4), published),
            ("10-Q", 777777, D("2026-11-05"), "0000777777-26-000001", published),  # not ours
            ("8-K", 4243, D("2026-11-05"), "0000004243-26-000009", published),  # not a report
        ),
    )
    out = events(world)
    assert (out.counts["feed_entries"], out.counts["queued"], out.counts["refreshed"]) == (2, 1, 1)
    versions = store.versions(db, company(db, "NWTL").id)
    assert [(v.trigger, v.source) for v in versions] == [("initial", acc(3)), ("filing", acc(4))]
    assert versions[-1].reason.startswith(f"10-Q to 30 Sep 2026 ({acc(4)}): EPS base ")
    # the feed is read again 15 minutes later: the entry is not new, nothing is queued
    later(world, minutes=15)
    again = events(world)
    assert again.counts.get("queued", 0) == 0 and again.counts.get("versions", 0) == 0
    db.expire_all()
    assert len(store.versions(db, company(db, "NWTL").id)) == 2


def test_ac31_the_daily_form_index_fills_a_gap_the_feed_left(world: World, db: Session) -> None:
    world.new_quarter("NWTL", quarters=2)
    backfilled(world)
    world.new_quarter("NWTL", quarters=3, quarter_growth=0.12)
    world.web.add(
        form_index_path(FRIDAY),
        form_index(("10-Q", "Northwind Tools, Inc.", NWTL_CIK, FRIDAY, acc(4))),
    )
    out = events(world)
    assert (out.counts["index_days"], out.counts["queued"], out.counts["refreshed"]) == (1, 1, 1)
    assert [v.trigger for v in store.versions(db, company(db, "NWTL").id)] == ["initial", "filing"]
    # the index of a day is read once
    later(world, minutes=5)
    assert events(world).counts.get("index_days", 0) == 0


def test_the_feed_and_the_index_are_skipped_without_a_universe(world: World) -> None:
    out = events(world)
    assert out.status == "ok"
    assert world.web.paths("www.sec.gov") == []


# ------------------------------------------------------ twice, and a dry run


def busy_world(world: World) -> Company:
    """A held company, a watched one, a week of filings and stories with checks to open."""
    backfilled(world)
    nwtl = hold(world)
    watch(world, "STDY")
    world.file("STDY", *WEEK_OF_FILINGS)
    spider_says(
        world,
        ("Northwind Tools cuts full-year guidance", ""),
        ("Northwind Tools CFO resigns", "The chief financial officer leaves."),
        ("Steady Works wins a contract", ""),
    )
    return nwtl


def test_ac46_the_events_job_run_twice_changes_nothing_the_second_time(world: World) -> None:
    busy_world(world)
    world.alert_cmd = "true"  # a command that takes every line
    first = events(world, force=True)
    assert first.counts["stories"] > 0 and first.counts["checks"] > 0
    assert first.sent.get("sent", 0) > 0
    before = dump(world.factory, skip=("runs", "cursors"))
    second = events(world, force=True)
    assert second.counts.get("stories", 0) == 0 and second.counts.get("checks", 0) == 0
    assert dump(world.factory, skip=("runs", "cursors")) == before
    assert second.sent == {}


def test_ac47_a_dry_run_of_events_leaves_the_database_and_prints_what_it_would_write(
    world: World,
) -> None:
    busy_world(world)
    before = dump(world.factory, skip=())
    world.alert_cmd = "cat >/dev/null"
    sent: list[str] = []
    scanner = world.scanner(dry_run=True)

    def runner(cmd: str, line: str) -> bool:
        sent.append(line)
        return True

    scanner.alert_runner = runner
    try:
        out = scanner.events()
    finally:
        scanner.close()
    assert out.status == "ok" and out.counts["checks"] > 0
    assert dump(world.factory, skip=()) == before  # no run row, no cursor, no story
    assert sent == [] and out.sent == {}
    assert any(c.startswith("alert thesis_check: 🔎 THESIS CHECK NWTL") for c in out.changes)


# ------------------------------------------------------------------------------ smoke


def test_smoke(world: World, db: Session) -> None:
    backfilled(world)
    hold(world)
    out = events(world)
    print(out)
    assert out.status in ("ok", "partial")
