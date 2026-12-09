"""Source adapters and the registry that builds them from config.

Adding a source: write a class with ``name``, ``kind``, ``min_interval`` and
``fetch(client, now) -> Batch`` (see :mod:`homehub_trading.sources.base`), add it to
:func:`all_sources`, and add a fixture + parser test. Nothing else needs to change.

Slots for later (not built in v1, they need an account or a key):

- ``ibkr-news``: IBKR news through the TWS / Client Portal API (``reqNewsProviders``,
  ``reqHistoricalNews``). Read-only; it must never share code with order handling.
- ``finnhub``: Finnhub market news + economic calendar (key: ``FINNHUB_API_KEY``), would fill
  ``forecast`` / ``actual`` on calendar events.
- ``alphavantage``: Alpha Vantage NEWS_SENTIMENT (key: ``ALPHAVANTAGE_API_KEY``).
- ``earnings``: an earnings calendar (dates ahead) for the top 50 names. No free source allows
  a bot without a key (checked 2026-11-24: Nasdaq's calendar API and RSS are disallowed by
  robots.txt, Yahoo's feeds are gone). Build it on Finnhub ``/calendar/earnings`` (free key,
  ``FINNHUB_API_KEY``) or Alpha Vantage ``EARNINGS_CALENDAR``, as a calendar source that
  raises ``SourceSkipped`` without its key. Until then earnings show up after the fact: EDGAR
  8-K item 2.02 and the ``cnbc-earnings`` feed.
- ``reddit``: r/stocks, r/wallstreetbets, r/economics. reddit.com's robots.txt disallows every
  bot, so the public JSON is out. The legal way is Reddit's official OAuth API with a free
  personal "script" app (``REDDIT_CLIENT_ID`` / ``REDDIT_CLIENT_SECRET``). Pass the tag
  ``social``: ``rules.LOW_KEY_TAGS`` already keeps such items in the ``social`` category at
  low importance.

Keyed sources read their key from the environment at run time, are disabled by default
and must refuse to run without a key, like :class:`EdgarSource` does with its contact, or
skip cleanly (raise ``SourceSkipped``) like :class:`FredSource`.
"""

from datetime import timedelta

from homehub_trading.config import TradingConfig
from homehub_trading.sources import gdelt
from homehub_trading.sources.base import Batch, EventDraft, NewsDraft, Source
from homehub_trading.sources.calendars import (
    BEA_ICS,
    BLS_ICS,
    FomcSource,
    IcsCalendarSource,
    TreasurySource,
)
from homehub_trading.sources.edgar import EdgarSource
from homehub_trading.sources.feeds import FeedSource
from homehub_trading.sources.fred import FredSource
from homehub_trading.sources.gdelt import GdeltSource
from homehub_trading.sources.schedules import (
    CensusSource,
    CftcCotSource,
    EcbMeetingsSource,
    EiaPetroleumSource,
)

FED_PRESS = "https://www.federalreserve.gov/feeds/press_all.xml"
FED_SPEECHES = "https://www.federalreserve.gov/feeds/speeches.xml"

OFFICIAL_INTERVAL = timedelta(minutes=15)  # official feeds change a few times a day
CB = "central-banks"

# Official feeds: (name, url, category, tags). Each checked live on 2026-11-24.
# The ECB feed carries press releases, speeches and interviews in one.
OFFICIAL_FEEDS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("ecb-press", "https://www.ecb.europa.eu/rss/press.html", CB, (CB, "ecb")),
    ("boe-news", "https://www.bankofengland.co.uk/rss/news", CB, (CB, "boe")),
    ("boe-speeches", "https://www.bankofengland.co.uk/rss/speeches", CB, (CB, "boe", "cb-speech")),
    ("boj-news", "https://www.boj.or.jp/en/rss/whatsnew.xml", CB, (CB, "boj")),
    ("boc-press", "https://www.bankofcanada.ca/content_type/press-releases/feed/", CB, (CB, "boc")),
    (
        "boc-speeches",
        "https://www.bankofcanada.ca/content_type/speeches/feed/",
        CB,
        (CB, "boc", "cb-speech"),
    ),
    ("snb-press", "https://www.snb.ch/public/en/rss/pressrel", CB, (CB, "snb")),
    ("snb-speeches", "https://www.snb.ch/public/en/rss/speeches", CB, (CB, "snb", "cb-speech")),
    ("bis-speeches", "https://www.bis.org/doclist/cbspeeches.rss", CB, (CB, "cb-speech")),
    ("eia-today", "https://www.eia.gov/rss/todayinenergy.xml", "energy", ("energy", "eia")),
    ("eia-press", "https://www.eia.gov/rss/press_rss.xml", "energy", ("energy", "eia")),
    ("cftc-press", "https://www.cftc.gov/RSS/RSSGP/rssgp.xml", "regulation", ("cftc",)),
    ("sec-press", "https://www.sec.gov/news/pressreleases.rss", "regulation", ("sec",)),
    ("whitehouse-news", "https://www.whitehouse.gov/news/feed/", "policy", ("white-house",)),
)

# Hosts that asked for a slower pace than the default.
HOST_INTERVALS = {"api.gdeltproject.org": gdelt.HOST_INTERVAL}


def all_sources(config: TradingConfig) -> list[Source]:
    """Every known source, enabled or not, in run order."""
    sources: list[Source] = [
        IcsCalendarSource("bls", BLS_ICS, "https://www.bls.gov/schedule/news_release/"),
        IcsCalendarSource("bea", BEA_ICS, "https://www.bea.gov/news/schedule"),
        FredSource(api_key=config.fred_api_key),
        FomcSource(),
        TreasurySource(),
        CensusSource(),
        EcbMeetingsSource(),
        EiaPetroleumSource(),
        CftcCotSource(),
        FeedSource("fed-press", FED_PRESS, "fed", ("fed",)),
        FeedSource("fed-speeches", FED_SPEECHES, "fed", ("fed", "fed-speech")),
    ]
    sources += [
        FeedSource(name, url, category, tags, min_interval=OFFICIAL_INTERVAL)
        for name, url, category, tags in OFFICIAL_FEEDS
    ]
    sources += [FeedSource(name, url) for name, url in config.feeds]
    sources += [GdeltSource(), EdgarSource(contact=config.sec_contact)]
    return sources


def enabled_sources(config: TradingConfig) -> list[Source]:
    return [s for s in all_sources(config) if config.is_enabled(s.name)]


__all__ = [
    "HOST_INTERVALS",
    "Batch",
    "EventDraft",
    "NewsDraft",
    "Source",
    "all_sources",
    "enabled_sources",
]
