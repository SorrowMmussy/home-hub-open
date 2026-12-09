from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from homehub.core.config import Settings
from homehub.core.models import UserSession
from homehub.core.security import utcnow
from tests.conftest import PASSWORD, USERNAME


def login(client: TestClient, password: str = PASSWORD, username: str = USERNAME) -> int:
    body = {"username": username, "password": password}
    status: int = client.post("/api/auth/login", json=body).status_code
    return status


def test_login_success_sets_hardened_cookie(client: TestClient, settings: Settings) -> None:
    response = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["username"] == USERNAME
    assert "password" not in response.text
    cookie = response.headers["set-cookie"].lower()
    assert f"{settings.cookie_name}=" in cookie
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "secure" not in cookie.replace("samesite", "")  # test settings disable it
    assert client.get("/api/auth/me").json()["username"] == USERNAME


def test_cookie_secure_flag_follows_config(tmp_path: Path) -> None:
    from homehub import migrate
    from homehub.app import create_app
    from homehub.core.db import make_engine, make_session_factory
    from homehub.core.models import User
    from homehub.core.security import hash_password
    from tests.conftest import make_settings

    settings = make_settings(tmp_path, cookie_secure=True)
    engine = make_engine(settings)
    migrate.upgrade(engine)
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()
    with TestClient(create_app(settings, eps=[]), base_url="https://testserver") as c:
        response = c.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert "secure" in response.headers["set-cookie"].lower().replace("samesite", "")


def test_login_failures_are_indistinguishable(client: TestClient) -> None:
    wrong_password = client.post("/api/auth/login", json={"username": USERNAME, "password": "x"})
    unknown_user = client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    assert wrong_password.status_code == unknown_user.status_code == 401
    assert wrong_password.json() == unknown_user.json()
    assert "set-cookie" not in wrong_password.headers
    assert client.get("/api/auth/me").status_code == 401


def test_me_requires_login(client: TestClient) -> None:
    assert client.get("/api/auth/me").status_code == 401


def test_login_rate_limit(client: TestClient) -> None:
    statuses = [login(client, "wrong") for _ in range(10)]
    assert statuses == [401] * 10
    blocked = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


def test_session_expiry(client: TestClient) -> None:
    assert login(client) == 200
    assert client.get("/api/auth/me").status_code == 200
    factory = client.app.state.session_factory  # type: ignore[attr-defined]
    with factory() as db:
        db.execute(update(UserSession).values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert client.get("/api/auth/me").status_code == 401
    with factory() as db:
        assert db.scalar(select(UserSession)) is None  # expired row is purged


def test_logout_invalidates_session(client: TestClient, settings: Settings) -> None:
    assert login(client) == 200
    token = client.cookies[settings.cookie_name]
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    # Replaying the old cookie must fail: the session is gone server-side.
    client.cookies.set(settings.cookie_name, token)
    assert client.get("/api/auth/me").status_code == 401


def test_logout_without_session_is_harmless(client: TestClient) -> None:
    assert client.post("/api/auth/logout").status_code == 204


def test_stored_token_is_hashed(client: TestClient, settings: Settings) -> None:
    login(client)
    token = client.cookies[settings.cookie_name]
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        row = db.scalar(select(UserSession))
    assert row.token_hash != token
