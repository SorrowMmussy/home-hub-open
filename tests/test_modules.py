from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from tests.conftest import PASSWORD, USERNAME, make_settings
from tests.fake_module import MIGRATIONS

GROUP = "homehub.modules"
FAKE = EntryPoint("fake", "tests.fake_module:register", GROUP)
BROKEN = EntryPoint("broken", "tests.fake_module:broken_register", GROUP)


def seed(settings: Settings, modules: dict[str, Path] | None = None) -> None:
    engine = make_engine(settings)
    migrate.upgrade(engine, modules)
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()


def test_loader_mounts_module_from_entry_point(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings, {"fake": MIGRATIONS})
    app = create_app(settings, eps=[FAKE])
    assert [(m.name, m.migrations) for m in app.state.modules] == [("fake", MIGRATIONS)]
    with TestClient(app) as client:
        assert client.get("/api/fake/ping").status_code == 401  # core auth applies
        client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert client.get("/api/fake/ping").json() == {"pong": USERNAME}


def test_disabled_module_is_skipped(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, modules_disabled=["fake"])
    seed(settings)
    app = create_app(settings, eps=[FAKE])
    assert app.state.modules == []
    with TestClient(app) as client:
        assert client.get("/api/fake/ping").status_code == 404


def test_disabled_list_comes_from_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_MODULES_DISABLED", "fake")
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'env.db'}")
    app = create_app(Settings(_env_file=None), eps=[FAKE])
    assert app.state.modules == []


def test_broken_module_does_not_take_down_core(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    app = create_app(settings, eps=[BROKEN, FAKE])
    assert [m.name for m in app.state.modules] == ["fake"]
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
