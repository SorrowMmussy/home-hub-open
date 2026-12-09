"""The universe: Wikipedia S&P 500 table parsing (synthetic page), dated snapshots, universe.yaml
(defaults, sleeve A, instruments, caps, override file) and the stock list."""

from datetime import date
from pathlib import Path

import pytest

from homehub_trading.data.protocol import DataError
from homehub_trading.data.universe import (
    Member,
    SleeveAMap,
    Universe,
    UniverseConfig,
    latest_snapshot,
    load_universe,
    load_universe_config,
    parse_universe_yaml,
    parse_wikipedia_sp500,
    read_snapshot,
    write_snapshot,
)

HEADER = (
    "Symbol",
    "Security",
    "GICS Sector",
    "GICS Sub-Industry",
    "Headquarters Location",
    "Date added",
    "CIK",
    "Founded",
)
OTHER_TABLE = "<table class='wikitable'><tr><th>Symbol</th></tr><tr><td>ZZZZ</td></tr></table>"


def row(i: int) -> str:
    cells = [
        f'<a rel="nofollow" class="external text" href="https://x.example/q/T{i:03d}">T{i:03d}</a>',
        f'<a href="/wiki/Company_{i}">Company {i}</a>',
        "Information Technology" if i % 2 else "Financials",
        "Application  Software",
        "Springfield, Ohio",
        f"2001-01-{i % 28 + 1:02d}<sup>[3]</sup>",
        f"{i + 1:010d}",
        "1990",
    ]
    return "<tr>" + "".join(f"<td>{c}\n</td>" for c in cells) + "</tr>\n"


def page(rows: int, header: tuple[str, ...] = HEADER) -> str:
    head = "<tr>" + "".join(f"<th>{h}\n</th>" for h in header) + "</tr>\n"
    body = "".join(row(i) for i in range(rows))
    constituents = (
        f'<table class="wikitable sortable" id="constituents"><tbody>{head}{body}</tbody></table>'
    )
    return f"<html><body>{OTHER_TABLE}{constituents}{OTHER_TABLE}</body></html>"


def test_parse_wikipedia_constituents_table() -> None:
    members = parse_wikipedia_sp500(page(410))
    assert len(members) == 410
    assert [m.symbol for m in members[:2]] == ["T000", "T001"]
    assert "ZZZZ" not in {m.symbol for m in members}  # the other tables are ignored
    assert members[1] == Member(
        symbol="T001",
        name="Company 1",
        sector="Information Technology",
        sub_industry="Application Software",
        cik=2,
        date_added="2001-01-02",
    )
    assert members[409].cik == 410


def test_too_few_rows_or_no_table_or_changed_columns_are_errors() -> None:
    with pytest.raises(DataError, match="only 399 rows"):
        parse_wikipedia_sp500(page(399))
    with pytest.raises(DataError, match="no constituents table"):
        parse_wikipedia_sp500(f"<html>{OTHER_TABLE}</html>")
    renamed = ("Ticker", *HEADER[1:])
    with pytest.raises(DataError, match="changed its columns"):
        parse_wikipedia_sp500(page(410, renamed))


def test_snapshot_round_trip_and_latest(tmp_path: Path) -> None:
    folder = tmp_path / "universe"
    assert latest_snapshot(folder) is None
    members = [
        Member("BRK.B", "Berkshire Hathaway, Inc.", "Financials", "Insurance", 1067983, "2010"),
        Member("NVDA", 'NVIDIA "Corp"', "Information Technology", "Semis", 1045810, "2001-11-30"),
    ]
    old = write_snapshot(members[:1], folder, date(2026, 10, 1))
    new = write_snapshot(members, folder, date(2026, 11, 25))
    assert new.name == "sp500-2026-11-25.csv"
    assert latest_snapshot(folder) == new
    assert read_snapshot(new) == members
    assert read_snapshot(old) == members[:1]
    assert not list(folder.glob("*.tmp"))


def test_empty_yaml_gives_the_defaults() -> None:
    assert parse_universe_yaml("") == UniverseConfig()
    assert UniverseConfig().magic_exclude_sectors == {"Financials", "Utilities"}


