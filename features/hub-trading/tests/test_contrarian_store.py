"""Sleeve D's store: the append-only guard, valuation versions, the run log and the queue."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from homehub_trading.contrarian import store
from homehub_trading.contrarian.gauge import Reading
from homehub_trading.contrarian.models import (
    AUDIT_TABLES,
    Company,
    Flag,
    ManualPrice,
    Override,
    Position,
    PositionPlan,
    Proposal,
    RiskEvent,
    Run,
    SplitEvent,
    StageEvent,
    Task,
    Thesis,
    Transaction,
    ValuationVersion,
)
from homehub_trading.contrarian.params import ContrarianParams, params_version, versioned
from homehub_trading.contrarian.sizing import dec
from homehub_trading.contrarian.store import AuditError
from homehub_trading.contrarian.valuation import Override as Input
from homehub_trading.contrarian.valuation import ValuationInputs, value
from tests.test_contrarian_valuation import NORTHWIND

D = date.fromisoformat
P = ContrarianParams()
PV = params_version(P)
VALUATION = versioned(P)["valuation"]
NOW = datetime(2026, 11, 23, 12, 0)


def company(db: Session, symbol: str = "NWTL", cik: int | None = 4242, **fields: object) -> Company:
    return store.upsert_company(db, symbol=symbol, exchange="NYSE", cik=cik, **fields)


def record(
    db: Session,
    c: Company,
    inputs: ValuationInputs = NORTHWIND,
    accession: str = "0000004242-26-000001",
    filed: str = "2026-02-20",
    **kw: object,
) -> ValuationVersion | None:
    return store.record_valuation(
        db,
        c,
        inputs,
        value(inputs, P.valuation),
        params=VALUATION,
        params_version=kw.pop("version", PV),  # type: ignore[arg-type]
        accession=accession,
        filing_date=D(filed),
        form="10-K",
        period_end=D("2025-12-31"),
        **kw,  # type: ignore[arg-type]
    )


# --------------------------------------------------------------------------- the guard


def test_the_audit_tables_are_the_ones_the_spec_names() -> None:
    """Eleven append-only tables, plus positions (their closing stamps
    are write-once too)."""
    assert {m.__tablename__.removeprefix("trading_contrarian_") for m in AUDIT_TABLES} == {
        "valuation_versions",
        "position_plans",
        "overrides",
        "theses",
        "transactions",
        "stage_events",
        "proposals",
        "flags",
        "manual_prices",
        "splits",
        "risk_events",
        "positions",
    }


def test_a_valuation_version_cannot_be_changed_or_deleted(session: Session) -> None:
    c = company(session)
    version = record(session, c)
    assert version is not None
    session.commit()
    version.sell_point = 999.0
    with pytest.raises(AuditError, match=r"valuation_versions\.sell_point"):
        session.flush()
    session.rollback()
    session.delete(session.get(ValuationVersion, version.id))
    with pytest.raises(AuditError, match="no delete"):
        session.flush()
    session.rollback()
    with pytest.raises(AuditError, match="append-only"):
        session.execute(update(ValuationVersion).values(reason="edited"))
    with pytest.raises(AuditError, match="append-only"):
        session.execute(delete(ValuationVersion))
    session.rollback()
    kept = session.get(ValuationVersion, version.id)
    assert kept is not None and round(kept.sell_point or 0, 2) == 73.27


def test_typed_prices_and_splits_are_insert_only(session: Session) -> None:
    c = company(session)
    price = store.add_manual_price(session, c.id, D("2026-11-20"), 30.1, entered_by="1")
    split = store.add_split(session, c.id, D("2026-03-10"), 2.0, source="owner", reason="2 for 1")
    assert split is not None
    session.commit()
    price.price = 1.0
    with pytest.raises(AuditError):
        session.flush()
    session.rollback()
    split.ratio = 3.0
    with pytest.raises(AuditError):
        session.flush()
    session.rollback()
    for model in (ManualPrice, SplitEvent, Override):
        with pytest.raises(AuditError):
            session.execute(delete(model))
    session.rollback()


def test_an_override_can_be_cleared_once_and_nothing_else_can_change(session: Session) -> None:
    c = company(session)
    row = store.add_override(session, c.id, "guidance", 0.10, reason="Q3 call", created_by="1")
    session.commit()
    row.value = 0.20
    with pytest.raises(AuditError, match=r"overrides\.value"):
        session.flush()
    session.rollback()
    cleared = store.clear_override(session, row.id, "1")
    session.commit()
    assert cleared is not None and cleared.cleared_at is not None and cleared.cleared_by == "1"
    stamp = cleared.cleared_at
    assert store.clear_override(session, row.id, "2") is cleared and cleared.cleared_at == stamp
    cleared.cleared_at = datetime(2030, 1, 1)  # the stamp is written once
    with pytest.raises(AuditError, match=r"overrides\.cleared_at"):
        session.flush()
    session.rollback()
    assert store.clear_override(session, 999, "1") is None


def test_other_tables_are_not_guarded(session: Session) -> None:
    c = company(session)
    session.commit()
    c.name = "Northwind Tools"
    session.execute(update(Company).values(country="US"))
    session.commit()
    assert session.scalars(select(Company)).one().country == "US"


# --------------------------------------------------------------------------- companies


def test_companies_are_upserted_by_cik_then_by_ticker(session: Session) -> None:
    a = company(session, name="Northwind Tools, Inc.")
    assert company(session, name=None, sic=3559) is a  # None leaves the name alone
    assert (a.name, a.sic) == ("Northwind Tools, Inc.", 3559)
    renamed = store.upsert_company(session, symbol="NWT", exchange="NYSE", cik=4242)
    assert renamed is a and a.symbol == "NWTL"  # the registry keeps its ticker
    eu = store.upsert_company(session, symbol="alds", exchange="XETRA", currency="EUR")
    assert eu.cik is None and eu.symbol == "ALDS"
    assert store.upsert_company(session, symbol="ALDS", exchange="XETRA") is eu
    assert store.find_company(session, symbol="alds") is eu
    assert (
        store.find_company(session, cik=4242) is a
        and store.find_company(session, symbol="X") is None
    )


def test_the_scan_list_puts_tracked_companies_first(session: Session) -> None:
    for symbol, cik, universe, tracking in (
        ("ZZZ", 1, True, "none"),
        ("AAA", 2, True, "none"),
        ("SYS", 3, False, "system"),
        ("OWN", 4, False, "owner"),
        ("OUT", 5, False, "none"),
    ):
        company(session, symbol, cik, in_universe=universe, tracking=tracking)
    assert [c.symbol for c in store.scan_list(session)] == ["OWN", "SYS", "AAA", "ZZZ"]


# -------------------------------------------------------------------------- valuations


def test_versions_are_written_only_when_something_changed(session: Session) -> None:
    c = company(session)
    first = record(session, c)
    assert first is not None and (first.version_no, first.trigger, first.actor) == (
        1,
        "initial",
        "system",
    )
    assert first.source == "0000004242-26-000001" and first.inputs_hash == NORTHWIND.hash()
    assert first.reason == (
        "First valuation, from the 10-K to 31 Dec 2025 (0000004242-26-000001): EPS base 4.67"
    )
    assert record(session, c) is None  # same inputs, same settings: nothing
    assert record(session, c, accession="0000004242-26-000002", filed="2026-05-05") is None
    newer = replace(NORTHWIND, net_income=445e6)
    second = record(session, c, newer, accession="0000004242-26-000002", filed="2026-05-05")
    assert second is not None and (second.version_no, second.trigger) == (2, "filing")
    assert second.source == "0000004242-26-000002"
    assert second.reason == "10-K to 31 Dec 2025 (0000004242-26-000002): EPS base 4.67 → 4.92"
    third = record(
        session,
        c,
        newer,
        accession="0000004242-26-000002",
        filed="2026-05-05",
        version="feedfacefeedface",
    )
    assert third is not None and (third.trigger, third.source) == ("params", "feedfacefeedface")
    assert store.current_version(session, c.id) is third
    assert [v.version_no for v in store.versions(session, c.id)] == [1, 2, 3]
    assert first.reason.startswith("First valuation")  # earlier rows are untouched


def test_a_split_and_other_causes_name_themselves(session: Session) -> None:
    c = company(session)
    record(session, c)
    halved = replace(NORTHWIND, shares=200e6, shares_split_factor=2.0)
    split = record(session, c, halved, cause="split", source="2 for 1 on 10 Mar 2026")
    assert split is not None and (split.trigger, split.source) == (
        "split",
        "2 for 1 on 10 Mar 2026",
    )
    assert split.reason == "Split 2 for 1 on 10 Mar 2026: EPS base 4.67 → 2.34"
    deeper = replace(halved, band=(15.0, 19.0, 24.0))
    data = record(session, c, deeper)
    assert data is not None and data.trigger == "data"
    typed = replace(deeper, overrides=(Input("guidance", 0.05, 7),))
    owner = record(session, c, typed, cause="override", source="7", actor="1")
    assert owner is not None and (owner.trigger, owner.source, owner.actor) == (
        "override",
        "7",
        "1",
    )


def test_an_older_view_never_replaces_a_newer_valuation(session: Session) -> None:
    c = company(session)
    record(session, c, replace(NORTHWIND, net_income=445e6), accession="A-2", filed="2026-05-05")
    # a catch-up run over a session before that filing sees the numbers of the one before
    assert record(session, c, NORTHWIND, accession="A-1", filed="2026-02-20") is None
    assert len(store.versions(session, c.id)) == 1


def test_no_version_without_a_value(session: Session) -> None:
    c = company(session)
    losses = replace(NORTHWIND, net_income=-50e6, gains=0.0, charges_rare=0.0)
    assert record(session, c, losses) is None and store.current_version(session, c.id) is None
    record(session, c)
    assert record(session, c, losses, accession="A-2", filed="2026-05-05") is None  # stays current
    assert len(store.versions(session, c.id)) == 1


def test_every_stored_version_recomputes_from_its_own_inputs(session: Session) -> None:
    c = store.upsert_company(session, symbol="ALDS", exchange="XETRA", cik=77, currency="EUR")
    inputs = replace(NORTHWIND, caution=True)
    result = value(inputs, P.valuation, fx=0.92)
    version = store.record_valuation(
        session,
        c,
        inputs,
        result,
        params=VALUATION,
        params_version=PV,
        accession="A",
        filing_date=D("2026-02-20"),
    )
    assert version is not None and (version.currency, version.fx_rate) == ("EUR", 0.92)
    session.commit()
    session.expire_all()
    stored = session.scalars(select(ValuationVersion)).one()
    again = store.recompute(stored)
    assert again == result == store.version_valuation(stored)
    assert (stored.fair_cons, stored.buy_price) == (again.fair_cons, again.buy_price)
    assert stored.band == [14.0, 18.0, 23.0] and "caution" in stored.flags


# ----------------------------------------------------------------- overrides and prices


def test_active_overrides_expire_with_the_next_annual_report(session: Session) -> None:
    c = company(session)
    kept = store.add_override(session, c.id, "guidance", 0.10, reason="call", created_by="1")
    until = store.add_override(
        session,
        c.id,
        "eps_base",
        5.0,
        reason="one bad year",
        created_by="1",
        applies_until="next_annual",
    )
    gone = store.add_override(session, c.id, "caution", True, reason="x", created_by="1")
    store.clear_override(session, gone.id, "1")
    made = until.created_at.date()
    assert [o.field for o in store.active_overrides(session, c.id)] == ["guidance", "eps_base"]
    assert [o.id for o in store.active_overrides(session, c.id, made)] == [kept.id, until.id]
    later = store.active_overrides(session, c.id, made + timedelta(days=1))
    assert [(o.field, o.value, o.id) for o in later] == [("guidance", 0.10, kept.id)]
    with pytest.raises(ValueError, match="reason"):
        store.add_override(session, c.id, "guidance", 0.1, reason=" ", created_by="1")
    with pytest.raises(ValueError, match="unknown override"):
        store.add_override(session, c.id, "price", 1, reason="x", created_by="1")
    with pytest.raises(ValueError, match="applies_until"):
        store.add_override(
            session, c.id, "guidance", 0.1, reason="x", created_by="1", applies_until="soon"
        )


def test_the_newest_typed_price_of_a_day_counts_and_a_split_is_recorded_once(
    session: Session,
) -> None:
    c = company(session)
    store.add_manual_price(session, c.id, D("2026-11-20"), 31.0, entered_by="1")
    store.add_manual_price(session, c.id, D("2026-11-20"), 30.1, entered_by="1", reason="typo")
    store.add_manual_price(session, c.id, D("2026-11-19"), 32.0, entered_by="1")
    assert store.manual_prices(session) == {c.id: {D("2026-11-20"): 30.1, D("2026-11-19"): 32.0}}
    assert store.manual_prices(session, 999) == {}
    assert session.query(ManualPrice).count() == 3  # nothing is overwritten
    with pytest.raises(ValueError, match="above zero"):
        store.add_manual_price(session, c.id, D("2026-11-20"), 0.0, entered_by="1")
    assert store.add_split(session, c.id, D("2026-03-10"), 2.0, source="eodhd") is not None
    assert store.add_split(session, c.id, D("2026-03-10"), 2.0, source="owner") is None
    with pytest.raises(ValueError, match="bad split"):
        store.add_split(session, c.id, D("2026-04-10"), -1.0, source="owner")
    assert [(s.symbol, s.day, s.ratio) for s in store.splits_for(session, c)] == [
        ("NWTL", D("2026-03-10"), 2.0)
    ]


# ------------------------------------------------------------------ runs, tasks, cursors


def test_a_finished_key_is_skipped_unless_forced_and_a_crashed_run_is_closed(
    session: Session,
) -> None:
    run = store.begin_run(session, "daily", "2026-11-20", NOW)
    assert run is not None and run.status == "running"
    store.finish_run(
        session,
        run,
        "ok",
        NOW + timedelta(seconds=90),
        {"scanned": 5, "requests": {"data.sec.gov": 7}},
    )
    assert store.begin_run(session, "daily", "2026-11-20", NOW) is None
    assert store.done_keys(session, "daily") == {"2026-11-20"}
    forced = store.begin_run(session, "daily", "2026-11-20", NOW + timedelta(hours=1), force=True)
    assert forced is run and forced.status == "running" and forced.counts == {}
    # the job dies; the next run of any key marks it failed
    nxt = store.begin_run(session, "daily", "2026-11-23", NOW + timedelta(days=1))
    assert nxt is not None and run.status == "failed" and "did not finish" in (run.error or "")
    store.finish_run(
        session,
        nxt,
        "waiting",
        NOW + timedelta(days=1),
        {"requests": {"data.sec.gov": 3, "provider": 100}},
    )
    again = store.begin_run(session, "daily", "2026-11-23", NOW + timedelta(days=1, hours=6))
    assert again is nxt  # a waiting session is taken up again
    store.finish_run(
        session, again, "ok", NOW + timedelta(days=1, hours=6), {"requests": {"data.sec.gov": 2}}
    )
    assert store.last_runs(session)["daily"] is nxt
    assert store.requests_on(session, (NOW + timedelta(days=1)).date()) == {"data.sec.gov": 2}
    assert store.requests_on(session, NOW.date()) == {}
    assert session.query(Run).count() == 2


def test_the_run_log_keeps_the_newest_400_rows_per_job(session: Session) -> None:
    for n in range(store.RUNS_KEPT + 5):
        run = store.begin_run(session, "events", f"k{n:04d}", NOW)
        assert run is not None
        store.finish_run(session, run, "ok", NOW)
    other = store.begin_run(session, "weekly", "2026-W47", NOW)
    assert other is not None
    store.finish_run(session, other, "ok", NOW)
    assert session.query(Run).filter_by(job="events").count() == store.RUNS_KEPT
    assert store.find_run(session, "events", "k0000") is None and store.find_run(
        session, "weekly", "2026-W47"
    )


def test_tasks_are_one_per_company_retry_and_give_up_after_five(session: Session) -> None:
    c = company(session)
    assert store.enqueue(session, c.id) and not store.enqueue(session, c.id)  # already waiting
    assert store.enqueue(session, c.id, "prices")  # another kind is another task
    (task,) = store.due_tasks(session, NOW)
    assert store.queue_length(session) == 1 and store.queue_length(session, "prices") == 1
    store.task_failed(task, "HTTP 503 from data.sec.gov", NOW)
    assert task.attempts == 1 and store.due_tasks(session, NOW) == []  # waits 30 minutes
    assert store.due_tasks(session, NOW + store.TASK_RETRY) == [task]
    for _ in range(4):
        store.task_failed(task, "HTTP 503", NOW)
    assert task.state == "failed" and store.queue_length(session) == 0
    assert store.enqueue(session, c.id)  # asked again: a fresh start
    assert (task.state, task.attempts, task.run_after) == ("queued", 0, None)
    store.task_done(task, NOW)
    assert task.state == "done" and session.query(Task).count() == 2


def test_cursors_and_the_gauge_are_upserts(session: Session) -> None:
    assert store.get_cursor(session, "story") == ""
    store.set_cursor(session, "story", "41")
    store.set_cursor(session, "story", "42")
    assert store.get_cursor(session, "story") == "42"
    rows = [Reading(D("2026-09-01"), 36.9), Reading(D("2026-10-01"), 37.8)]
    assert store.save_gauge(session, rows) == 2 and store.save_gauge(session, rows) == 0
    assert store.save_gauge(session, [Reading(D("2026-10-01"), 38.1, "typed")]) == 1
    assert store.gauge_readings(session) == [rows[0], Reading(D("2026-10-01"), 38.1, "typed")]


def test_snapshots_are_upserted_and_listed_best_first(session: Session) -> None:
    a = company(session, "AAA", 1, in_universe=True)
    b = company(session, "BBB", 2, in_universe=True)
    out = company(session, "OUT", 3)
    for c, rank in ((a, 2), (b, 1), (out, None)):
        store.save_snapshot(session, c.id, as_of=D("2026-11-20"), tier="gem", score=50.0, rank=rank)
    first = store.save_snapshot(
        session, a.id, as_of=D("2026-11-20"), tier="gem", score=50.0, rank=2
    )
    stamp = first.updated_at
    assert (
        store.save_snapshot(session, a.id, as_of=D("2026-11-20")).updated_at == stamp
    )  # no change
    assert [c.symbol for c, _ in store.snapshots(session)] == ["BBB", "AAA"]  # not the one outside
    assert store.snapshots(session, tier="near") == []


# ------------------------------------------------------------- every audit table


def audit_rows(db: Session, tmp_path: Path) -> dict[type[Any], Any]:
    """One committed row of every audit table, each written the way the app writes it."""
    from homehub_trading.contrarian import book, newsroom
    from tests import dbook

    c = dbook.ctx(tmp_path)
    made = dbook.held(db, c)
    nwtl = made.company
    position = book.open_position(db, nwtl.id)
    assert position is not None
    rows: dict[type[Any], Any] = {
        ValuationVersion: made.version,
        Position: position,
        PositionPlan: book.plan_row(db, position.id),
        Thesis: book.current_thesis(db, nwtl.id),
        Transaction: db.scalars(select(Transaction).where(Transaction.kind == "buy")).one(),
        StageEvent: db.scalars(select(StageEvent)).first(),
        Override: store.add_override(
            db, nwtl.id, "guidance", 0.1, reason="Q3 call", created_by="1"
        ),
        ManualPrice: store.add_manual_price(db, nwtl.id, D("2026-11-20"), 30.0, entered_by="1"),
        SplitEvent: store.add_split(
            db, nwtl.id, D("2026-03-10"), 2.0, source="owner", reason="2:1"
        ),
        RiskEvent: book.add_risk_event(
            db,
            "paused",
            by="system",
            reason="down 25%",
            peak_eur=dec(2600),
            deposits_eur=dec(0),
            now=NOW,
        ),
    }
    flag = Flag(company_id=nwtl.id, tag="guidance", severity="major", label="guidance cut")
    db.add(flag)
    db.flush()
    rows[Flag] = flag
    rows[Proposal] = newsroom.add_proposal(
        db,
        c,
        nwtl,
        "risk_discount",
        current=73.27,
        proposed=65.94,
        basis={"discount": 0.1},
        flag_id=flag.id,
    )
    assert set(rows) == set(AUDIT_TABLES) and all(r is not None for r in rows.values())
    db.commit()
    return rows


def other_value(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int | float):
        return value + 1
    if isinstance(value, datetime):
        return value + timedelta(days=1)
    if isinstance(value, date):
        return value + timedelta(days=1)
    if isinstance(value, dict):
        return {**value, "edited": True}
    if isinstance(value, list):
        return [*value, "edited"]
    return f"{value or ''} edited"


def plain_columns(model: type[Any]) -> list[str]:
    return [
        col.key
        for col in sa_inspect(model).column_attrs
        if col.key != "id" and col.key not in AUDIT_TABLES[model]
    ]


@pytest.mark.parametrize("model", sorted(AUDIT_TABLES, key=repr))
def test_ac35_every_audit_table_rejects_an_edit_of_any_column_and_a_delete(
    session: Session, tmp_path: Path, model: type[Any]
) -> None:
    row = audit_rows(session, tmp_path)[model]
    name, row_id = model.__tablename__, row.id
    for column in plain_columns(model):
        setattr(row, column, other_value(getattr(row, column)))
        with pytest.raises(AuditError, match=rf"{name}\.{column}"):
            session.flush()
        session.rollback()
    session.delete(row)
    with pytest.raises(AuditError, match="no delete"):
        session.flush()
    session.rollback()
    for statement in (update(model).values(id=row_id), delete(model)):
        with pytest.raises(AuditError, match="append-only"):
            session.execute(statement)
        session.rollback()
    assert session.get(model, row_id) is not None


@pytest.mark.parametrize("model", sorted((m for m, s in AUDIT_TABLES.items() if s), key=repr))
def test_ac35_a_write_once_stamp_is_written_once_even_on_a_row_read_before_the_commit(
    session: Session, tmp_path: Path, model: type[Any]
) -> None:
    """The stamps (``cleared_*``, ``voided_*``, ``decided_*``, ``expired_at``,
    ``resolved_*``, a position's closing stamps) can be set once; setting one again raises,
    also on an object whose attributes expired with the commit (nothing loaded yet)."""
    row = audit_rows(session, tmp_path)[model]
    for stamp in sorted(AUDIT_TABLES[model]):
        column = sa_inspect(model).column_attrs[stamp].columns[0]
        first = {"DATE": date(2026, 11, 24), "DATETIME": NOW, "FLOAT": 1.5}.get(
            str(column.type).split("(")[0], "once"
        )
        assert getattr(row, stamp) is None
        setattr(row, stamp, first)
        session.commit()  # expires the row: the next write does not load the old value first
        setattr(row, stamp, other_value(first))
        with pytest.raises(AuditError, match=rf"{model.__tablename__}\.{stamp}"):
            session.flush()
        session.rollback()
        assert getattr(row, stamp) == first


def audit_contents(db: Session) -> dict[tuple[str, int], dict[str, Any]]:
    """Every row of every audit table by (table, id), its columns except the write-once
    stamps."""
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for model, stamps in AUDIT_TABLES.items():
        columns = [c.key for c in sa_inspect(model).column_attrs if c.key not in stamps]
        for row in db.query(model):
            values = {k: getattr(row, k) for k in columns}
            out[(str(model.__tablename__), int(values["id"]))] = values
    return out


def test_ac35_after_an_edit_a_clear_and_a_correction_every_earlier_row_is_still_there(
    session: Session, tmp_path: Path
) -> None:
    from homehub_trading.contrarian import actions
    from tests import dbook

    c = dbook.ctx(tmp_path)
    made = dbook.held(session, c)
    nwtl = made.company
    before = {m: session.query(m).count() for m in AUDIT_TABLES}
    rows_before = audit_contents(session)
    actions.set_thesis(session, c, nwtl, thesis="The fear is one bad quarter, still.", by="1")
    override, _ = actions.add_override(
        session, c, nwtl, field="guidance", value=0.08, reason="Q3 call", by="1"
    )
    actions.clear_override(session, c, nwtl, override, by="1")
    buy = session.scalars(select(Transaction).where(Transaction.kind == "buy")).one()
    actions.correct(
        session,
        c,
        buy,
        dbook.entry("buy", nwtl, trade_date=dbook.FIRST_BUY, quantity="3.25", price=30.10),
        reason="mistyped quantity",
        by="1",
    )
    session.commit()
    after = {m: session.query(m).count() for m in AUDIT_TABLES}
    for model, n in before.items():
        assert after[model] >= n, model.__tablename__
    # every earlier row is still there with the same values; only write-once stamps were set
    rows_after = audit_contents(session)
    for key, values in rows_before.items():
        assert rows_after.get(key) == values, key
    assert after[Thesis] == before[Thesis] + 1
    assert after[Override] == before[Override] + 1  # cleared, not deleted
    assert after[ValuationVersion] == before[ValuationVersion] + 2  # added and cleared
    assert after[Transaction] == before[Transaction] + 1  # the void row stays
    voided = session.get(Transaction, buy.id)
    assert voided is not None and voided.voided_reason == "mistyped quantity"
    assert after[PositionPlan] == before[PositionPlan] + 1  # trigger correction
    for version in store.versions(session, nwtl.id):
        assert store.recompute(version) == store.version_valuation(version)
