"""Alembic environment. The engine is handed over by ``homehub.migrate``.

On SQLite every run follows SQLite's own recipe for schema changes: foreign keys off (so a batch
rebuild of a table that others reference does not fail on ``DROP TABLE`` or cascade into its
children), one transaction, then ``PRAGMA foreign_key_check``. Only violations the run added fail
it; an old one must not block every later migration. Row contents never reach the error.
"""

from alembic import context
from sqlalchemy import Connection, Engine

config = context.config
engine = config.attributes["engine"]
assert isinstance(engine, Engine)  # noqa: S101


def _fk_violations(connection: Connection) -> set[tuple[object, ...]]:
    return {tuple(row) for row in connection.exec_driver_sql("PRAGMA foreign_key_check")}


def _run(connection: Connection, *, batch: bool) -> None:
    context.configure(connection=connection, target_metadata=None, render_as_batch=batch)
    with context.begin_transaction():
        context.run_migrations()


if engine.dialect.name == "sqlite":
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")  # must run outside a transaction
        connection.commit()
        try:
            before = _fk_violations(connection)
            connection.commit()
            with connection.begin():
                # pysqlite opens its transaction only before the first INSERT/UPDATE/DELETE, so
                # DDL ahead of it would commit on its own. An explicit BEGIN makes the whole run
                # one transaction: a failed migration leaves no half-built table behind.
                connection.exec_driver_sql("BEGIN")
                _run(connection, batch=True)
                new = _fk_violations(connection) - before
                if new:
                    table = sorted(new, key=str)[0][0]
                    raise RuntimeError(
                        f"migration left {len(new)} broken foreign keys (table {table})"
                    )
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()
else:
    with engine.begin() as connection:
        _run(connection, batch=False)
