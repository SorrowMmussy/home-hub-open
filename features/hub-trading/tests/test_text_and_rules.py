"""Text cleaning, dedupe keys, UTC/ET + DST conversion, tagging and importance rules."""

from datetime import UTC, date, datetime, time

import pytest

from homehub_trading import rules
from homehub_trading.models import HIGH, LOW, MEDIUM
from homehub_trading.text import (
    canonical_url,
    dedupe_keys,
    et_day_bounds,
    et_to_utc,
    normalize_title,
    parse_12h,
    parse_feed_date,
    plain_text,
    utc_to_et,
)

# ------------------------------------------------------------------------------- text


def test_plain_text_strips_html_scripts_and_entities() -> None:
    raw = "<p>Rates <b>held</b>&amp;steady</p><script>alert(1)</script><style>p{}</style>\x07"
    assert plain_text(raw, 100) == "Rates held&steady"


def test_plain_text_decodes_double_escaped_html_as_text_only() -> None:
    assert plain_text("&lt;p&gt;Two cuts&lt;/p&gt;", 100) == "<p>Two cuts</p>"


def test_plain_text_caps_length() -> None:
    out = plain_text("word " * 100, 20)
    assert len(out) <= 20
    assert out.endswith("…")


def test_canonical_url_ignores_scheme_www_tracking_and_slash() -> None:
    a = canonical_url("https://news.example.com/a/b.html?utm_source=rss&mod=top")
    b = canonical_url("http://www.news.example.com/a/b.html/?cmpid=x#top")
    assert a == b == "news.example.com/a/b.html"
    assert canonical_url("https://x.example/a?id=2") != canonical_url("https://x.example/a?id=3")


def test_dedupe_keys_title_normalization() -> None:
    assert normalize_title("Fed Holds Rates!  Steady") == "fed holds rates steady"
    h1, t1, u1 = dedupe_keys("Fed holds", "https://a.example/x")
    h2, t2, u2 = dedupe_keys("FED HOLDS", "https://b.example/x")
    assert t1 == t2 and u1 != u2 and h1 != h2


# ------------------------------------------------------------------------------- time


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Wed, 18 Mar 2026 18:05:00 GMT", datetime(2026, 3, 18, 18, 5)),
        ("Wed, 18 Mar 2026 21:30:00 -0400", datetime(2026, 3, 19, 1, 30)),
        ("2026-03-18T14:10:00-04:00", datetime(2026, 3, 18, 18, 10)),
        ("2026-03-11T12:31:00Z", datetime(2026, 3, 11, 12, 31)),
        ("2026-03-18 15:00:00", datetime(2026, 3, 18, 15, 0)),
        ("not a date", None),
        ("", None),
    ],
)
def test_parse_feed_date(value: str, expected: datetime | None) -> None:
    assert parse_feed_date(value) == expected


def test_et_to_utc_handles_daylight_saving() -> None:
    # 8:30 ET is 13:30 UTC in winter (EST) and 12:30 UTC in summer (EDT).
    assert et_to_utc(date(2026, 1, 9), time(8, 30)) == datetime(2026, 1, 9, 13, 30)
    assert et_to_utc(date(2026, 7, 2), time(8, 30)) == datetime(2026, 7, 2, 12, 30)
    # DST started on 2026-03-08: the Friday before is EST, the Monday after is EDT.
    assert et_to_utc(date(2026, 3, 6), time(8, 30)) == datetime(2026, 3, 6, 13, 30)
    assert et_to_utc(date(2026, 3, 9), time(8, 30)) == datetime(2026, 3, 9, 12, 30)
    # ... and ended on 2026-11-01.
    assert et_to_utc(date(2026, 10, 30), time(14)) == datetime(2026, 10, 30, 18, 0)
    assert et_to_utc(date(2026, 11, 2), time(14)) == datetime(2026, 11, 2, 19, 0)


def test_utc_to_et_and_day_bounds() -> None:
    et = utc_to_et(datetime(2026, 7, 2, 12, 30))
    assert (et.hour, et.minute, et.utcoffset().total_seconds()) == (8, 30, -4 * 3600)  # type: ignore[union-attr]
    assert et.astimezone(UTC).replace(tzinfo=None) == datetime(2026, 7, 2, 12, 30)
    start, end = et_day_bounds(date(2026, 3, 8))  # a 23-hour day
    assert start == datetime(2026, 3, 8, 5, 0)
    assert end == datetime(2026, 3, 9, 4, 0)


