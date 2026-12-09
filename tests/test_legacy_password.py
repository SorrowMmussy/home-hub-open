"""scrypt hashes from an older version keep working and are upgraded to Argon2."""

import base64
import hashlib

from homehub.core.security import hash_password, password_needs_rehash, verify_password


def _legacy_hash(password: str, salt: bytes = b"0123456789abcdef") -> str:
    n, r, p = 2**15, 8, 1
    digest = hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=32,
        maxmem=128 * n * r * (p + 2) + (1 << 20),
    )

    def enc(b: bytes) -> str:
        return base64.b64encode(b).decode("ascii")

    return f"scrypt${n}${r}${p}${enc(salt)}${enc(digest)}"


def test_legacy_scrypt_hash_verifies_and_needs_upgrade() -> None:
    stored = _legacy_hash("correct horse")
    assert verify_password(stored, "correct horse") is True
    assert verify_password(stored, "wrong") is False
    assert password_needs_rehash(stored) is True


def test_argon2_hash_is_unchanged() -> None:
    stored = hash_password("secret-pass")
    assert verify_password(stored, "secret-pass") is True
    assert verify_password(stored, "nope") is False
    assert password_needs_rehash(stored) is False


def test_unknown_user_and_garbage_are_rejected() -> None:
    assert verify_password(None, "anything") is False
    assert verify_password("scrypt$bad", "anything") is False
