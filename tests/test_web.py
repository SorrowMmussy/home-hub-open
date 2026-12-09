import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homehub.app import create_app
from tests.conftest import make_settings

INDEX = "<!doctype html><title>Home Hub</title><div id=root></div>"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX)
    (folder / "assets" / "app-abc123.js").write_text("console.log(1)")
    (folder / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("top secret")
    return folder


@pytest.fixture
def web_client(tmp_path: Path, dist: Path) -> Iterator[TestClient]:
    settings = make_settings(tmp_path, web_dist=dist)
    with TestClient(create_app(settings, eps=[])) as client:
        yield client


def test_index_is_served_at_root(web_client: TestClient) -> None:
    response = web_client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == INDEX
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/login", "/budget/2026/11", "/some/deep/client/route"])
def test_client_routes_fall_back_to_index(web_client: TestClient, path: str) -> None:
    response = web_client.get(path)
    assert response.status_code == 200
    assert response.text == INDEX


def test_unknown_api_path_is_json_404(web_client: TestClient) -> None:
    for method in ("get", "post", "delete"):
        response = getattr(web_client, method)("/api/unknown")
        assert response.status_code == 404
        assert response.headers["content-type"].startswith("application/json")
        assert response.json() == {"detail": "Not Found"}


def test_api_routes_still_win(web_client: TestClient) -> None:
    assert web_client.get("/api/health").json()["status"] == "ok"
    assert web_client.get("/api/auth/me").status_code == 401


def test_assets_are_cached_forever_and_root_files_served(web_client: TestClient) -> None:
    asset = web_client.get("/assets/app-abc123.js")
    assert asset.status_code == 200
    assert "immutable" in asset.headers["cache-control"]
    assert web_client.get("/assets/missing.js").status_code == 404
    assert web_client.get("/favicon.svg").text == "<svg/>"


def test_path_traversal_does_not_leak_files(web_client: TestClient) -> None:
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt"):
        response = web_client.get(path)
        assert "top secret" not in response.text


def test_missing_dist_skips_serving_and_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = make_settings(tmp_path, web_dist=tmp_path / "nope")
    with caplog.at_level(logging.WARNING, logger="homehub.web"):
        app = create_app(settings, eps=[])
    assert "web UI not served" in caplog.text
    with TestClient(app) as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/health").status_code == 200