def test_parse_universe_yaml() -> None:
    text = """
sp500: false
extra: [nvda, PLTR]
exclude: [tsla]
benchmark: qqq
sleeve_a:
  us: {signal: spy, trade: vuaa}
instruments:
  vuaa: {exchange: LSEETF, currency: USD, sec_type: ETF, name: Vanguard S&P 500}
  SPY: {exchange: SMART, sec_type: ETF, primary_exchange: ARCA}
magic_exclude_sectors: [Utilities]
hunter:
  watchlist_max: 120
  extra: [amd]
"""
    c = parse_universe_yaml(text)
    assert not c.use_sp500
    assert c.extra == ("NVDA", "PLTR")
    assert c.exclude == {"TSLA"}
    assert (c.benchmark, c.market_filter) == ("QQQ", "SPY")
    assert c.sleeve_a.us == ("SPY", "VUAA")
    assert c.sleeve_a.ex_us == SleeveAMap().ex_us  # not given: default
    assert c.sleeve_a.trade_for("SPY") == "VUAA"
    assert c.instrument("VUAA").exchange == "LSEETF"
    assert not c.instrument("VUAA").is_us
    assert c.instrument("SPY").is_us and c.instrument("SPY").primary_exchange == "ARCA"
    assert c.instrument("NVDA").is_us  # not listed: a plain US stock
    assert c.watchlist_max == 80  # capped by the market data line limit
    assert c.watchlist_extra == ("AMD",)
    assert c.magic_exclude_sectors == {"Utilities"}
    assert parse_universe_yaml("hunter: {watchlist_max: 30}").watchlist_max == 30


@pytest.mark.parametrize("text", ["sp500: [unclosed", "key: value: other\n  - x", "- SPY\n- AGG\n"])
def test_invalid_universe_yaml_is_a_data_error(text: str) -> None:
    with pytest.raises(DataError, match=r"universe\.yaml"):
        parse_universe_yaml(text)


def test_scalar_ticker_list_is_not_split_into_letters() -> None:
    c = parse_universe_yaml("exclude: TSLA\nextra: NVDA\n")
    assert c.exclude == {"TSLA"}
    assert c.extra == ("NVDA",)


def test_sleeve_a_default_map() -> None:
    a = SleeveAMap()
    assert a.trade_for("SPY") == "CSPX"
    assert a.trade_for("AGG") == "AGGG"
    assert a.trade_for("NVDA") == "NVDA"  # not a sleeve A ETF: traded as is


def test_load_universe_config_default_then_override(tmp_path: Path) -> None:
    packaged = load_universe_config(tmp_path)
    assert packaged.sleeve_a.trade_for("SPY") == "CSPX"
    assert not packaged.instrument("CSPX").is_us
    assert packaged.instrument("SPY").is_us
    assert packaged.watchlist_max == 80
    (tmp_path / "universe.yaml").write_text("benchmark: QQQ\n", encoding="utf-8")
    assert load_universe_config(tmp_path).benchmark == "QQQ"


def members(*symbols: str) -> tuple[Member, ...]:
    return tuple(Member(s, f"{s} Inc", "Industrials") for s in symbols)


def test_stocks_apply_exclude_and_extra_and_dedupe() -> None:
    config = UniverseConfig(extra=("ZZZ", "AAA", "ZZZ"), exclude=frozenset({"BBB"}))
    u = Universe(config, members("AAA", "BBB", "CCC"), None)
    assert u.stocks == ["AAA", "CCC", "ZZZ"]
    assert u.member("CCC") == members("CCC")[0]
    assert u.member("ZZZ") is None
    assert u.etfs() == ["SPY", "VEU", "BIL", "AGG"]
    assert u.trade_etfs() == ["CSPX", "EXUS", "IB01", "AGGG"]


def test_load_universe_reads_the_newest_snapshot(tmp_path: Path) -> None:
    write_snapshot(list(members("OLD")), tmp_path / "universe", date(2026, 1, 1))
    snap = write_snapshot(list(members("AAA", "BBB")), tmp_path / "universe", date(2026, 11, 1))
    u = load_universe(tmp_path)
    assert u.snapshot == snap
    assert u.stocks == ["AAA", "BBB"]
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "universe.yaml").write_text("sp500: false\nextra: [X]\n")
    off = load_universe(tmp_path)
    assert off.snapshot is None
    assert off.stocks == ["X"]
