"""SQLite writers wait for each other's lock instead of failing with "database is locked"."""

import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from homehub.core.db import make_engine
from tests.conftest import make_settings


def _hold_write_lock(tmp_path: Path, seconds: float) -> threading.Event:
    """Open a writer that holds the lock for ``seconds`` in a thread; return when locked."""
    holder = make_engine(make_settings(tmp_path))
    with holder.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS t (x INTEGER)"))
    locked = threading.Event()

    def run() -> None:
        with holder.begin() as conn:
            conn.execute(text("INSERT INTO t VALUES (1)"))
            locked.set()
            time.sleep(seconds)
        holder.dispose()

    threading.Thread(target=run, daemon=True).start()
    assert locked.wait(5)
    return locked


def test_pragmas_applied(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path, sqlite_busy_timeout_ms=12_345))
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 12_345
        assert conn.execute(text("PRAGMA synchronous")).scalar() == 1  # NORMAL
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"


def test_writer_waits_for_other_writer(tmp_path: Path) -> None:
    _hold_write_lock(tmp_path, seconds=1.0)
    waiter = make_engine(make_settings(tmp_path, sqlite_busy_timeout_ms=10_000))
    start = time.monotonic()
    with waiter.begin() as conn:
        conn.execute(text("INSERT INTO t VALUES (2)"))
    assert time.monotonic() - start >= 0.5  # it really waited
    with waiter.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM t")).scalar() == 2


def test_zero_timeout_fails_fast(tmp_path: Path) -> None:
    _hold_write_lock(tmp_path, seconds=1.0)
    impatient = make_engine(make_settings(tmp_path, sqlite_busy_timeout_ms=0))
    with pytest.raises(OperationalError, match="locked"), impatient.begin() as conn:
        conn.execute(text("INSERT INTO t VALUES (2)"))
