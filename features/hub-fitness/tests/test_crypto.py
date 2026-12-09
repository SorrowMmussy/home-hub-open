"""Sealing journal notes and photos. Keys are made here."""

from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.__main__ import main
from homehub_fitness.bot.runner import Runner
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.config import FitnessConfig
from homehub_fitness.crypto import (
    DecryptError,
    Keyring,
    MasterKeyError,
    keyring_for,
    new_key_text,
    parse_key,
    read_key_file,
)
from homehub_fitness.models import JournalNote, Photo
from homehub_fitness.runtime import Runtime
from homehub_fitness.services import journal, members, photos
from tests.bot.fake import FakeClock, FakeTelegram
from tests.conftest import TODAY

NOW = datetime(2026, 11, 30, 9)


def _key() -> bytes:
    return parse_key(new_key_text())


def test_seal_and_open() -> None:
    keys = Keyring(_key())
    blob = keys.seal(7, "journal", b"slept badly")
    assert blob[:4] == b"HFB\x01" and b"slept" not in blob
    assert keys.open(7, "journal", blob) == b"slept badly"
    assert keys.blob_key_id(blob) == keys.current_id and len(keys.current_id) == 16
    assert keys.seal(7, "journal", b"x") != keys.seal(7, "journal", b"x")  # a fresh nonce
    with pytest.raises(DecryptError):
        keys.open(7, "caption", blob)  # another kind
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(DecryptError):
        keys.open(7, "journal", tampered)
    with pytest.raises(DecryptError):
        Keyring(_key()).open(7, "journal", blob)  # another key
    with pytest.raises(ValueError, match="unknown sealed kind"):
        keys.seal(7, "notes", b"x")


def test_blob_of_one_member_does_not_open_for_another() -> None:
    keys = Keyring(_key())
    blob = keys.seal(1_000_001, "photo", b"jpeg")
    with pytest.raises(DecryptError):
        keys.open(1_000_002, "photo", blob)


def test_key_files(tmp_path: Path) -> None:
    with pytest.raises(MasterKeyError) as missing:
        read_key_file(tmp_path / "nope")
    assert missing.value.reason == "missing"
    bad = tmp_path / "bad"
    bad.write_text("not base64 at all!")
    with pytest.raises(MasterKeyError) as invalid:
        read_key_file(bad)
    assert invalid.value.reason == "invalid"
    short = tmp_path / "short"
    short.write_text("c2hvcnQ=")
    with pytest.raises(MasterKeyError):
        read_key_file(short)
    good = tmp_path / "good"
    good.write_text(new_key_text() + "\n")
    assert len(read_key_file(good)) == 32
    config = FitnessConfig(data_key_file=tmp_path / "later")
    with pytest.raises(MasterKeyError):
        keyring_for(config)
    (tmp_path / "later").write_text(new_key_text())  # a key that appears later is found
    assert keyring_for(config) is keyring_for(config)


def _runtime(factory: sessionmaker[Session], folder: Path, current: Path, *old: Path) -> Runtime:
    config = FitnessConfig(
        plan_iterations=30, data_key_file=current, data_key_old_files=old, data_dir=folder
    )
    return Runtime(config, default_catalog(), factory)


def test_key_rotation_reseals(
    factory: sessionmaker[Session], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, new = tmp_path / "old.key", tmp_path / "new.key"
    old.write_text(new_key_text())
    new.write_text(new_key_text())
    data = tmp_path / "data"
    before = _runtime(factory, data, old)
    with factory() as db:
        member = members.create_telegram(db, tg_user_id=11, display_name="Ann", now=NOW)
        ctx = before.ctx_for(db, member.id, today=TODAY, now=lambda: NOW)
        journal.add(ctx, TODAY, "first note", (1, 1))
        _, path = photos.store(ctx, TODAY, b"jpeg bytes", "u1", "week 1")
        db.commit()
        member_id, first_file = member.id, path
    assert first_file is not None
    # The rotation: the new key current, the old one still opens; `reseal` moves everything on.
    monkeypatch.setenv("HUB_FITNESS_DATA_KEY_FILE", str(new))
    monkeypatch.setenv("HUB_FITNESS_DATA_KEY_OLD_FILES", str(old))
    monkeypatch.setenv("HUB_FITNESS_DATA_DIR", str(data))
    monkeypatch.setenv("HUB_DATABASE_URL", str(factory.kw["bind"].url))
    assert main(["reseal"]) == 0
    assert not first_file.exists()  # the old sealed file is gone after the commit
    after = _runtime(factory, data, new)  # the old key is no longer needed
    new_id = Keyring.from_files(new).current_id
    with factory() as db:
        ctx = after.ctx_for(db, member_id, today=TODAY, now=lambda: NOW)
        notes = db.scalars(select(JournalNote)).all()
        assert [n.key_id for n in notes] == [new_id]
        assert journal.text_of(ctx, notes[0]) == "first note"
        (photo,) = db.scalars(select(Photo)).all()
        assert photo.key_id == new_id
        assert photos.read(ctx, photo) == b"jpeg bytes"
        assert photos.caption_of(ctx, photo) == "week 1"
    assert main(["reseal"]) == 0  # nothing left to do: the same answer again


def test_missing_key_stops_the_bot_and_locks_only_sealed_routes(
    factory: sessionmaker[Session], tmp_path: Path, ready: TestClient
) -> None:
    # The bot: no key, no start (and so no getUpdates, nothing read or written).
    clock = FakeClock()
    tg = FakeTelegram(clock)
    runtime = _runtime(factory, tmp_path / "data", tmp_path / "no-such-key")
    runner = Runner(runtime, tg.client, clock, poll_timeout=0)
    assert runner.start(tries=1) is False
    assert runner.run(cycles=3) == 0
    assert tg.calls == []
    # The Hub: every route works without the key, the export too while nothing is sealed.
    (tmp_path / "fitness-data.key").unlink()  # the web app's key (tests/conftest.py: app)
    assert ready.get("/api/fitness/today").status_code == 200
    assert ready.get("/api/fitness/export").status_code == 200
    with factory() as db:  # a note the bot sealed with its key
        blob = Keyring(_key()).seal(1, "journal", b"note")
        db.add(JournalNote(user_id=1, date=date(2026, 11, 30), body=blob, key_id="0" * 16))
        db.commit()
    locked = ready.get("/api/fitness/export")
    assert locked.status_code == 503 and locked.json()["detail"]["code"] == "locked"
    assert ready.get("/api/fitness/workouts").status_code == 200
    assert ready.get("/api/fitness/progress").status_code == 200
