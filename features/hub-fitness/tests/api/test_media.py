"""Pictures, steps and video links through the Hub API.

The picture route serves only names the catalog knows, behind the login, cacheable for a year.
The exercise page carries the media; a video the link check found dead is left out.
"""

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import MEDIA_DIR
from homehub_fitness.services import media_status
from homehub_fitness.services.media_status import Verdict

API = "/api/fitness"
NOW = datetime(2026, 11, 30, 7, 30)


def _file(exercise_id: str = "back-squat") -> str:
    pic = default_catalog().media.items[exercise_id].image
    assert pic is not None
    return pic.file


def test_media_route_serves_a_known_picture(client: TestClient) -> None:
    r = client.get(f"{API}/media/exercises/{_file()}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content == (MEDIA_DIR / "exercises" / _file()).read_bytes()


def test_media_answer_is_cacheable(client: TestClient) -> None:
    r = client.get(f"{API}/media/exercises/{_file()}")
    assert "max-age=31536000" in r.headers["cache-control"]
    assert "immutable" in r.headers["cache-control"]
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "name",
    [
        "..%2f..%2fdata%2fexercises.json",
        "..%2fATTRIBUTION.json",
        "%2fetc%2fpasswd",
        "back-squat-00000000.png",
        "LICENSE",
        "exercises",
    ],
)
def test_media_route_serves_only_known_files(client: TestClient, name: str) -> None:
    r = client.get(f"{API}/media/exercises/{name}")
    assert r.status_code == 404
    assert r.headers.get("content-type", "").startswith("application/json")


def test_media_route_needs_login(anon: TestClient) -> None:
    assert anon.get(f"{API}/media/exercises/{_file()}").status_code == 401


def test_exercise_page_has_the_picture_steps_and_video(client: TestClient) -> None:
    body = client.get(f"{API}/exercises/back-squat").json()
    media = body["media"]
    assert media["image"]["url"] == f"{API}/media/exercises/{_file()}"
    assert (media["image"]["w"], media["image"]["h"]) == (1024, 512)
    assert media["image"]["of"] is None
    assert 3 <= len(media["steps"]) <= 6 and media["steps_review"] is True
    item = default_catalog().media.items["back-squat"]
    if item.video is not None:
        assert media["video"]["url"] == item.video.url
        assert media["video"]["channel"]
    # the picture link the page gives works
    assert client.get(media["image"]["url"]).status_code == 200


def test_borrowed_picture_says_whose(client: TestClient) -> None:
    media = client.get(f"{API}/exercises/bodyweight-reverse-lunge").json()["media"]
    assert media["image"]["of"]["id"] == "reverse-lunge"
    assert client.get(f"{API}/exercises/reverse-nordic").json()["media"]["image"] is None


def test_a_dead_video_is_hidden(client: TestClient, factory: sessionmaker[Session]) -> None:
    c = default_catalog()
    ex_id, vid = media_status.videos(c)[0]
    url = f"{API}/exercises/{ex_id}"
    assert client.get(url).json()["media"]["video"] is not None
    with factory() as db:
        media_status.apply(db, [Verdict(ex_id, vid, 404)], NOW)
        db.commit()
    assert client.get(url).json()["media"]["video"] is not None  # one 404 is not enough
    with factory() as db:
        media_status.apply(db, [Verdict(ex_id, vid, 404)], NOW)
        db.commit()
    assert client.get(url).json()["media"]["video"] is None
    with factory() as db:  # back again
        media_status.apply(db, [Verdict(ex_id, vid, 200)], NOW)
        db.commit()
    assert client.get(url).json()["media"]["video"] is not None


def test_credits_list_matches_the_file(client: TestClient) -> None:
    body = client.get(f"{API}/catalog/credits").json()
    rows = json.loads((MEDIA_DIR / "ATTRIBUTION.json").read_text(encoding="utf-8"))["items"]
    assert [r["file"] for r in body["items"]] == [r["file"] for r in rows]
    for got, row in zip(body["items"], rows, strict=True):
        for key in ("author", "source_url", "after_url", "licence", "licence_url", "changes"):
            assert got[key] == row.get(key)
        assert got["url"].endswith(row["file"])
    assert body["licence_url"] == "https://creativecommons.org/licenses/by-sa/4.0/"


def test_agent_media_reports_dead_and_unsure(
    anon: TestClient, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_AGENT_TOKEN", "s3cret-agent")
    url = f"{API}/agent/media"
    assert anon.get(url).status_code == 401
    assert anon.get(url, headers={"Authorization": "Bearer nope"}).status_code == 401
    headers = {"Authorization": "Bearer s3cret-agent"}
    first = anon.get(url, headers=headers).json()
    items = media_status.videos(default_catalog())
    assert first == {
        "videos": len(items), "alive": 0, "dead": [], "unsure": [], "checked_at": None,
    }  # fmt: skip
    (a, va), (b, vb), (c, vc) = items[:3]
    with factory() as db:
        verdicts = [Verdict(a, va, 404), Verdict(b, vb, 401), Verdict(c, vc, 200)]
        media_status.apply(db, verdicts, NOW)
        media_status.apply(db, [Verdict(a, va, 404)], NOW)
        db.commit()
    body = anon.get(url, headers=headers).json()
    assert body["dead"] == [a] and body["unsure"] == [b] and body["alive"] == 1
    assert body["checked_at"] == NOW.isoformat()
