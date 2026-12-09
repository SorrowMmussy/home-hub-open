"""Module configuration, read from ``HUB_TRADING_*`` environment variables.

- ``HUB_TRADING_SOURCES_ENABLED``: comma list of sources to switch on that are off by default
  (``edgar``, ``bls``).
- ``HUB_TRADING_SOURCES_DISABLED``: comma list of sources to switch off.
- ``HUB_TRADING_FEEDS``: replaces the default headline feed list (not the official feeds),
  ``name=url,name=url`` (names: lower case letters, digits, ``-``).
- ``HUB_TRADING_SEC_CONTACT``: contact e-mail the SEC requires in the User-Agent (edgar only).
- ``HUB_TRADING_FRED_API_KEY``: FRED API key (fred only; without it the source is skipped).
  Only ever sent to api.stlouisfed.org, never logged or stored.
- ``HUB_TRADING_HOST_INTERVAL``: seconds between two requests to one host (default 2, min 1).
- ``HUB_TRADING_ROBOTS_IGNORE_HOSTS``: hosts whose robots.txt the owner has decided to ignore.
  Empty by default; only set this after reading the site's terms.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

# Public headline feeds, each checked live on 2026-11-24 (answers our bot, robots.txt allows it,
# stories from the same day).
DEFAULT_FEEDS: tuple[tuple[str, str], ...] = (
    ("cnbc-top", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("cnbc-economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    ("cnbc-finance", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
    ("cnbc-investing", "https://www.cnbc.com/id/15839069/device/rss/rss.html"),
    ("cnbc-earnings", "https://www.cnbc.com/id/15839135/device/rss/rss.html"),
    ("cnbc-tech", "https://www.cnbc.com/id/19854910/device/rss/rss.html"),
    ("marketwatch-top", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("marketwatch-bulletins", "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
    ("wsj-markets", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
    ("wsj-business", "https://feeds.content.dowjones.io/public/rss/WSJcomUSBusiness"),
    ("bloomberg-markets", "https://feeds.bloomberg.com/markets/news.rss"),
    ("ft-markets", "https://www.ft.com/markets?format=rss"),
    ("seekingalpha-news", "https://seekingalpha.com/market_currents.xml"),
    ("investing-stocks", "https://www.investing.com/rss/news_25.rss"),
    ("nyt-business", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"),
    ("nyt-economy", "https://rss.nytimes.com/services/xml/rss/nyt/Economy.xml"),
    ("bbc-business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("guardian-business", "https://www.theguardian.com/business/rss"),
)
# bls: www.bls.gov answers 403 to bots; the fred source carries the BLS release dates instead.
DISABLED_BY_DEFAULT = frozenset({"edgar", "bls"})
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _split(value: str | None) -> list[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]


@dataclass(frozen=True)
class TradingConfig:
    feeds: tuple[tuple[str, str], ...] = DEFAULT_FEEDS
    enabled: frozenset[str] = frozenset()
    disabled: frozenset[str] = frozenset()
    sec_contact: str = field(default="", repr=False)
    fred_api_key: str = field(default="", repr=False)
    host_interval: float = 2.0
    robots_ignore_hosts: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for name, url in self.feeds:
            if not _NAME.match(name):
                raise ValueError(f"HUB_TRADING_FEEDS: bad feed name {name!r}")
            if not url.startswith("https://") and not url.startswith("http://"):
                raise ValueError(f"HUB_TRADING_FEEDS: feed {name} needs an http(s) URL")
        if self.host_interval < 1:
            raise ValueError("HUB_TRADING_HOST_INTERVAL must be at least 1 second")

    def is_enabled(self, name: str) -> bool:
        if name in self.disabled:
            return False
        return name not in DISABLED_BY_DEFAULT or name in self.enabled

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "TradingConfig":
        e = os.environ if env is None else env
        feeds = DEFAULT_FEEDS
        if (e.get("HUB_TRADING_FEEDS") or "").strip():
            pairs = []
            for part in _split(e.get("HUB_TRADING_FEEDS")):
                name, sep, url = part.partition("=")
                if not sep:
                    raise ValueError("HUB_TRADING_FEEDS: use name=url,name=url")
                pairs.append((name.strip().lower(), url.strip()))
            feeds = tuple(pairs)
        return cls(
            feeds=feeds,
            enabled=frozenset(n.lower() for n in _split(e.get("HUB_TRADING_SOURCES_ENABLED"))),
            disabled=frozenset(n.lower() for n in _split(e.get("HUB_TRADING_SOURCES_DISABLED"))),
            sec_contact=(e.get("HUB_TRADING_SEC_CONTACT") or "").strip(),
            fred_api_key=(e.get("HUB_TRADING_FRED_API_KEY") or "").strip(),
            host_interval=float((e.get("HUB_TRADING_HOST_INTERVAL") or "2").strip()),
            robots_ignore_hosts=frozenset(
                h.lower() for h in _split(e.get("HUB_TRADING_ROBOTS_IGNORE_HOSTS"))
            ),
        )
