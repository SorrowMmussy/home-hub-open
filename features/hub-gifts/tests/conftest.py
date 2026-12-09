from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from importlib.metadata import EntryPoint
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from PIL import Image
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from homehub_gifts import MIGRATIONS

# Synthetic people only: two Hub users who each plan gifts.
ALEX = "alex"
SAM = "sam"
PASSWORD = "correct horse battery"
TOKEN = "synthetic-agent-token"
EP = EntryPoint("gifts", "homehub_gifts:register", "homehub.modules")
API = "/api/gifts"
VILNIUS_NOON_NOV_29 = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)  # 12:00 in Vilnius (UTC+2)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        "cookie_secure": False,
        "login_rate_limit": 1000,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def seed(settings: Settings) -> None:
    engine = make_engine(settings)
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    with make_session_factory(engine)() as db:
        hashed = hash_password(PASSWORD)
        db.add_all(
            [User(username=ALEX, password_hash=hashed), User(username=SAM, password_hash=hashed)]
        )
        db.commit()
    engine.dispose()


class Clock:
    """Replaces ``rules.utcnow`` (aware UTC), so tests decide what time it is."""

    def __init__(self, start: datetime) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def set(self, moment: datetime) -> None:
        self.current = moment.astimezone(UTC)

    def advance(self, **delta: float) -> None:
        self.current += timedelta(**delta)


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HUB_AGENT_TOKEN", TOKEN)
    monkeypatch.setenv("GIFTS_DATA_DIR", str(tmp_path / "gifts-data"))
    for name in ("GIFTS_FAKE_TODAY", "HUB_ENV"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock(VILNIUS_NOON_NOV_29)
    monkeypatch.setattr("homehub_gifts.rules.utcnow", fake)
    return fake


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def app(settings: Settings, clock: Clock) -> FastAPI:
    seed(settings)
    return create_app(settings, eps=[EP])


def _login(app: FastAPI, username: str) -> Iterator[TestClient]:
    with TestClient(app) as client:
        response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
        assert response.status_code == 200
        yield client


@pytest.fixture
def anon(app: FastAPI) -> Iterator[TestClient]:
    """No session: a stranger."""
    with TestClient(app) as client:
        yield client


@pytest.fixture
def alex(app: FastAPI) -> Iterator[TestClient]:
    yield from _login(app, ALEX)


@pytest.fixture
def sam(app: FastAPI) -> Iterator[TestClient]:
    yield from _login(app, SAM)


@pytest.fixture
def db(settings: Settings, app: FastAPI) -> Iterator[Session]:
    engine = make_engine(settings)
    factory: sessionmaker[Session] = make_session_factory(engine)
    with factory() as session:
        yield session
    engine.dispose()


def bearer(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ------------------------------------------------------------------------------- builders


def make_calendar(client: TestClient, **over: Any) -> dict[str, Any]:
    body = {
        "title": "Advent for Robin",
        "recipient_name": "Robin",
        "start_date": "2026-12-01",
    } | over
    response = client.post(f"{API}/calendars", json=body)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


def patch_door(client: TestClient, calendar_id: int, day: int, **fields: Any) -> dict[str, Any]:
    response = client.patch(f"{API}/calendars/{calendar_id}/doors/{day}", json=fields)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


def picture(fmt: str = "JPEG", size: tuple[int, int] = (640, 480), gps: bool = False) -> bytes:
    """A synthetic picture. With ``gps`` it carries EXIF with a GPS position and a camera name."""
    image = Image.new("RGB", size, (200, 30, 40))
    out = BytesIO()
    if gps:
        exif = Image.Exif()
        exif[0x010F] = "SyntheticCam"  # Make
        exif[0x0112] = 6  # Orientation: rotated 90 degrees
        gps_ifd = exif.get_ifd(0x8825)
        gps_ifd[1] = "N"
        gps_ifd[2] = (54.0, 41.0, 13.0)
        gps_ifd[3] = "E"
        gps_ifd[4] = (25.0, 16.0, 47.0)
        image.save(out, fmt, exif=exif)
    else:
        image.save(out, fmt)
    return out.getvalue()


def upload(client: TestClient, calendar_id: int, data: bytes, day: int | None = None) -> Any:
    params = {"day": day} if day is not None else None
    return client.post(
        f"{API}/calendars/{calendar_id}/photos",
        content=data,
        params=params,
        headers={"Content-Type": "image/jpeg"},
    )


Vilnius = Callable[[int, int, int, int, int], datetime]


def vilnius(month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> datetime:
    """A moment in December/November 2026 on the Vilnius wall clock (EET, UTC+2 in winter)."""
    from zoneinfo import ZoneInfo

    return datetime(2026, month, day, hour, minute, second, tzinfo=ZoneInfo("Europe/Vilnius"))
