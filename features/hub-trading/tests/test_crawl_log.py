"""The crawl log: what a run records, that no query string is ever stored, pruning, failure
isolation, and the /api/trading/crawl endpoints. All data is synthetic; no network."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.crawl_log import (
    KEEP_RUNS,
    NOT_DUE,
    SWEEP_MAX_AGE,
    CrawlRecorder,
    latest_run_id,
    prune_runs,
    scrub,
    sweep,
)
from homehub_trading.http import PoliteClient, RequestRecord
from homehub_trading.models import CrawlEvent, NewsItem, utcnow
from homehub_trading.runner import run_recorded
from homehub_trading.sources.base import Batch, Kind
from homehub_trading.sources.feeds import FeedSource
from homehub_trading.spider import SourceReport
from tests.helpers import Web, fixture

ALPHA = "https://alpha.example.com/rss?api_key=SECRET123&x=1"
BROKEN = "https://broken.example.com/feed.xml"
PRIVATE = "https://private.example.net/news/rss"


def events(db: Session) -> list[CrawlEvent]:
    return list(db.scalars(select(CrawlEvent).order_by(CrawlEvent.id)))


def fake_web() -> Web:
    web = Web()
    web.add(ALPHA, fixture("feed_alpha.rss.xml"))
    web.add(BROKEN, "boom", status=403)
    web.add("https://private.example.net/robots.txt", "User-agent: *\nDisallow: /news/\n")
    return web


def sources() -> list[FeedSource]:
    return [
        FeedSource("alpha", ALPHA),
        FeedSource("broken", BROKEN),
        FeedSource("private", PRIVATE),
    ]


def crawl(factory: sessionmaker[Session], web: Web | None = None) -> list[SourceReport]:
    with (web or fake_web()).client() as client:
        return run_recorded(factory, sources(), client)


def test_a_run_records_every_step(factory: sessionmaker[Session], session: Session) -> None:
    reports = crawl(factory)
    assert [r.status for r in reports] == ["ok", "failed", "failed"]
    rows = events(session)
    assert len({e.run_id for e in rows}) == 1
    assert [(e.kind, e.source) for e in rows if e.kind != "request"] == [
        ("run-start", ""),
        ("source-start", "alpha"),
        ("source-end", "alpha"),
        ("source-start", "broken"),
        ("source-end", "broken"),
        ("source-start", "private"),
        ("source-end", "private"),
        ("run-end", ""),
    ]
    start = rows[0]
    assert start.outcome == "scheduled"
    assert start.planned == ["alpha", "broken", "private"]

    requests = [
        (e.source, e.host, e.path, e.status, e.outcome) for e in rows if e.kind == "request"
    ]
    assert requests == [
        ("alpha", "alpha.example.com", "/robots.txt", 404, "http-error"),
        ("alpha", "alpha.example.com", "/rss", 200, "ok"),
        ("broken", "broken.example.com", "/robots.txt", 404, "http-error"),
        ("broken", "broken.example.com", "/feed.xml", 403, "http-error"),
        ("private", "private.example.net", "/robots.txt", 200, "ok"),
        ("private", "private.example.net", "/news/rss", None, "robots"),
    ]
    assert all(
        e.duration_ms is not None and e.duration_ms >= 0 for e in rows if e.kind == "request"
    )

    ends = {e.source: e for e in rows if e.kind == "source-end"}
    alpha = ends["alpha"]
    assert (alpha.outcome, alpha.reason) == ("ok", None)
    assert alpha.items_new == reports[0].new > 0
    assert alpha.items_seen == reports[0].fetched
    assert alpha.duration_ms is not None
    assert (ends["broken"].outcome, ends["broken"].reason) == (
        "failed",
        "HTTP 403 from broken.example.com",
    )
    assert (ends["private"].outcome, ends["private"].reason) == ("skipped", "robots.txt")


def test_a_second_run_skips_sources_that_are_not_due(
    factory: sessionmaker[Session], session: Session
) -> None:
    crawl(factory)
    crawl(factory)
    rows = events(session)
    second = [e for e in rows if e.run_id == rows[-1].run_id]
    assert not [e for e in second if e.kind == "request" and e.source == "alpha"]
    (alpha,) = [e for e in second if e.kind == "source-end" and e.source == "alpha"]
    assert alpha.outcome == "skipped"
    assert alpha.reason is not None
    assert alpha.reason.startswith("min-interval · next due ")
    assert alpha.reason.endswith(" UTC")


def test_no_query_string_or_key_is_ever_stored(
    factory: sessionmaker[Session], session: Session
) -> None:
    web = fake_web()
    web.add(BROKEN, "", status=500)  # retried, so several attempts are recorded
    with web.client(retries=1) as client:
        recorder = CrawlRecorder(factory)
        run_recorded(factory, sources(), client, recorder=recorder)
        # an error text that quotes a full URL is scrubbed as well
        recorder.source_started("alpha")
        recorder.source_finished(
            SourceReport("alpha", "failed", error=f"bad thing at {ALPHA}#frag\nsecond line")
        )
    assert any("SECRET123" in u for u in web.urls())  # the key did go out on the wire ...
    rows = session.execute(text("SELECT * FROM trading_crawl_events")).all()
    assert rows
    for row in rows:
        for value in row:
            assert "SECRET123" not in str(value)  # ... but never into the database
            assert "api_key" not in str(value)
            assert "?" not in str(value)
            assert "#frag" not in str(value)
    reasons = [e.reason for e in events(session) if e.reason]
    assert "bad thing at https://alpha.example.com/rss second line" in reasons


def test_scrub() -> None:
    assert scrub(None) is None
    assert scrub("  ") is None
    assert scrub("see http://a.example/x?token=1 and HTTPS://b.example/#top") == (
        "see http://a.example/x and HTTPS://b.example/"
    )
    assert scrub("why? because") == "why? because"  # only URLs are cut
    assert len(scrub("x" * 1000) or "") == 300


def test_only_the_newest_runs_are_kept(factory: sessionmaker[Session], session: Session) -> None:
    for _ in range(KEEP_RUNS + 2):
        recorder = CrawlRecorder(factory)
        recorder.start(["alpha"], force=False)
        recorder.source_started("alpha")
        recorder.on_request(RequestRecord("alpha.example.com", "/rss", 200, "ok", 5))
        recorder.source_finished(SourceReport("alpha", "ok", 1, 0, 1))
        recorder.finish()
    rows = events(session)
    runs = list(dict.fromkeys(e.run_id for e in rows))
    assert len(runs) == KEEP_RUNS
    assert len(rows) == KEEP_RUNS * 5
    assert runs[-1] == recorder.run_id  # the newest run survived
    assert prune_runs(session, keep=3) == (KEEP_RUNS - 3) * 5
    session.commit()
    assert len({e.run_id for e in events(session)}) == 3


def record_run(
    factory: sessionmaker[Session],
    reports: list[SourceReport],
    requests: int = 1,
    ago: timedelta = timedelta(0),
) -> CrawlRecorder:
    """One recorded run: every report with ``requests`` requests (none for a skip)."""
    recorder = CrawlRecorder(factory, now=lambda: utcnow() - ago)
    recorder.start([r.source for r in reports], force=False)
    for report in reports:
        recorder.source_started(report.source)
        if report.status != "skipped":
            for _ in range(requests):
                recorder.on_request(
                    RequestRecord(f"{report.source}.example.com", "/x", 200, "ok", 5)
                )
        recorder.source_finished(report)
    recorder.finish()
    return recorder


def not_due(source: str) -> SourceReport:
    return SourceReport(source, "skipped", next_due=utcnow() + timedelta(hours=5))


def test_the_sweep_is_each_sources_last_real_fetch(
    factory: sessionmaker[Session], session: Session
) -> None:
    first = record_run(
        factory,
        [
            SourceReport("slow", "ok", 2, 1, 30),
            SourceReport("feed", "ok", 4, 0, 20),
            SourceReport("broken", "failed", error="HTTP 403 from broken.example.com"),
            SourceReport("keyless", "skipped", error="no API key"),
        ],
        requests=2,
    )
    second = record_run(
        factory,
        [
            not_due("slow"),
            SourceReport("feed", "not-modified"),
            not_due("broken"),
            not_due("keyless"),
        ],
    )
    fetches = {f.source: f for f in sweep(session)}
    assert list(fetches) == ["slow", "broken", "keyless", "feed"]  # oldest fetch first
    slow = fetches["slow"]
    assert slow.end.run_id == first.run_id  # not the "not due" skip of the newest run
    assert [e.kind for e in slow.events] == ["source-start", "request", "request", "source-end"]
    assert (slow.end.outcome, slow.end.items_new, slow.end.items_seen) == ("ok", 2, 30)
    assert slow.last_ok is not None and slow.last_ok.id == slow.end.id
    feed = fetches["feed"]
    assert feed.end.run_id == second.run_id and feed.end.outcome == "not-modified"
    assert feed.last_ok is not None  # the items it carries come from the fetch before
    assert (feed.last_ok.run_id, feed.last_ok.items_seen) == (first.run_id, 20)
    assert (fetches["broken"].end.outcome, fetches["broken"].last_ok) == ("failed", None)
    assert (fetches["keyless"].end.outcome, fetches["keyless"].end.reason) == (
        "skipped",
        "no API key",
    )
    assert [e.kind for e in fetches["keyless"].events] == ["source-start", "source-end"]


def test_pruning_spares_the_last_real_fetch_of_every_source(
    factory: sessionmaker[Session], session: Session
) -> None:
    record_run(
        factory, [SourceReport("slow", "ok", 2, 1, 30), SourceReport("feed", "ok", 4, 0, 20)]
    )
    for _ in range(KEEP_RUNS + 3):  # "slow" is not due for longer than the log is kept
        last = record_run(factory, [not_due("slow"), SourceReport("feed", "not-modified")])
    rows = events(session)
    assert len({e.run_id for e in rows if e.kind == "run-start"}) == KEEP_RUNS
    fetches = {f.source: f for f in sweep(session)}
    assert [e.kind for e in fetches["slow"].events] == ["source-start", "request", "source-end"]
    assert fetches["slow"].end.items_seen == 30
    assert fetches["feed"].end.run_id == last.run_id
    assert fetches["feed"].last_ok is not None and fetches["feed"].last_ok.items_seen == 20
    # nothing else of the pruned runs is left: 3 rows of "slow" + the last ok end of "feed"
    old = [e for e in rows if e.run_id not in {r.run_id for r in rows if r.kind == "run-start"}]
    assert sorted((e.source, e.kind) for e in old) == [
        ("feed", "source-end"),
        ("slow", "request"),
        ("slow", "source-end"),
        ("slow", "source-start"),
    ]
    assert latest_run_id(session) == last.run_id


def test_a_source_silent_for_a_week_leaves_the_sweep(
    factory: sessionmaker[Session], session: Session
) -> None:
    record_run(
        factory, [SourceReport("gone", "ok", 1, 0, 1)], ago=SWEEP_MAX_AGE + timedelta(hours=1)
    )
    record_run(
        factory, [SourceReport("here", "ok", 1, 0, 1)], ago=SWEEP_MAX_AGE - timedelta(hours=1)
    )
    assert [f.source for f in sweep(session)] == ["here"]
    assert sweep(session, now=utcnow() + timedelta(days=1)) == []


def test_a_broken_crawl_log_never_breaks_the_crawl(
    factory: sessionmaker[Session], session: Session
) -> None:
    session.execute(text("DROP TABLE trading_crawl_events"))
    session.commit()
    reports = crawl(factory)
    assert reports[0].status == "ok" and reports[0].new > 0
    assert session.scalars(select(NewsItem)).first() is not None
    assert "trading_crawl_events" not in inspect(session.get_bind()).get_table_names()


@dataclass
class Exploding:
    name: str = "exploding"
    kind: Kind = "news"
    min_interval: timedelta = timedelta(minutes=5)

    def fetch(self, client: PoliteClient, now: object) -> Batch:
        raise RuntimeError("parser blew up")


def test_run_end_is_written_even_when_a_source_raises(
    factory: sessionmaker[Session], session: Session
) -> None:
    with Web().client() as client:
        run_recorded(factory, [Exploding()], client, force=True)
    rows = events(session)
    assert rows[0].outcome == "forced"
    assert [e.kind for e in rows] == ["run-start", "source-start", "source-end", "run-end"]
    assert (rows[2].outcome, rows[2].reason) == ("failed", "parser blew up")
    assert client.listeners == []  # the recorder unhooked itself


# ------------------------------------------------------------------------------- API


def test_crawl_routes_need_login(anon: TestClient) -> None:
    assert anon.get("/api/trading/crawl/latest").status_code == 401
    assert anon.get("/api/trading/crawl/live").status_code == 401
    assert anon.get("/api/trading/crawl/sweep").status_code == 401


def test_latest_is_null_before_the_first_run(client: TestClient) -> None:
    r = client.get("/api/trading/crawl/latest")
    assert r.status_code == 200
    assert r.json() is None
    live = client.get("/api/trading/crawl/live").json()
    assert live == {"run_id": None, "running": False, "last_event_id": 0, "events": []}
    assert client.get("/api/trading/crawl/sweep").json() == {"sources": []}


def test_sweep_route_shows_real_fetches_and_hides_sources_that_are_off(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    record_run(
        factory,
        [
            SourceReport("alpha", "ok", 3, 1, 12),
            SourceReport("edgar", "ok", 1, 0, 4),  # off by default: not part of the sweep
            SourceReport("private", "failed", error="robots.txt disallows private.example.net/x"),
        ],
    )
    record_run(factory, [not_due("alpha"), not_due("edgar"), not_due("private")])
    body = client.get("/api/trading/crawl/sweep").json()
    assert [s["source"] for s in body["sources"]] == ["alpha", "private"]
    alpha, private = body["sources"]
    assert (alpha["outcome"], alpha["items_new"], alpha["items_updated"], alpha["items_seen"]) == (
        "ok",
        3,
        1,
        12,
    )
    assert alpha["last_ok_items"] == 12 and alpha["last_ok_at"] == alpha["fetched_at"]
    assert alpha["fetched_at"].endswith("Z") or alpha["fetched_at"].endswith("+00:00")
    assert [e["kind"] for e in alpha["events"]] == ["source-start", "request", "source-end"]
    assert {e["run_id"] for e in alpha["events"]} == {alpha["run_id"]}
    assert all("?" not in (e["path"] or "") for e in alpha["events"])
    assert (private["outcome"], private["reason"]) == ("skipped", "robots.txt")
    assert private["last_ok_at"] is None and private["last_ok_items"] is None


def test_latest_returns_the_newest_run(
    client: TestClient, factory: sessionmaker[Session], session: Session
) -> None:
    crawl(factory)
    first_run = events(session)[0].run_id
    crawl(factory)
    body = client.get("/api/trading/crawl/latest").json()
    assert body["run_id"] != first_run
    assert body["running"] is False
    assert body["force"] is False
    assert body["sources"] == ["alpha", "broken", "private"]
    assert body["finished_at"] is not None
    assert body["started_at"] <= body["finished_at"]
    kinds = [e["kind"] for e in body["events"]]
    assert kinds[0] == "run-start" and kinds[-1] == "run-end"
    assert {e["run_id"] for e in body["events"]} == {body["run_id"]}
    end = next(e for e in body["events"] if e["kind"] == "source-end")
    assert set(end) == {
        "id",
        "run_id",
        "ts",
        "kind",
        "source",
        "host",
        "path",
        "status",
        "outcome",
        "reason",
        "items_new",
        "items_updated",
        "items_seen",
        "duration_ms",
    }
    assert end["ts"].endswith("Z") or end["ts"].endswith("+00:00")


def test_live_returns_events_after_an_id(
    client: TestClient, factory: sessionmaker[Session], session: Session
) -> None:
    crawl(factory)
    ids = [e.id for e in events(session)]
    body = client.get("/api/trading/crawl/live", params={"after": ids[3]}).json()
    assert [e["id"] for e in body["events"]] == ids[4:]
    assert body["last_event_id"] == ids[-1]
    assert body["running"] is False
    empty = client.get("/api/trading/crawl/live", params={"after": ids[-1]}).json()
    assert empty["events"] == [] and empty["last_event_id"] == ids[-1]
    assert empty["run_id"] == body["run_id"]
    assert client.get("/api/trading/crawl/live", params={"after": -1}).status_code == 422


def test_live_while_a_source_is_being_fetched(
    client: TestClient, factory: sessionmaker[Session], session: Session
) -> None:
    """What the Spider page relies on when it follows a crawl: a source that is being fetched
    has only its ``source-start`` in the feed (so a slow source means polls with no events);
    its requests arrive in one poll together with its ``source-end``; a "not due" skip is a
    ``source-start`` and a ``source-end`` whose reason starts with ``min-interval``."""
    crawl(factory)  # an earlier run, so that "alpha" is not due in the next one
    seen = events(session)[-1].id
    recorder = CrawlRecorder(factory)
    recorder.start(["alpha", "slow"], force=False)
    recorder.source_started("alpha")
    recorder.source_finished(SourceReport("alpha", "skipped", next_due=utcnow()))
    recorder.source_started("slow")
    recorder.on_request(RequestRecord("slow.example.com", "/robots.txt", 200, "ok", 40))
    recorder.on_request(RequestRecord("slow.example.com", "/feed.xml", 200, "ok", 9000))

    def poll(after: int) -> dict[str, Any]:
        body: dict[str, Any] = client.get("/api/trading/crawl/live", params={"after": after}).json()
        return body

    def shape(body: dict[str, Any]) -> list[tuple[str, str]]:
        return [(e["kind"], e["source"]) for e in body["events"]]

    mid = poll(seen)
    assert mid["running"] is True and mid["run_id"] == recorder.run_id
    assert shape(mid) == [
        ("run-start", ""),
        ("source-start", "alpha"),
        ("source-end", "alpha"),
        ("source-start", "slow"),
    ]
    skip = mid["events"][2]
    assert skip["outcome"] == "skipped" and skip["reason"].startswith(NOT_DUE)
    cursor = mid["last_event_id"]
    assert cursor == mid["events"][-1]["id"]
    # Still fetching: nothing new, the cursor stays, the crawl is still running.
    again = poll(cursor)
    assert again["events"] == [] and again["last_event_id"] == cursor and again["running"] is True

    recorder.source_finished(SourceReport("slow", "ok", 2, 0, 5))
    done = poll(cursor)
    assert shape(done) == [("request", "slow"), ("request", "slow"), ("source-end", "slow")]
    assert done["running"] is True
    recorder.finish()
    end = poll(done["last_event_id"])
    assert shape(end) == [("run-end", "")] and end["running"] is False


def test_running_mid_run_then_done_then_stale(
    client: TestClient, factory: sessionmaker[Session], session: Session
) -> None:
    recorder = CrawlRecorder(factory)
    recorder.start(["alpha"], force=True)
    recorder.source_started("alpha")
    live = client.get("/api/trading/crawl/live").json()
    assert live["running"] is True and live["run_id"] == recorder.run_id
    latest = client.get("/api/trading/crawl/latest").json()
    assert latest["running"] is True and latest["finished_at"] is None and latest["force"] is True

    recorder.source_finished(SourceReport("alpha", "ok", 2, 1, 3))
    recorder.finish()
    assert client.get("/api/trading/crawl/live").json()["running"] is False
    assert client.get("/api/trading/crawl/latest").json()["finished_at"] is not None

    old = CrawlRecorder(factory, now=lambda: utcnow() - timedelta(minutes=20))
    old.start(["alpha"], force=False)  # started, never finished, silent for 20 minutes
    live = client.get("/api/trading/crawl/live").json()
    assert live["run_id"] == old.run_id and live["running"] is False
