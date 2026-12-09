"""Proxy series: French library parsing (daily and monthly blocks, missing values), return
compounding, the bond model, FRED JSON, and ProxyData's download-once cache on the fake web."""

import io
import json
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest

from homehub_trading.data.bars import BarSeries
from homehub_trading.data.protocol import DataError
from homehub_trading.data.proxies import (
    FRED_URL,
    FRENCH_FILES,
    FRENCH_URL,
    ProxyData,
    bond_returns,
    index_from_returns,
    monthly,
    parse_fred,
    parse_french,
)
from tests.helpers import Web

DAILY = """Made-up daily factors in the layout of the real file.
A second line of text before the table.

,Mkt-RF,SMB,HML,RF
19260701,    1.00,    3.00,    6.00,    0.01
19260702,    2.00,    4.00,    7.00,    0.01
19260706,  -99.99,    5.00,    8.00,    0.01

  Second block (must not be read)
,Mkt-RF,SMB,HML,RF
19260710,    9.00,    9.00,    9.00,    9.00

A last line of text
"""
MONTHLY = """Made-up monthly returns in the layout of the real file.
Missing data are indicated by -99.99 or -999.

  Value Weight Returns -- Monthly
,Lo PRIOR,PRIOR 2,Hi PRIOR
192701,  -3.00,   1.00,   2.50
192702,   1.10,  -0.50,  -999
192712,   0.50,   0.20,   1.00

  Equal Weight Returns -- Monthly
,Lo PRIOR,PRIOR 2,Hi PRIOR
192701,  -9.00,   9.00,   9.00

  Value Weight Returns -- Annual
,Lo PRIOR,PRIOR 2,Hi PRIOR
1927,   1.00,   2.00,   3.00
"""
JUL1, JUL2, JUL6 = date(1926, 7, 1), date(1926, 7, 2), date(1926, 7, 6)
US_NAME = FRENCH_FILES["us_daily"]
US_URL = FRENCH_URL.format(name=US_NAME)
MOM_URL = FRENCH_URL.format(name=FRENCH_FILES["momentum"])
KEY = "0123456789abcdef0123456789abcdef"  # made up
DGS7_URL = FRED_URL.format(sid="DGS7") + f"&api_key={KEY}"


