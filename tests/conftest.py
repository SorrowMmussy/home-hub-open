from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password

USERNAME = "alice"
PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def _no_repo_web_build(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Tests must not change with a local ``pnpm build``: the default dist is a missing folder.
    Tests that want the web app pass ``web_dist`` (see tests/test_web.py)."""
    monkeypatch.setattr("homehub.web.DEFAULT_DIST", tmp_path / "no-web-dist")


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    from pydantic import SecretStr

    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        "cookie_secure": False,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    engine = make_engine(settings)
    migrate.upgrade(engine)
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()
    with TestClient(create_app(settings, eps=[])) as test_client:
        yield test_client
