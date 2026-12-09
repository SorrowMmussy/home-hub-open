"""Deterministic tagging and importance rules. No LLM, no network: plain data + regex.

To add a rule, append a row to ``TAG_RULES``, ``TICKERS`` or ``EVENT_RULES`` and add a test case.
Rules are matched case-insensitively on word boundaries.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from homehub_trading.models import HIGH, LOW, MEDIUM


@dataclass(frozen=True)
class TagRule:
    tag: str
    pattern: str
    category: str  # the news category this tag implies
    importance: int  # the news importance this tag implies (the highest match wins)
    regex: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "regex", re.compile(rf"\b(?:{self.pattern})\b", re.IGNORECASE))


# Order matters only for the category: the first matching rule's category wins.
TAG_RULES: tuple[TagRule, ...] = (
    TagRule(
        "fomc", r"FOMC|rate decision|policy statement|dot plot|federal open market", "fed", HIGH
    ),
    TagRule(
        "fed",
        r"Fed|Federal Reserve|Powell|(?<!European )central bank|Fed (?:chair|governor)|"
        r"Waller|Bowman|Philip Jefferson|Lisa Cook|Michael Barr|Miran|Musalem|Goolsbee|Hammack",
        "fed",
        MEDIUM,
    ),
    # Other central banks move US futures overnight. After "fed" (a Fed story stays "fed"),
    # before "rates" ("ECB cuts interest rates" is a central-banks story).
    TagRule(
        "central-banks",
        r"ECB|European Central Bank|Lagarde|Bank of England|BoE|Andrew Bailey|Bank of Japan|BOJ|"
        r"Ueda|Bank of Canada|Macklem|Swiss National Bank|SNB|Schlegel|People's Bank of China|"
        r"PBOC|Bundesbank|monetary policy (?:decisions?|statement|summary|report|meeting)|"
        r"Bank Rate|policy rate|central bankers?",
        "central-banks",
        MEDIUM,
    ),
    TagRule(
        "rates",
        r"interest rates?|rate (?:cut|hike|hikes|cuts)|basis points?|Treasury yields?|"
        r"10-year yield|bond yields?",
        "fed",
        MEDIUM,
    ),
    TagRule("cpi", r"CPI|consumer price index|consumer prices", "macro", HIGH),
    TagRule("inflation", r"inflation|PCE|PPI|producer prices?|price index", "macro", MEDIUM),
    TagRule(
        "jobs",
        r"nonfarm payrolls?|payrolls?|jobs report|jobless claims|unemployment rate|"
        r"employment situation|JOLTS|job openings",
        "macro",
        HIGH,
    ),
    TagRule("gdp", r"GDP|gross domestic product", "macro", HIGH),
    TagRule(
        "recession", r"recessions?|economic slowdown|hard landing|soft landing", "macro", MEDIUM
    ),
    TagRule(
        "tariffs",
        r"tariffs?|trade war|trade deal|import duties|export controls?|sanctions?",
        "geopolitics",
        MEDIUM,
    ),
    TagRule(
        "energy",
        r"crude oil|crude|oil prices?|Brent|WTI|OPEC|natural gas|gasoline|diesel|petroleum|"
        r"oil (?:inventories|stocks|supply|demand|output)|refiner(?:y|ies)|EIA|LNG",
        "energy",
        LOW,
    ),
    TagRule(
        "geopolitics",
        r"war|missile|invasion|ceasefire|OPEC|Middle East|Ukraine|Russia|China|Taiwan|Iran",
        "geopolitics",
        LOW,
    ),
    TagRule(
        "insider",
        r"insider (?:buying|selling|sales?|purchases?|transactions?|filings?)|Form 4",
        "insider",
        LOW,
    ),
    TagRule(
        "earnings",
        r"earnings|quarterly results|EPS|revenue (?:beat|miss)|guidance|beats estimates|"
        r"misses estimates|8-K item 2\.02",
        "earnings",
        MEDIUM,
    ),
    TagRule(
        "sp500",
        r"S&P 500|S&P500|SPX|SPY|ES futures|E-mini|stock futures|Wall Street|Dow Jones|Nasdaq",
        "general",
        LOW,
    ),
)

# The ~50 largest S&P 500 names (the same list as sources/edgar.py): ticker -> extra name
# patterns. The ticker itself always matches ($AAPL / AAPL).
TICKERS: dict[str, str] = {
    "AAPL": r"Apple",
    "MSFT": r"Microsoft",
    "NVDA": r"Nvidia",
    "AMZN": r"Amazon",
    "GOOGL": r"Alphabet|Google",
    "META": r"Meta Platforms|Facebook",
    "TSLA": r"Tesla",
    "AVGO": r"Broadcom",
    "BRK.B": r"Berkshire Hathaway",
    "JPM": r"JPMorgan",
    "LLY": r"Eli Lilly",
    "V": r"Visa Inc",
    "XOM": r"Exxon|ExxonMobil",
    "UNH": r"UnitedHealth",
    "MA": r"Mastercard",
    "COST": r"Costco",
    "WMT": r"Walmart",
    "NFLX": r"Netflix",
    "ORCL": r"Oracle",
    "JNJ": r"Johnson & Johnson",
    "PLTR": r"Palantir",
    "HD": r"Home Depot",
    "PG": r"Procter & Gamble|P&G",
    "ABBV": r"AbbVie",
    "BAC": r"Bank of America|BofA",
    "KO": r"Coca[- ]Cola",
    "GE": r"GE Aerospace|General Electric",
    "CVX": r"Chevron",
    "CSCO": r"Cisco",
    "AMD": r"Advanced Micro Devices",
    "WFC": r"Wells Fargo",
    "CRM": r"Salesforce",
    "PM": r"Philip Morris",
    "IBM": r"International Business Machines",
    "ABT": r"Abbott Laboratories|Abbott Labs",
    "MS": r"Morgan Stanley",
    "GS": r"Goldman Sachs",
    "LIN": r"Linde",
    "MCD": r"McDonald's|McDonald\u2019s|McDonalds",
    "DIS": r"Disney",
    "MRK": r"Merck",
    "RTX": r"Raytheon|RTX Corp",
    "PEP": r"PepsiCo|Pepsi",
    "NOW": r"ServiceNow",
    "T": r"AT&T",
    "CAT": r"Caterpillar",
    "INTU": r"Intuit",
    "UBER": r"Uber Technologies|Uber",
    "TMO": r"Thermo Fisher",
    "VZ": r"Verizon",
}
# Tickers that are also common words are only matched with a ``$`` in front or by company name.
# RTX is also a graphics card.
_AMBIGUOUS = {
    *("V", "MA", "META", "COST", "HD", "PG", "KO", "GE", "CRM", "PM"),
    *("ABT", "MS", "GS", "LIN", "DIS", "NOW", "T", "CAT", "UBER", "RTX"),
}


def _ticker_regex(ticker: str, names: str) -> re.Pattern[str]:
    t = re.escape(ticker)
    sym = rf"\${t}\b" if ticker in _AMBIGUOUS else rf"(?<![\w$])\$?{t}\b"
    # Tickers are case-sensitive; company names are not.
    return re.compile(rf"{sym}|(?i:\b(?:{names})\b)")


TICKER_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (t, _ticker_regex(t, n)) for t, n in TICKERS.items()
)


# Source tags that fix the category and cap the importance, whatever the text says: a forum
# post or a routine insider filing that names Nvidia and the Fed is still not market news.
LOW_KEY_TAGS: dict[str, int] = {"social": LOW, "insider": LOW}


@dataclass(frozen=True)
class Classification:
    category: str
    importance: int
    tags: list[str]
    tickers: list[str]


def classify(
    text: str, default_category: str = "general", extra_tags: Iterable[str] = ()
) -> Classification:
    """Tags, tickers, category and importance for a headline (+ summary).

    ``extra_tags`` are tags the source already knows (e.g. EDGAR item 2.02 = earnings).
    """
    tags: list[str] = []
    category: str | None = None
    importance = LOW
    for rule in TAG_RULES:
        if rule.regex.search(text):
            tags.append(rule.tag)
            category = category or rule.category
            importance = max(importance, rule.importance)
    tickers = [t for t, rx in TICKER_RULES if rx.search(text)]
    if tickers:
        tags.append("megacap")
        importance = max(importance, MEDIUM)
        if category is None or category == "general":
            category = "earnings" if "earnings" in tags else "company"
    for tag in extra_tags:
        if tag not in tags:
            tags.append(tag)
    if "earnings" in tags and category in (None, "general", "company"):
        category = "earnings"
    if default_category != "general" and category in (None, "general", "geopolitics"):
        category = default_category  # e.g. everything from the Fed feed is "fed"
    for tag in extra_tags:  # what the source says it is beats what the words look like
        if tag in LOW_KEY_TAGS:
            category, importance = tag, min(importance, LOW_KEY_TAGS[tag])
            break
    return Classification(category or default_category, importance, tags, tickers)


# --------------------------------------------------------------------------- calendar events


@dataclass(frozen=True)
class EventRule:
    pattern: str
    importance: int
    category: str
    # Events of one family at the same moment from two sources are one event (e.g. GDP from
    # BEA and from FRED). Empty: never merged across sources.
    family: str = ""
    regex: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "regex", re.compile(self.pattern, re.IGNORECASE))


# First match wins. Anything not listed is LOW / "macro".
EVENT_RULES: tuple[EventRule, ...] = (
    # Regional / detailed releases that only share a keyword with the big ones.
    EventRule(r"\bby (county|state)\b|\bstate unemployment insurance\b", LOW, "growth"),
    EventRule(r"\bFOMC\b.*\b(decision|statement|press conference|projections|SEP)\b", HIGH, "fed"),
    EventRule(r"\bFOMC\b.*\bminutes\b", MEDIUM, "fed"),
    EventRule(r"consumer price index|\bCPI\b", HIGH, "inflation", "cpi"),
    EventRule(r"employment situation|nonfarm payroll|\bNFP\b", HIGH, "jobs", "nfp"),
    EventRule(r"personal income and outlays|\bPCE\b", HIGH, "inflation", "pce"),
    EventRule(r"\bGDP \(Third Estimate\)", MEDIUM, "growth", "gdp"),
    EventRule(r"gross domestic product|\bGDP\b", HIGH, "growth", "gdp"),
    EventRule(r"producer price index|\bPPI\b", MEDIUM, "inflation", "ppi"),
    EventRule(r"job openings|\bJOLTS\b", MEDIUM, "jobs", "jolts"),
    EventRule(r"jobless claims|unemployment insurance weekly claims", MEDIUM, "jobs", "claims"),
    EventRule(r"\bretail sales\b|sales for retail", MEDIUM, "growth", "retail"),
    EventRule(r"employment cost index|real earnings", MEDIUM, "jobs"),
    EventRule(r"international trade in goods and services", MEDIUM, "trade", "trade"),
    EventRule(r"durable goods", MEDIUM, "growth", "durables"),
    EventRule(r"consumer sentiment|surveys of consumers|consumer confidence", MEDIUM, "sentiment"),
    EventRule(r"\bISM\b.*\bPMI\b", MEDIUM, "growth"),
    EventRule(r"\bADP\b.*employment", MEDIUM, "jobs"),
    EventRule(r"housing starts|new residential construction", LOW, "housing", "starts"),
    EventRule(r"new (home|residential) sales", LOW, "housing", "new-home-sales"),
    EventRule(r"industrial production", LOW, "growth"),
    EventRule(r"empire state|business outlook survey|philadelphia fed", LOW, "growth"),
    EventRule(r"\bECB\b.*\b(rate decision|press conference)\b", MEDIUM, "central-banks"),
    EventRule(r"petroleum status report|crude oil inventories", MEDIUM, "energy"),
    EventRule(r"commitments of traders", LOW, "positioning"),
    EventRule(r"\b(10|20|30)-Year (Note|Bond)\b", MEDIUM, "treasury"),
    EventRule(
        r"\b(Bill|Note|Bond|TIPS|FRN)\b.*auction|auction.*\b(Bill|Note|Bond)\b", LOW, "treasury"
    ),
)


def _event_rule(name: str) -> EventRule | None:
    for rule in EVENT_RULES:
        if rule.regex.search(name):
            return rule
    return None


def event_importance(name: str) -> tuple[int, str]:
    """``(importance, category)`` for a calendar event name."""
    rule = _event_rule(name)
    return (rule.importance, rule.category) if rule else (LOW, "macro")


def event_family(name: str) -> str:
    """The release family (``cpi``, ``gdp``, ...) used to merge one release seen by two
    sources; ``""`` when the event is never merged."""
    rule = _event_rule(name)
    return rule.family if rule else ""
