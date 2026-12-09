"""The weekly video link check.

YouTube is a fake on ``httpx.MockTransport``: no test reaches the network (the socket guard
stays on). Two 404s in a row hide a link; 401 and 403 keep it and report it; no answer gives no
verdict. The checker only ever asks the one oEmbed address.
"""

from dataclasses import replace
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot.handlers import media
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.config import FitnessConfig
from homehub_fitness.models import MediaStatus
from homehub_fitness.outbound import linkcheck
from homehub_fitness.services import group, media_status
from homehub_fitness.services.media_status import Verdict
from tests.bot.fake import FakeClock, make_harness

NOW = datetime(2026, 11, 30, 7, 30)
A, B, C = ("back-squat", "AAAAAAAAAAA"), ("plank", "BBBBBBBBBBB"), ("push-up", "CCCCCCCCCCC")


class FakeYouTube:
    """Answers oEmbed by video id from a table; records every request."""

    def __init__(self, codes: dict[str, int] | None = None, down: bool = False) -> None:
        self.codes = codes or {}
        self.down = down
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down", request=request)
        url = request.url.params.get("url", "")
        code = self.codes.get(url.rsplit("=", 1)[-1], 200)
        if code == 200:
            return httpx.Response(200, json={"title": "t", "author_name": "x"})
        return httpx.Response(code)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


def _check(yt: FakeYouTube, items: list[tuple[str, str]]) -> list[Verdict]:
    return linkcheck.check(items, yt.transport, sleep=lambda _s: None)


def _status(db: Session) -> dict[str, MediaStatus]:
    return {r.exercise_id: r for r in db.scalars(select(MediaStatus))}


def test_linkcheck_only_calls_the_oembed_host() -> None:
    yt = FakeYouTube()
    slept: list[float] = []
    linkcheck.check([A, B, ("x", "../../evil"), C], yt.transport, sleep=slept.append)
    assert len(yt.requests) == 3  # the bad id is never asked about
    for r in yt.requests:
        assert (r.url.scheme, r.url.host, r.url.path) == ("https", "www.youtube.com", "/oembed")
        assert r.url.params["url"].startswith("https://www.youtube.com/watch?v=")
        assert r.url.params["format"] == "json"
        assert "cookie" not in r.headers and "authorization" not in r.headers
    assert slept == [1.0, 1.0]  # one request a second


def test_linkcheck_does_not_follow_a_redirect() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.youtube.com"
        return httpx.Response(302, headers={"location": "https://elsewhere.example/"})

    got = linkcheck.check([A], httpx.MockTransport(handle), sleep=lambda _s: None)
    assert got == [Verdict(*A, 302)]


def test_linkcheck_two_404s_hide_the_link(factory: sessionmaker[Session]) -> None:
    yt = FakeYouTube({A[1]: 404})
    with factory() as db:
        media_status.apply(db, _check(yt, [A, B]), NOW)
        row = _status(db)[A[0]]
        assert (row.ok, row.fails, row.code) == (None, 1, 404)  # once: not yet
        media_status.apply(db, _check(yt, [A, B]), NOW + timedelta(days=7))
        row = _status(db)[A[0]]
        assert (row.ok, row.fails) == (False, 2)
        assert _status(db)[B[0]].ok is True
        yt.codes[A[1]] = 200  # it came back
        media_status.apply(db, _check(yt, [A]), NOW + timedelta(days=14))
        assert (_status(db)[A[0]].ok, _status(db)[A[0]].fails) == (True, 0)


