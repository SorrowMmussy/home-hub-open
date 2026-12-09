import pytest
from pydantic import SecretStr

from homehub.core.config import Settings
from homehub.core.security import hash_password, password_needs_rehash, verify_password


def test_password_round_trip() -> None:
    hashed = hash_password("s3cret-passphrase")
    assert hashed.startswith("$argon2id$")
    assert hashed != "s3cret-passphrase"
    assert verify_password(hashed, "s3cret-passphrase")
    assert not verify_password(hashed, "wrong")
    assert not password_needs_rehash(hashed)


def test_hashes_are_salted() -> None:
    assert hash_password("same") != hash_password("same")


def test_unknown_user_never_verifies() -> None:
    assert not verify_password(None, "homehub-dummy-password")


def test_garbage_hash_does_not_verify() -> None:
    assert not verify_password("not-a-hash", "x")


def test_settings_do_not_leak_database_password() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr("postgresql://hub:hunter2@db/hub"),
    )
    assert "hunter2" not in repr(settings)
    assert "hunter2" not in str(settings.safe_summary())


def test_disabled_modules_parsed_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUB_MODULES_DISABLED", "budget, tasks")
    assert Settings(_env_file=None).modules_disabled == ["budget", "tasks"]