def test_parse_12h() -> None:
    assert parse_12h("01:00 PM") == time(13, 0)
    assert parse_12h("11:30 AM") == time(11, 30)
    assert parse_12h("12:00 PM") == time(12, 0)
    assert parse_12h("12:15 a.m.") == time(0, 15)
    assert parse_12h("") is None
    assert parse_12h("13:00") is None


# ------------------------------------------------------------------------------ rules


@pytest.mark.parametrize(
    ("text", "tags", "category", "importance"),
    [
        ("FOMC statement: Fed holds rates", {"fomc", "fed"}, "fed", HIGH),
        ("Powell says the central bank will be patient", {"fed"}, "fed", MEDIUM),
        ("US CPI rises 0.3% in February", {"cpi"}, "macro", HIGH),
        ("Nonfarm payrolls beat; unemployment rate 4.1%", {"jobs"}, "macro", HIGH),
        ("GDP grew 2.1% in the third quarter", {"gdp"}, "macro", HIGH),
        ("PPI cools as producer prices slip", {"inflation"}, "macro", MEDIUM),
        ("New tariffs on steel imports", {"tariffs"}, "geopolitics", MEDIUM),
        ("Recession odds climb", {"recession"}, "macro", MEDIUM),
        ("S&P 500 closes at record", {"sp500"}, "general", LOW),
        ("Local bakery wins award", set(), "general", LOW),
    ],
)
def test_tag_rules(text: str, tags: set[str], category: str, importance: int) -> None:
    c = rules.classify(text)
    assert set(c.tags) == tags
    assert c.category == category
    assert c.importance == importance


def test_tickers_by_symbol_and_name() -> None:
    c = rules.classify("Nvidia and $AAPL first; MSFT next, Alphabet last")
    assert c.tickers == ["AAPL", "MSFT", "NVDA", "GOOGL"]
    assert "megacap" in c.tags
    assert c.category == "company"
    assert c.importance == MEDIUM


def test_earnings_with_ticker_is_earnings() -> None:
    c = rules.classify("Tesla earnings call starts at five")
    assert c.tickers == ["TSLA"]
    assert c.category == "earnings"


def test_ambiguous_tickers_need_a_dollar_sign() -> None:
    assert rules.classify("V-shaped recovery, MA crossover, meta analysis at cost").tickers == []
    assert rules.classify("$V and $MA rise").tickers == ["V", "MA"]
    assert rules.classify("aapl lowercase is not a ticker").tickers == []


def test_tim_cook_is_not_a_fed_governor() -> None:
    assert "fed" not in rules.classify("Tim Cook unveils new iPhone").tags
    assert "fed" in rules.classify("Lisa Cook speaks on inflation").tags


def test_default_category_from_the_source() -> None:
    assert rules.classify("Board announces approval of application", "fed").category == "fed"
    assert rules.classify("US CPI rises", "fed").category == "macro"  # a real match wins


def test_rules_are_data() -> None:
    names = [r.tag for r in rules.TAG_RULES]
    assert len(names) == len(set(names))
    assert {"fomc", "fed", "cpi", "jobs", "gdp", "tariffs", "earnings"} <= set(names)
    assert {"AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA"} <= set(rules.TICKERS)


@pytest.mark.parametrize(
    ("name", "importance", "category"),
    [
        ("Consumer Price Index for February 2026", HIGH, "inflation"),
        ("Employment Situation for February 2026", HIGH, "jobs"),
        ("FOMC rate decision (statement)", HIGH, "fed"),
        ("FOMC press conference", HIGH, "fed"),
        ("FOMC Summary of Economic Projections (SEP)", HIGH, "fed"),
        ("FOMC minutes", MEDIUM, "fed"),
        ("Personal Income and Outlays, January 2026", HIGH, "inflation"),
        ("Gross Domestic Product, 4th Quarter 2025 (Advance Estimate)", HIGH, "growth"),
        ("Producer Price Index for October 2026", MEDIUM, "inflation"),
        ("Job Openings and Labor Turnover Survey for September 2026", MEDIUM, "jobs"),
        ("Treasury 10-Year Note auction ($39B)", MEDIUM, "treasury"),
        ("Treasury 13-Week Bill auction", LOW, "treasury"),
        ("Travel and Tourism Satellite Account, 2025", LOW, "macro"),
        ("GDP by County and Personal Income by County, 2025", LOW, "growth"),
        ("GDP (Third Estimate), Industries, Corporate Profits, 3rd Quarter 2026", MEDIUM, "growth"),
        ("GDP (Advance Estimate), 4th Quarter and Year 2026", HIGH, "growth"),
    ],
)
def test_event_importance(name: str, importance: int, category: str) -> None:
    assert rules.event_importance(name) == (importance, category)
