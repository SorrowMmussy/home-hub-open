"""Fixtures: the real core app factory on a temporary SQLite file, with the trading module.

Tests never touch the network: HTTP goes through ``httpx.MockTransport`` (see helpers.Web) and
the manual-run endpoint gets a fake runner.
"""

import hashlib
import os
import shutil
from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading import MIGRATIONS

USERNAME = "alice"
PASSWORD = "correct horse battery"
TRADING = EntryPoint("trading", "homehub_trading:register", "homehub.modules")


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Keep test temp files off ``/tmp``: it may be a small tmpfs with a quota,
    and when it fills every fixture fails with ``OSError: [Errno 122] Disk quota exceeded``.

    Runs before pytest builds its temp factory. ``--basetemp`` still wins. One folder per
    checkout (pytest wipes it at the start of each run), removed again after a green run.
    """
    if config.option.basetemp is None:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        key = hashlib.sha256(str(config.rootpath).encode()).hexdigest()[:12]
        own = cache / "hub-trading-pytest" / key
        own.parent.mkdir(parents=True, exist_ok=True)
        config.option.basetemp = str(own)
        config.stash[_OWN_BASETEMP] = own


_OWN_BASETEMP = pytest.StashKey[Path]()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    own = session.config.stash.get(_OWN_BASETEMP, None)
    if own is not None and exitstatus == 0:
        shutil.rmtree(own, ignore_errors=True)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        "cookie_secure": False,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def prepare_database(settings: Settings, with_trading: bool = True) -> None:
    engine = make_engine(settings)
    migrate.upgrade(engine, {"trading": MIGRATIONS} if with_trading else None)
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[bool] = []

    def __call__(self, force: bool) -> object:
        self.calls.append(force)
        return []


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("template")
    prepare_database(make_settings(folder))
    return folder / "test.db"


@pytest.fixture
def settings(tmp_path: Path, template_db: Path) -> Settings:
    shutil.copyfile(template_db, tmp_path / "test.db")
    return make_settings(tmp_path)


@pytest.fixture
def factory(settings: Settings) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(settings)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def session(factory: sessionmaker[Session]) -> Iterator[Session]:
    with factory() as db:
        yield db


@pytest.fixture
def runner() -> FakeRunner:
    return FakeRunner()


@pytest.fixture
def app(settings: Settings, runner: FakeRunner) -> FastAPI:
    application = create_app(settings, eps=[TRADING])
    application.state.trading_runner = runner
    return application


@pytest.fixture
def anon(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client(anon: TestClient) -> TestClient:
    response = anon.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert response.status_code == 200
    return anon
