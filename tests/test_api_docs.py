"""/docs, /redoc and /openapi.json need no login, so they exist only with HUB_API_DOCS=true."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homehub.app import create_app
from homehub.core.config import Settings
from tests.conftest import make_settings

PAGES = ["/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"]


@pytest.mark.parametrize("path", PAGES)
def test_api_docs_are_off_by_default(tmp_path: Path, path: str) -> None:
    # web_dist without an index.html: no web app, so nothing else answers these paths.
    settings = make_settings(tmp_path, web_dist=tmp_path)
    with TestClient(create_app(settings, eps=[])) as client:
        assert client.get(path).status_code == 404


def test_with_the_web_app_they_are_just_app_pages(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("the app")
    settings = make_settings(tmp_path, web_dist=tmp_path)
    with TestClient(create_app(settings, eps=[])) as client:
        assert [client.get(path).text for path in PAGES] == ["the app"] * len(PAGES)


def test_the_env_switch_turns_them_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUB_API_DOCS", "true")
    assert Settings(_env_file=None).api_docs
    with TestClient(create_app(make_settings(tmp_path), eps=[])) as client:
        assert client.get("/docs").status_code == 200
        assert "/api/health" in client.get("/openapi.json").json()["paths"]
