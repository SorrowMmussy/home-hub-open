"""Writing to the Hub database next to other writers (the web app, the spider, sleeve D's jobs).

The Hub's SQLite database runs in WAL mode: many readers, one writer at a time. A writer that
finds the write lock taken waits ``busy_timeout`` and then fails with "database is locked".
Two rules keep that from happening:

- **Short write transactions, no network inside one.** A write transaction holds the lock
  until it commits, so nothing slow (an HTTP request) may run while it is open.
  :class:`SessionCache` keeps HTTP validators in memory until the session commits, so a fetch
  never opens a write transaction by itself; :func:`holds_write_lock` lets a job check, before
  each request, that it holds none.
- **Take the lock up front, and retry.** :func:`retry_writes` makes a session take the write
  lock (``BEGIN IMMEDIATE``) before its first write of a transaction, and retries with a
  backoff when the lock is taken: nothing has been written yet at that point, so a retry is
  always safe. Once the lock is held, no later statement of the transaction can fail on it.

With pysqlite's default (legacy) transaction control, reads outside a write transaction run
in autocommit; the driver opens a transaction only before the first INSERT/UPDATE/DELETE.
"""

import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import ORMExecuteState, Session

from homehub_trading.http import CacheEntry
from homehub_trading.models import URL_MAX

log = logging.getLogger(__name__)
LOCK_TRIES = 6  # BEGIN IMMEDIATE attempts (each waits the connection's busy timeout first)
LOCK_WAIT = 2.0  # seconds before the second attempt, doubled after each one (2+4+8+16+32)
Sleep = Callable[[float], None]


def is_locked(error: BaseException) -> bool:
    """A write that failed because another connection holds the lock."""
    text = str(getattr(error, "orig", error)).lower()
    return isinstance(error, OperationalError) and (
        "database is locked" in text or "database is busy" in text
    )


def _driver(db: Session) -> Any:
    return db.connection().connection.driver_connection


def holds_write_lock(db: Session) -> bool:
    """Whether the session's connection holds SQLite's write lock (a write transaction is
    open). ``False`` on other databases and before the session has touched the database."""
    if not db.is_active or not db.in_transaction() or db.get_bind().dialect.name != "sqlite":
        return False
    return bool(getattr(_driver(db), "in_transaction", False))


def begin_write(
    db: Session, *, tries: int = LOCK_TRIES, wait: float = LOCK_WAIT, sleep: Sleep = time.sleep
) -> None:
    """Take the write lock now (``BEGIN IMMEDIATE``), retrying while another writer holds it.
    A no-op when the session holds it already and on other databases. Raises the last
    ``OperationalError`` when every try found the lock taken."""
    if db.get_bind().dialect.name != "sqlite" or holds_write_lock(db):
        return
    connection = db.connection()
    for attempt in range(tries):
        try:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            return
        except OperationalError as e:
            if not is_locked(e) or attempt == tries - 1:
                raise
            pause = wait * 2**attempt
            log.info("database is locked: write try %d of %d in %.0f s", attempt + 2, tries, pause)
            sleep(pause)


def retry_writes(
    db: Session, *, tries: int = LOCK_TRIES, wait: float = LOCK_WAIT, sleep: Sleep = time.sleep
) -> Session:
    """Make ``db`` take the write lock (with retries) before the first write of each of its
    transactions: before a flush and before an ORM ``UPDATE``/``DELETE``/``INSERT``."""

    def take(*_: object) -> None:
        begin_write(db, tries=tries, wait=wait, sleep=sleep)

    def statement(state: ORMExecuteState) -> None:
        if state.is_update or state.is_delete or state.is_insert:
            take()

    event.listen(db, "before_flush", take)
    event.listen(db, "do_orm_execute", statement)
    return db


class CacheRow(Protocol):
    url: str
    etag: str | None
    last_modified: str | None
    body: str | None
    status: int | None
    fetched_at: Any


class SessionCache:
    """HTTP validators (ETag, Last-Modified) and robots.txt bodies in a table, written when
    the session commits and dropped when it rolls back: a fetch that fails to store its data
    leaves its new ETag behind with it, and no request ever runs inside a write transaction
    the cache opened. Reads see what this session put and has not committed yet."""

    def __init__(self, db: Session, model: type[Any]) -> None:
        self.db, self.model = db, model
        self._pending: dict[str, CacheEntry] = {}
        event.listen(db, "before_commit", self._write)
        event.listen(db, "after_soft_rollback", self._drop)

    def get(self, url: str) -> CacheEntry | None:
        key = url[:URL_MAX]
        if key in self._pending:
            return self._pending[key]
        row = self.db.get(self.model, key)
        if row is None:
            return None
        return CacheEntry(
            row.url, row.etag, row.last_modified, row.body, row.status, row.fetched_at
        )

    def put(self, entry: CacheEntry) -> None:
        self._pending[entry.url[:URL_MAX]] = entry

    def _write(self, session: Session) -> None:
        pending, self._pending = self._pending, {}
        for key, entry in pending.items():
            row: CacheRow | None = session.get(self.model, key)
            if row is None:
                row = self.model(url=key)
                session.add(row)
            row.etag = (entry.etag or None) and entry.etag[:300]
            row.last_modified = (entry.last_modified or None) and entry.last_modified[:100]
            row.body = entry.body[:500_000] if entry.body is not None else None
            row.status = entry.status
            row.fetched_at = entry.fetched_at

    def _drop(self, *_: object) -> None:
        self._pending.clear()
