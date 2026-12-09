"""Password hashing (Argon2id) and time helpers."""

import base64
import binascii
import hashlib
import hmac
from datetime import UTC, datetime

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters.
# Verified against when the user does not exist, so timing does not reveal valid names.
_DUMMY_HASH = _hasher.hash("homehub-dummy-password")


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (SQLite does not keep time zones)."""
    return datetime.now(UTC).replace(tzinfo=None)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


LEGACY_PREFIX = "scrypt$"


def _verify_legacy_scrypt(stored: str, password: str) -> bool:
    """Check an scrypt hash from an older version (``scrypt$N$r$p$salt_b64$hash_b64``)."""
    parts = stored.strip().split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = (int(x) for x in parts[1:4])
        salt = base64.b64decode(parts[4].encode("ascii"), validate=True)
        digest = base64.b64decode(parts[5].encode("ascii"), validate=True)
    except (ValueError, binascii.Error):
        return False
    if n < 2 or n & (n - 1) or r < 1 or p < 1 or not salt or not digest:
        return False
    candidate = hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=len(digest),
        maxmem=128 * n * r * (p + 2) + (1 << 20),
    )
    return hmac.compare_digest(candidate, digest)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Check a password. Pass ``None`` for an unknown user to spend the same time.

    scrypt hashes from an older version are still accepted; ``password_needs_rehash`` marks them
    so the next successful login stores an Argon2 hash instead.
    """
    if password_hash is not None and password_hash.startswith(LEGACY_PREFIX):
        return _verify_legacy_scrypt(password_hash, password)
    try:
        matches = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return matches and password_hash is not None


def password_needs_rehash(password_hash: str) -> bool:
    if password_hash.startswith(LEGACY_PREFIX):
        return True
    return _hasher.check_needs_rehash(password_hash)