def zipped(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{name}.CSV", text.encode("latin-1"))
    return buf.getvalue()


def fred_json(values: dict[str, str]) -> str:
    return json.dumps({"observations": [{"date": d, "value": v} for d, v in values.items()]})


def french_web() -> Web:
    web = Web()
    web.add(US_URL, zipped(US_NAME, DAILY))
    web.add(MOM_URL, zipped(FRENCH_FILES["momentum"], MONTHLY))
    return web


def test_parse_french_daily_reads_only_the_first_block() -> None:
    block = parse_french(DAILY)
    assert list(block) == ["Mkt-RF", "SMB", "HML", "RF"]
    assert block["Mkt-RF"] == {JUL1: 1.0, JUL2: 2.0}  # -99.99 = missing
    assert block["SMB"] == {JUL1: 3.0, JUL2: 4.0, JUL6: 5.0}
    assert block["RF"] == {JUL1: 0.01, JUL2: 0.01, JUL6: 0.01}


def test_parse_french_monthly_month_ends_and_sections() -> None:
    vw = parse_french(MONTHLY)
    assert vw["Hi PRIOR"] == {date(1927, 1, 31): 2.5, date(1927, 12, 31): 1.0}  # -999 = missing
    assert vw["Lo PRIOR"][date(1927, 2, 28)] == 1.10
    assert parse_french(MONTHLY, "equal weight")["Lo PRIOR"] == {date(1927, 1, 31): -9.0}
    leap = parse_french(",A\n202402,  1.0\n202412,  2.0\n")
    assert list(leap["A"]) == [date(2024, 2, 29), date(2024, 12, 31)]


def test_parse_french_without_a_block_is_an_error() -> None:
    with pytest.raises(DataError, match="no data block"):
        parse_french("just a title\n\n19260701, 1.0\n")


def test_index_from_returns_compounds_in_day_order() -> None:
    s = index_from_returns("X", {date(2026, 1, 2): -10.0, date(2026, 1, 1): 10.0})
    assert s.symbol == "X"
    assert s.days == [date(2026, 1, 1), date(2026, 1, 2)]
    assert s.close == pytest.approx([110.0, 99.0])
    assert s.open == s.close and s.volume == [0.0, 0.0]


def test_bond_returns_rising_yield_loses_flat_yield_earns_carry() -> None:
    d0 = date(2026, 11, 2)
    rising = bond_returns({d0: 4.0, d0 + timedelta(days=1): 4.5})
    assert list(rising) == [d0 + timedelta(days=1)]  # no return on the first day
    expected = 100 * (0.04 / 365 - 6.0 * 0.005 + 0.5 * 45.0 * 0.005**2)
    assert rising[d0 + timedelta(days=1)] == pytest.approx(expected)
    assert rising[d0 + timedelta(days=1)] < 0
    flat = bond_returns({d0 + timedelta(days=7): 4.0, d0: 4.0})
    assert flat == {d0 + timedelta(days=7): pytest.approx(4.0 * 7 / 365)}


def test_parse_fred_skips_missing_values() -> None:
    body = fred_json({"2026-11-02": "4.10", "2026-11-03": ".", "2026-11-04": "4.20"})
    assert parse_fred(body.encode()) == {date(2026, 11, 2): 4.10, date(2026, 11, 4): 4.20}
    for bad in (b"not json", b"[]", b'{"other": 1}'):
        with pytest.raises(DataError, match="unexpected JSON"):
            parse_fred(bad)


def test_downloads_once_then_uses_the_cached_file(tmp_path: Path) -> None:
    web = french_web()
    proxies = ProxyData(web.client(), tmp_path)
    tbill = proxies.series("TBILL")
    assert tbill.close == pytest.approx([100 * 1.0001**k for k in (1, 2, 3)])
    us = proxies.series("US_MKT")  # Mkt-RF + RF, compounded; Jul 6 has no Mkt-RF
    assert us.days == [JUL1, JUL2]
    assert us.close == pytest.approx([100 * 1.0101, 100 * 1.0101 * 1.0201])
    assert proxies.series("US_MKT") is us
    assert web.urls().count(US_URL) == 1
    assert (tmp_path / "proxies" / f"{US_NAME}.zip").is_file()
    seen = len(web.requests)
    again = ProxyData(web.client(), tmp_path)
    assert again.series("US_MKT").close == us.close
    assert len(web.requests) == seen  # no request at all
    assert ProxyData(None, tmp_path).series("TBILL").close == tbill.close


def test_monthly_proxies(tmp_path: Path) -> None:
    proxies = ProxyData(french_web().client(), tmp_path)
    mom = proxies.series("MOM_HI")
    assert mom.days == [date(1927, 1, 31), date(1927, 12, 31)]
    assert mom.close == pytest.approx([102.5, 102.5 * 1.01])
    us_m = proxies.series("US_MKT_M")
    assert us_m.days == [date(1926, 7, 31)]
    assert us_m.close == pytest.approx([100 * 1.0101 * 1.0201])


def test_failed_download_falls_back_to_the_cached_copy(tmp_path: Path) -> None:
    first = ProxyData(french_web().client(), tmp_path).series("TBILL")
    down = Web()  # every URL answers 404 now
    stale = ProxyData(down.client(), tmp_path, max_age=timedelta(0))
    assert stale.series("TBILL").close == first.close
    assert US_URL in down.urls()  # it did try


def test_download_errors_without_a_cache(tmp_path: Path) -> None:
    with pytest.raises(DataError, match="proxy download failed"):
        ProxyData(Web().client(), tmp_path).series("US_MKT")
    with pytest.raises(DataError, match="downloads are off"):
        ProxyData(None, tmp_path).series("US_MKT")
    web = Web()
    web.add(US_URL, b"<html>not a zip</html>")
    with pytest.raises(DataError, match="not a zip file"):
        ProxyData(web.client(), tmp_path).series("US_MKT")
    with pytest.raises(DataError, match="unknown proxy"):
        ProxyData(None, tmp_path).series("NOPE")


def test_fred_needs_a_key_or_a_cached_copy(tmp_path: Path) -> None:
    web = Web()
    web.add(DGS7_URL, fred_json({"2026-11-02": "4.00", "2026-11-03": ".", "2026-11-09": "4.00"}))
    with pytest.raises(DataError, match="HUB_TRADING_FRED_API_KEY"):
        ProxyData(web.client(), tmp_path).fred("DGS7")
    assert web.requests == []
    bond = ProxyData(web.client(), tmp_path, fred_key=KEY).series("BOND7")
    assert bond.days == [date(2026, 11, 9)]
    assert bond.close == pytest.approx([100 * (1 + 0.04 * 7 / 365)])
    cached = (tmp_path / "proxies" / "fred_DGS7.json").read_text()
    assert KEY not in cached
    assert ProxyData(None, tmp_path).fred("DGS7") == {
        date(2026, 11, 2): 4.0,
        date(2026, 11, 9): 4.0,
    }


def test_monthly_takes_the_last_close_of_each_month() -> None:
    days = [date(2026, 1, 5), date(2026, 1, 30), date(2026, 2, 2), date(2026, 2, 27)]
    s = monthly(BarSeries.from_closes("X", days, [1.0, 2.0, 3.0, 4.0]))
    assert s.symbol == "X"
    assert s.days == [date(2026, 1, 31), date(2026, 2, 28)]
    assert s.close == [2.0, 4.0]
