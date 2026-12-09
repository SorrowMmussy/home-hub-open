from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient

from homehub import cli, migrate
from homehub.app import create_app
from homehub.core.config import get_settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from tests.conftest import PASSWORD, USERNAME, make_settings

PEER = "10.0.0.5"  # the direct TCP peer, e.g. a reverse proxy


def _client(tmp_path: Path, **overrides: object) -> Iterator[TestClient]:
    settings = make_settings(tmp_path, login_rate_limit=2, **overrides)
    engine = make_engine(settings)
    migrate.upgrade(engine)
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()
    with TestClient(create_app(settings, eps=[]), client=(PEER, 50000)) as c:
        yield c


def _bad_login(c: TestClient, forwarded_for: str | None) -> int:
    headers = {"X-Forwarded-For": forwarded_for} if forwarded_for else {}
    body = {"username": USERNAME, "password": "wrong"}
    status: int = c.post("/api/auth/login", json=body, headers=headers).status_code
    return status


def test_default_ignores_x_forwarded_for(tmp_path: Path) -> None:
    # No trusted proxies: a spoofed header must not give an attacker a fresh bucket per request.
    c = next(_client(tmp_path))
    codes = [_bad_login(c, f"203.0.113.{i}") for i in range(3)]
    assert codes == [401, 401, 429]


def test_trusted_proxy_keys_limit_on_forwarded_client(tmp_path: Path) -> None:
    c = next(_client(tmp_path, trusted_proxies=PEER))
    assert [_bad_login(c, "203.0.113.7") for _ in range(2)] == [401, 401]
    assert _bad_login(c, "203.0.113.7") == 429  # same client is limited
    assert _bad_login(c, "203.0.113.8") == 401  # a different client is not


def test_trusted_proxy_cidr_and_untrusted_hops_are_skipped(tmp_path: Path) -> None:
    # Client-supplied leftmost value is spoofable: use the rightmost untrusted hop.
    c = next(_client(tmp_path, trusted_proxies="10.0.0.0/24"))
    chain = [f"{spoof}, 203.0.113.9, 10.0.0.7" for spoof in ("1.1.1.1", "2.2.2.2", "3.3.3.3")]
    assert [_bad_login(c, h) for h in chain] == [401, 401, 429]


def test_untrusted_peer_cannot_spoof_even_when_proxies_configured(tmp_path: Path) -> None:
    c = next(_client(tmp_path, trusted_proxies="192.0.2.1"))
    codes = [_bad_login(c, f"203.0.113.{i}") for i in range(3)]
    assert codes == [401, 401, 429]


def test_malformed_forwarded_header_falls_back_to_peer(tmp_path: Path) -> None:
    c = next(_client(tmp_path, trusted_proxies=PEER))
    codes = [_bad_login(c, f"not-an-ip-{i}") for i in range(3)]
    assert codes == [401, 401, 429]


def test_trusted_proxies_setting_parses_csv(tmp_path: Path) -> None:
    assert make_settings(tmp_path).trusted_proxies == []
    parsed = make_settings(tmp_path, trusted_proxies="10.0.0.1, 10.1.0.0/16").trusted_proxies
    assert parsed == ["10.0.0.1", "10.1.0.0/16"]


@pytest.mark.parametrize(
    ("env", "expected_proxy_headers", "expected_ips"),
    [(None, False, ""), ("10.0.0.1,172.16.0.0/12", True, "10.0.0.1,172.16.0.0/12")],
)
def test_serve_wires_trusted_proxies_into_uvicorn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: str | None,
    expected_proxy_headers: bool,
    expected_ips: str,
) -> None:
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    monkeypatch.delenv("HUB_TRUSTED_PROXIES", raising=False)
    if env:
        monkeypatch.setenv("HUB_TRUSTED_PROXIES", env)
    captured: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: captured.update(kw))
    get_settings.cache_clear()
    try:
        cli.main(["serve"])
    finally:
        get_settings.cache_clear()
    assert captured["proxy_headers"] is expected_proxy_headers
    assert captured["forwarded_allow_ips"] == expected_ips
