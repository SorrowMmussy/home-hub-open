"""Sealing at rest: AES-256-GCM, a key per kind derived from one master key.

Blob layout (version 1)::

    b"HFB" | 0x01 | key id (8 bytes) | nonce (12 bytes) | ciphertext + GCM tag (16 bytes)

- The master key is 32 random bytes, base64 in a file (a container secret, for example,
  ``HUB_FITNESS_DATA_KEY_FILE``; keep a copy somewhere safe).
- Each kind (``journal``, ``photo``, ``caption``, and ``email``: a member's mail
  address) gets its own key: HKDF-SHA256 over the master key with
  ``info = b"homehub-fitness/v1/<kind>"``.
- The nonce is 96 random bits per blob. The AAD is ``"<member_id>|<kind>"``, so a blob copied to
  another member, or used as another kind, does not open.
- The key id (8 bytes of a SHA-256 over the master key) names the master key that sealed a
  blob; it is also kept in each row's ``key_id`` column. A keyring with old keys
  (``HUB_FITNESS_DATA_KEY_OLD_FILES``) still opens old blobs while ``reseal`` moves them on.

Weights, sets and profiles stay plain (the engine queries them); the consent text says so. The
key is never in the database or the backups: a lost key means the journal and photos are gone.
Nothing here logs, and errors carry no data.
"""

import base64
import binascii
import hashlib
import hmac
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from homehub_fitness.config import FitnessConfig

MAGIC = b"HFB"
FORMAT = 1
KEY_ID_LEN = 8
NONCE_LEN = 12
TAG_LEN = 16
HEADER_LEN = len(MAGIC) + 1 + KEY_ID_LEN + NONCE_LEN
INFO_PREFIX = b"homehub-fitness/v1/"
MAC_PREFIX = b"homehub-fitness/mac/v1/"  # HKDF info of a check key (Keyring.mac)
KINDS = frozenset({"journal", "photo", "caption", "email"})


class MasterKeyError(Exception):
    """The data key is missing, unreadable or not 32 bytes of base64. ``reason`` is a code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DecryptError(Exception):
    """A blob does not open: wrong key, wrong member or kind (AAD), or tampered."""


def aad(member_id: int, kind: str) -> bytes:
    return f"{member_id}|{kind}".encode()


def key_id(master: bytes) -> bytes:
    return hashlib.sha256(b"homehub-fitness/key-id\x00" + master).digest()[:KEY_ID_LEN]


def parse_key(text: str) -> bytes:
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise MasterKeyError("invalid") from None
    if len(raw) != 32:
        raise MasterKeyError("invalid")
    return raw


def read_key_file(path: Path) -> bytes:
    try:
        text = path.read_text(encoding="ascii")
    except FileNotFoundError:
        raise MasterKeyError("missing") from None
    except (OSError, UnicodeDecodeError):
        raise MasterKeyError("unreadable") from None
    return parse_key(text)


def new_key_text() -> str:
    """A fresh master key as base64 (tests; production uses ``openssl rand -base64 32``)."""
    return base64.b64encode(os.urandom(32)).decode()


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown sealed kind {kind!r}")
    return kind


@dataclass
class _Master:
    secret: bytes
    kid: bytes
    derived: dict[str, AESGCM] = field(default_factory=dict)

    def aead(self, kind: str) -> AESGCM:
        if kind not in self.derived:
            hkdf = HKDF(
                algorithm=hashes.SHA256(), length=32, salt=None, info=INFO_PREFIX + kind.encode()
            )
            self.derived[kind] = AESGCM(hkdf.derive(self.secret))
        return self.derived[kind]

    def mac(self, purpose: str, data: bytes) -> str:
        hkdf = HKDF(
            algorithm=hashes.SHA256(), length=32, salt=None, info=MAC_PREFIX + purpose.encode()
        )
        return hmac.new(hkdf.derive(self.secret), data, hashlib.sha256).hexdigest()


class Keyring:
    """The current master key (seals and opens) and older ones (open only, for a rotation)."""

    def __init__(self, current: bytes, old: Sequence[bytes] = ()) -> None:
        self._current = _Master(current, key_id(current))
        self._all = {self._current.kid: self._current}
        for secret in old:
            master = _Master(secret, key_id(secret))
            self._all.setdefault(master.kid, master)

    @classmethod
    def from_files(cls, current: Path, old: Sequence[Path] = ()) -> "Keyring":
        return cls(read_key_file(current), [read_key_file(p) for p in old])

    @property
    def current_id(self) -> str:
        """The current key's id as 16 hex characters (the ``key_id`` columns)."""
        return self._current.kid.hex()

    def seal(self, member_id: int, kind: str, plaintext: bytes) -> bytes:
        nonce = os.urandom(NONCE_LEN)
        body = self._current.aead(_kind(kind)).encrypt(nonce, plaintext, aad(member_id, kind))
        return MAGIC + bytes([FORMAT]) + self._current.kid + nonce + body

    def open(self, member_id: int, kind: str, blob: bytes) -> bytes:
        if len(blob) < HEADER_LEN + TAG_LEN or blob[:3] != MAGIC or blob[3] != FORMAT:
            raise DecryptError("not a sealed blob")
        master = self._all.get(blob[4 : 4 + KEY_ID_LEN])
        if master is None:
            raise DecryptError("sealed with an unknown key")
        nonce = blob[4 + KEY_ID_LEN : HEADER_LEN]
        try:
            return master.aead(_kind(kind)).decrypt(nonce, blob[HEADER_LEN:], aad(member_id, kind))
        except InvalidTag:
            raise DecryptError("blob does not open") from None

    def mac(self, purpose: str, data: bytes) -> str:
        """HMAC-SHA256 of ``data`` with a key made from the current master key for
        ``purpose`` (hex). For a stored check value that must not give its input back, such as
        a short code."""
        return self._current.mac(purpose, data)

    def mac_matches(self, purpose: str, data: bytes, expected: str) -> bool:
        """Does ``expected`` match :meth:`mac` under any key of the ring (a rotation keeps a
        live value working)? Constant time per key."""
        return any(hmac.compare_digest(m.mac(purpose, data), expected) for m in self._all.values())

    @staticmethod
    def blob_key_id(blob: bytes) -> str:
        return blob[4 : 4 + KEY_ID_LEN].hex() if len(blob) >= HEADER_LEN else ""

    def reseal(self, member_id: int, kind: str, blob: bytes) -> bytes | None:
        """The blob sealed with the current key, or None when it already is."""
        if blob[4 : 4 + KEY_ID_LEN] == self._current.kid:
            return None
        return self.seal(member_id, kind, self.open(member_id, kind, blob))


@lru_cache(maxsize=8)
def _cached(current: Path, old: tuple[Path, ...]) -> Keyring:
    return Keyring.from_files(current, old)


def keyring_for(config: FitnessConfig) -> Keyring:
    """The keyring of ``HUB_FITNESS_DATA_KEY_FILE`` (and ``_OLD_FILES``), read once per process.

    Raises :class:`MasterKeyError` when a file is missing or bad (never cached, so a key that
    appears later is found). A rotation swaps the files and restarts the processes.
    """
    return _cached(config.data_key_file, tuple(config.data_key_old_files))
