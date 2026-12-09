"""Sleeve B (quality) and C-alt (Magic Formula) on hand-built point-in-time fundamentals."""

from datetime import date

from homehub_trading.signals.magic import MagicParams, magic_metrics, magic_rebalance
from homehub_trading.signals.quality import (
    QualityParams,
    quality_metrics,
    quality_rebalance,
    quality_reviews,
    rank_quality,
)
from homehub_trading.signals.types import Action, Position
from tests.series import company, some

Q = QualityParams()
DAY = date(2020, 3, 31)


def test_quality_criteria_pass_for_a_compounder() -> None:
    v = company("GOOD").asof(DAY)
    m = quality_metrics(v, price=50.0, p=Q)
    assert m is not None and m.passed == 4
    assert m.roic is not None and m.roic > 0.15
    assert m.leverage is not None and m.leverage < 0  # net cash
    assert m.growth is not None and abs(m.growth - 0.10) < 0.01
    assert m.fcf_yield is not None and abs(m.fcf_yield - m.fcf_yield) < 1e-12


def test_quality_criteria_fail_one_by_one() -> None:
    weak = quality_metrics(company("W", margin=0.03, debt=20e9, cash=0.1e9).asof(DAY), 50.0, Q)
    assert weak is not None and "ROIC FAIL" in weak.checks and "net debt/EBITDA FAIL" in weak.checks
    slow = quality_metrics(company("S", growth_rate=0.01).asof(DAY), 50.0, Q)
    assert slow is not None and "5y revenue growth FAIL" in slow.checks
    burn = quality_metrics(company("B", fcf_margin=-0.1).asof(DAY), 50.0, Q)
    assert burn is not None and not burn.fcf_ok


def test_quality_is_point_in_time() -> None:
    f = company("PIT")
    before = f.asof(date(2020, 2, 19))  # FY2019 is filed on 2020-02-20
    after = f.asof(date(2020, 2, 20))
    assert before.latest is not None and before.latest.end == date(2018, 12, 31)
    assert after.latest is not None and after.latest.end == date(2019, 12, 31)


def test_quality_rebalance_buys_top_with_fcf_yield_and_sells_failures() -> None:
    views = {f"Q{k:02d}": company(f"Q{k:02d}", margin=0.40 - k * 0.005).asof(DAY) for k in range(5)}
    views["BAD"] = company("BAD", margin=0.02, fcf_margin=-0.05).asof(DAY)
    prices = {s: 40.0 for s in views}
    prices["Q04"] = 400.0  # FCF yield below 3 %: not bought
    held = {"BAD": Position("B", "BAD", 10, 40.0, date(2019, 1, 2), 400.0)}
    out = quality_rebalance(DAY, views, prices, held, 2000.0, Q)
    sells = [s.symbol for s in out if s.action == Action.SELL]
    buys = [s for s in out if s.action == Action.BUY]
    assert sells == ["BAD"]
    assert [s.symbol for s in buys] == ["Q00", "Q01", "Q02", "Q03"]
    assert all(abs(s.size_eur - 2000.0 / 15) < 1e-9 for s in buys)


def test_quality_sells_when_out_of_the_top_40() -> None:
    views = {
        f"Q{k:02d}": company(f"Q{k:02d}", margin=0.40 - k * 0.003).asof(DAY) for k in range(45)
    }
    prices = {s: 40.0 for s in views}
    ranked = rank_quality({s: some(quality_metrics(v, 40.0, Q)) for s, v in views.items()})
    last = ranked[-1]
    held = {last: Position("B", last, 1, 40.0, date(2019, 1, 2), 40.0)}
    out = quality_rebalance(DAY, views, prices, held, 2000.0, Q)
    assert any(s.symbol == last and s.action == Action.SELL and "rank" in s.reason[0] for s in out)


def test_quality_review_alert_once_after_30_percent_drop() -> None:
    pos = Position("B", "MSFT", 1, 100.0, date(2019, 1, 2), 100.0)
    assert quality_reviews(DAY, {"MSFT": pos}, {"MSFT": 71.0}, Q) == []
    [r] = quality_reviews(DAY, {"MSFT": pos}, {"MSFT": 69.0}, Q)
    assert r.action == Action.REVIEW and "-31%" in r.reason[0]
    pos.reviewed = True
    assert quality_reviews(DAY, {"MSFT": pos}, {"MSFT": 50.0}, Q) == []


M = MagicParams()


def test_magic_formula_ranks_cheap_and_profitable() -> None:
    v = company("CHEAP", margin=0.30).asof(DAY)
    m = magic_metrics(v, price=20.0, p=M)
    assert m is not None and m.market_cap == 20e9 and m.earnings_yield > 0 and m.roc > 0
    assert magic_metrics(v, price=1.0, p=M) is None  # $1B market cap: too small


def test_magic_rebalance_excludes_financials_and_keeps_top_20() -> None:
    views = {f"M{k:02d}": company(f"M{k:02d}", margin=0.10 + k * 0.01).asof(DAY) for k in range(25)}
    prices = {s: 30.0 for s in views}
    sectors = {s: "Industrials" for s in views}
    sectors["M24"] = "Financials"  # the best one, but excluded
    held = {"M00": Position("C_ALT", "M00", 1, 30.0, date(2019, 1, 2), 30.0)}
    out = magic_rebalance(DAY, views, prices, sectors, held, 2000.0, M)
    buys = {s.symbol for s in out if s.action == Action.BUY}
    assert "M24" not in buys and len(buys) == 20
    assert [s.symbol for s in out if s.action == Action.SELL] == ["M00"]
    assert all(abs(s.size_eur - 2000.0 / 20) < 1e-9 for s in out if s.action == Action.BUY)