def test_a_404_between_two_200s_hides_nothing(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        for code in (200, 404, 200, 404):
            media_status.apply(db, [Verdict(*A, code)], NOW)
        assert _status(db)[A[0]].ok is True  # 404s must come in a row


def test_linkcheck_401_keeps_it_and_reports_unsure(factory: sessionmaker[Session]) -> None:
    yt = FakeYouTube({A[1]: 401, B[1]: 403})
    with factory() as db:
        counts = media_status.apply(db, _check(yt, [A, B]), NOW)
        assert counts["unsure"] == 2
        rows = _status(db)
        assert rows[A[0]].ok is None and rows[B[0]].ok is None
        assert rows[A[0]].code == 401 and rows[B[0]].code == 403


def test_linkcheck_network_error_gives_no_verdict(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        media_status.apply(db, [Verdict(*A, 404), Verdict(*A, 404)], NOW)
        assert _status(db)[A[0]].ok is False
        verdicts = _check(FakeYouTube(down=True), [A, B])
        assert verdicts == [Verdict(*A, None), Verdict(*B, None)]
        counts = media_status.apply(db, [*verdicts, Verdict(*C, 500), Verdict(*C, 429)], NOW)
        assert counts["none"] == 4
        rows = _status(db)
        assert set(rows) == {A[0]} and rows[A[0]].ok is False  # nothing changed


def test_a_new_video_id_starts_afresh(factory: sessionmaker[Session]) -> None:
    c = default_catalog()
    ex_id, vid = media_status.videos(c)[0]
    with factory() as db:
        media_status.apply(db, [Verdict(ex_id, "ZZZZZZZZZZZ", 404)] * 2, NOW)  # an old video
        assert media_status.dead_ids(db, c) == set()  # not the catalog's video now
        assert not media_status.is_dead(db, c, ex_id)
        media_status.apply(db, [Verdict(ex_id, vid, 404)], NOW)
        row = _status(db)[ex_id]
        assert (row.video_id, row.fails, row.ok) == (vid, 1, None)


def test_linkcheck_is_off_by_default(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert FitnessConfig().linkcheck == "off"
    assert FitnessConfig.from_env({}).linkcheck == "off"
    assert FitnessConfig.from_env({"HUB_FITNESS_LINKCHECK": "on"}).linkcheck == "on"
    with pytest.raises(ValueError, match="LINKCHECK"):
        FitnessConfig.from_env({"HUB_FITNESS_LINKCHECK": "yes"})
    h = make_harness(factory, FakeClock(datetime(2026, 11, 30, 3, 30)))  # Monday 05:30 Vilnius
    called: list[object] = []

    def fake(*a: object, **k: object) -> list[Verdict]:
        called.append(a)
        return []

    monkeypatch.setattr(linkcheck, "check", fake)
    h.step(3)
    assert called == []
    with factory() as db:
        assert group.get_state(db, media.STATE) is None


def test_weekly_job_checks_in_batches_once_a_week(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeClock(datetime(2026, 11, 30, 0, 30))  # Monday 02:30 in Vilnius: too early
    h = make_harness(factory, clock)
    rt = h.runner.runtime
    h.runner.bot.runtime = replace(rt, config=replace(rt.config, linkcheck="on"))
    asked: list[list[tuple[str, str]]] = []

    def fake(items: list[tuple[str, str]], *a: object, **k: object) -> list[Verdict]:
        asked.append(list(items))
        return [Verdict(e, v, 200) for e, v in items]

    monkeypatch.setattr(linkcheck, "check", fake)
    h.runner.cycle_jobs()
    assert asked == []
    clock._now = datetime(2026, 11, 30, 2, 0)  # 04:00 in Vilnius
    total = len(media_status.videos(default_catalog()))
    runs = 0
    while not h.runner.memory.get(media.STATE) and runs < 100:
        h.runner.cycle_jobs()
        runs += 1
    assert all(len(batch) <= media.BATCH for batch in asked)
    assert sum(len(b) for b in asked) == total
    with factory() as db:
        assert len(_status(db)) == total
        state = group.get_state(db, media.STATE)
        assert state is not None and state.value["done"] is True
    before = len(asked)
    h.runner.cycle_jobs()  # the same week: nothing more
    h.runner.memory.clear()  # a restarted bot reads the state row
    h.runner.cycle_jobs()
    assert len(asked) == before
    clock._now = datetime(2026, 12, 7, 2, 0)  # next Monday: again
    h.runner.cycle_jobs()
    assert len(asked) == before + 1
