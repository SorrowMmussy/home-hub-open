"""The signals CLI end to end on a temporary data dir with CSV files (no network, no IBKR)."""

import json
from datetime import date
from pathlib import Path

import pytest

from homehub_trading.__main__ import main
from homehub_trading.backtest.synthetic import synthetic_market

DAY = "2010-12-31"  # last trading day of 2010: every schedule is due


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    series, _, sectors = synthetic_market(seed=11, n_stocks=6, end=date(2010, 12, 31))
    csv = tmp_path / "csv"
    csv.mkdir()
    aliases = {"CSPX": "SPY", "EXUS": "VEU", "IB01": "BIL", "AGGG": "AGG", "EURUSD": "BIL"}
    for sym in [*series, *aliases]:
        s = series[aliases.get(sym, sym)]
        rows = ["date,open,high,low,close,volume"] + [
            f"{b.day},{b.open},{b.high},{b.low},{b.close},{b.volume}" for b in s.bars()
        ]
        (csv / f"{sym}.csv").write_text("\n".join(rows))
    uni = tmp_path / "universe"
    uni.mkdir()
    members = ["symbol,name,sector,sub_industry,cik,date_added"] + [
        f"{s},{s} Inc,{sectors[s]},,0,2000-01-01" for s in series if s in sectors
    ]
    (uni / "sp500-2010-12-31.csv").write_text("\n".join(members))
    monkeypatch.setenv("HUB_TRADING_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HUB_TRADING_PROVIDER", "csv")
    monkeypatch.delenv("HUB_TRADING_ALERT_CMD", raising=False)
    monkeypatch.delenv("HUB_TRADING_SEC_CONTACT", raising=False)
    monkeypatch.delenv("HUB_DATABASE_URL", raising=False)
    return tmp_path


def test_collect_signals_status_alerts(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["collect", "daily", "--since", "2005-01-01"]) == 0
    assert "0 failed" in capsys.readouterr().out
    assert main(["signals", "run", "all", "--day", DAY, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dry run" in out and not (data_dir / "paper" / "ledger.json").exists()
    assert main(["signals", "run", "all", "--day", DAY]) == 0
    out = capsys.readouterr().out
    assert "A: " in out and "BUY" in out
    assert (data_dir / "paper" / "ledger.json").is_file()
    assert (data_dir / "hunter" / "watchlist.json").is_file()
    assert main(["paper", "status"]) == 0
    assert "Orders waiting for the next open" in capsys.readouterr().out
    assert main(["alerts", "summary"]) == 0
    assert main(["alerts", "send"]) == 0
    sent = capsys.readouterr().out
    assert "[printed] 📊 Paper desk" in sent and "printed only" in sent
    outbox = (data_dir / "alerts" / "outbox.jsonl").read_text(encoding="utf-8")
    assert "🟢 BUY" in outbox  # dated 2010: too old to send today, but written
    assert main(["risk", "reset", "C"]) == 0
    assert "not paused" in capsys.readouterr().out
    assert main(["signals", "run", "daily", "--day", "2011-01-01"]) == 0
    assert "not a US trading day" in capsys.readouterr().out


def test_backtest_synthetic_writes_results(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["backtest", "A", "--source", "synthetic", "--end", "2012-12-31"]) == 0
    out = capsys.readouterr().out
    assert "SYNTHETIC" in out and "A dual momentum" in out
    assert list((data_dir / "backtests").glob("synthetic-*.json"))


def test_collect_intraday_outside_hours_does_nothing(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["collect", "intraday"]) == 0
    out = capsys.readouterr().out
    assert "not open" in out or "no live quotes" in out


def test_signals_read_cached_filings_without_the_sec_contact(data_dir: Path) -> None:
    from homehub_trading.cli_signals import make_live
    from homehub_trading.settings import SignalsSettings

    uni = data_dir / "universe" / "sp500-2010-12-31.csv"
    uni.write_text(uni.read_text().replace(",0,2000-01-01", ",123,2000-01-01"))
    facts = data_dir / "cache" / "edgar" / "companyfacts" / "CIK0000000123.json"
    facts.parent.mkdir(parents=True)
    rev = {
        "end": "2009-12-31",
        "start": "2009-01-01",
        "val": 5.0,
        "filed": "2010-02-01",
        "form": "10-K",
        "accn": "a",
    }
    body = {"cik": 123, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [rev]}}}}}
    facts.write_text(json.dumps(body))
    live = make_live(SignalsSettings.from_env())
    sym = live.universe.members[0].symbol
    f = live.fundamentals(sym)
    assert f is not None and f.asof(date(2010, 6, 1)).latest is not None
    assert live.earnings(sym) == []
