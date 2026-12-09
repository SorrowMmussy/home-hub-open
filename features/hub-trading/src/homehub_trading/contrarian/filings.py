"""SEC EDGAR for sleeve D: the companies' facts and profiles, and where the parsed facts are kept.

Every request carries the contact User-Agent the SEC asks for (``HUB_TRADING_SEC_CONTACT``);
without the contact no request is made (:class:`~homehub_trading.sources.edgar.MissingContact`).
Only ``data.sec.gov`` and ``www.sec.gov/files`` are read: nothing under ``/cgi-bin/``, which the
SEC's robots.txt disallows.

``<cache>/fundamentals.sqlite`` holds the parsed :class:`Fundamentals` of every company the
scanner knows (a few hundred kB each instead of the 5-20 MB of raw JSON). It can be rebuilt
from the SEC at any time; only the jobs read it.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from defusedxml import ElementTree

from homehub_trading.contrarian.net import Fetcher
from homehub_trading.data.edgar import ANNUAL_FORMS, COMPANYFACTS, parse_companyfacts
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.parsers import ParseError
from homehub_trading.sources.edgar import SUBMISSIONS, EdgarSource
from homehub_trading.text import parse_feed_date

TICKERS = "https://www.sec.gov/files/company_tickers_exchange.json"
XBRL_FEED = "https://www.sec.gov/Archives/edgar/usgaap.rss.xml"
FORM_INDEX = "https://www.sec.gov/Archives/edgar/daily-index/{year}/QTR{quarter}/form.{day}.idx"
SEC_HOSTS = ("data.sec.gov", "www.sec.gov")
# The reports that change a company's numbers: a new one queues a refresh of its facts.
REPORT_FORMS = frozenset(
    {"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A", "10-KT", "10-QT"}
)
FRAMES = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{period}.json"
# The SEC names countries; the caution list and the UI use ISO codes for the common ones.
COUNTRY_CODES = {
    "china": "CN",
    "hong kong": "HK",
    "cayman islands": "KY",
    "bermuda": "BM",
    "british virgin islands": "VG",
    "canada": "CA",
    "united kingdom": "GB",
    "ireland": "IE",
    "israel": "IL",
    "netherlands": "NL",
    "switzerland": "CH",
    "germany": "DE",
    "france": "FR",
    "japan": "JP",
    "singapore": "SG",
    "taiwan": "TW",
    "india": "IN",
    "brazil": "BR",
    "luxembourg": "LU",
    "australia": "AU",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS fundamentals (
    cik INTEGER PRIMARY KEY, symbol TEXT NOT NULL, fetched_at TEXT NOT NULL,
    newest_end TEXT, newest_filed TEXT, payload TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Profile:
    """What ``submissions`` says about a company (third-party text: plain data)."""

    name: str
    sic: int | None
    country: str  # ISO code where known, else the SEC's own name; "US" for a US address
    former_names: tuple[str, ...]
    files_annual: bool  # a 10-K, 20-F or 40-F among its recent filings


def parse_profile(body: bytes) -> Profile:
    try:
        data = json.loads(body)
        forms = data["filings"]["recent"]["form"]
        if not isinstance(forms, list):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ParseError("EDGAR answered JSON that is not a submissions index") from None
    sic = str(data.get("sic") or "").strip()
    address = (data.get("addresses") or {}).get("business") or {}
    if address.get("isForeignLocation"):
        named = str(address.get("country") or address.get("stateOrCountryDescription") or "")
        country = COUNTRY_CODES.get(named.strip().lower(), named.strip())
    else:
        country = "US" if address else ""
    former = [
        str(f.get("name") or "") for f in data.get("formerNames") or [] if isinstance(f, dict)
    ]
    return Profile(
        name=str(data.get("name") or "").strip(),
        sic=int(sic) if sic.isdigit() else None,
        country=country[:60],
        former_names=tuple(n.strip() for n in former if n.strip()),
        files_annual=any(str(f) in ANNUAL_FORMS for f in forms),
    )


def parse_frame(body: bytes) -> dict[int, tuple[date, float]]:
    """A ``frames`` answer -> CIK -> (period end, value); the newest end of a CIK wins."""
    try:
        rows = json.loads(body)["data"]
        if not isinstance(rows, list):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ParseError("EDGAR answered JSON that is not a frame") from None
    out: dict[int, tuple[date, float]] = {}
    for r in rows:
        try:
            cik, end, value = int(r["cik"]), date.fromisoformat(r["end"]), float(r["val"])
        except (KeyError, TypeError, ValueError):
            continue
        if cik not in out or end > out[cik][0]:
            out[cik] = (end, value)
    return out


@dataclass(frozen=True)
class Filed:
    """One filing named by the SEC's XBRL feed or its daily form index."""

    cik: int
    form: str
    filed: date
    accession: str = ""
    published: datetime | None = None  # naive UTC; the feed only


def parse_xbrl_feed(body: bytes) -> list[Filed]:
    """``usgaap.rss.xml`` -> the reports it lists (10-K, 10-Q, 20-F, 40-F and amendments),
    newest first as the feed has them. Third-party XML: parsed with defusedxml, data only."""
    try:
        root = ElementTree.fromstring(body)
    except Exception:
        raise ParseError("the SEC's XBRL feed is not XML") from None
    out: list[Filed] = []
    for item in root.iter("item"):
        fields = {node.tag.rsplit("}", 1)[-1]: (node.text or "").strip() for node in item.iter()}
        form = fields.get("formType", "").upper()
        try:
            cik = int(fields.get("cikNumber", ""))
            filed = datetime.strptime(fields.get("filingDate", ""), "%m/%d/%Y").date()
        except ValueError:
            continue
        if form in REPORT_FORMS and cik > 0:
            out.append(
                Filed(
                    cik,
                    form,
                    filed,
                    fields.get("accessionNumber", ""),
                    parse_feed_date(fields.get("pubDate")),
                )
            )
    return out


def parse_form_index(body: bytes) -> list[Filed]:
    """A daily ``form.YYYYMMDD.idx`` -> the reports filed that day. The file is fixed-width
    text: form type, company name, CIK, date filed, file name; the last three have no spaces,
    so each line is read from its end."""
    out: list[Filed] = []
    for line in body.decode("latin-1", errors="replace").splitlines():
        parts = line.split()
        if len(parts) < 5 or not parts[-1].startswith("edgar/"):
            continue
        day = parts[-2].replace("-", "")
        try:
            cik, filed = int(parts[-3]), datetime.strptime(day, "%Y%m%d").date()
        except ValueError:
            continue
        form = next((f for f in REPORT_FORMS if line.upper().startswith(f + " ")), "")
        if form and cik > 0:
            accession = parts[-1].rsplit("/", 1)[-1].removesuffix(".txt")
            out.append(Filed(cik, form, filed, accession))
    return out


def form_index_url(day: date) -> str:
    return FORM_INDEX.format(
        year=day.year, quarter=(day.month - 1) // 3 + 1, day=day.strftime("%Y%m%d")
    )


class Sec:
    """The SEC requests sleeve D makes, each with the contact User-Agent."""

    def __init__(self, fetcher: Fetcher, contact: str) -> None:
        self.fetcher = fetcher
        self.headers = {"User-Agent": EdgarSource(contact=contact).user_agent()}  # MissingContact

    def get(self, url: str) -> bytes:
        return self.fetcher.get(url, headers=self.headers).body

    def companyfacts(self, cik: int, symbol: str) -> tuple[Fundamentals, bytes]:
        body = self.get(COMPANYFACTS.format(cik=cik))
        facts = parse_companyfacts(body, symbol)
        facts.cik = facts.cik or cik
        return facts, body

    def profile(self, cik: int) -> Profile:
        return parse_profile(self.get(SUBMISSIONS.format(cik=cik)))

    def tickers(self) -> bytes:
        return self.get(TICKERS)

    def frame(self, tag: str, period: str) -> dict[int, tuple[date, float]]:
        return parse_frame(self.get(FRAMES.format(tag=tag, period=period)))

    def xbrl_feed(self) -> list[Filed]:
        """The newest XBRL filings of every filer (one request)."""
        return parse_xbrl_feed(self.get(XBRL_FEED))

    def form_index(self, day: date) -> list[Filed]:
        """Every report filed on one day (one request; the complete list, for catch-up)."""
        return parse_form_index(self.get(form_index_url(day)))


class FundamentalsStore:
    """Parsed fundamentals per CIK in one SQLite file of the data dir."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.executescript(_SCHEMA)
        self._memo: dict[int, Fundamentals] = {}

    def close(self) -> None:
        self.db.close()

    def put(self, cik: int, facts: Fundamentals, fetched_at: datetime) -> None:
        ends = [b.end for b in facts.balance_versions] + [y.end for y in facts.year_versions]
        filed = facts.filed_days()
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO fundamentals VALUES (?,?,?,?,?,?)",
                (
                    cik,
                    facts.symbol,
                    fetched_at.isoformat(),
                    max(ends).isoformat() if ends else None,
                    filed[-1].isoformat() if filed else None,
                    json.dumps(facts.to_json(), separators=(",", ":")),
                ),
            )
        self._memo[cik] = facts

    def get(self, cik: int) -> Fundamentals | None:
        if cik in self._memo:
            return self._memo[cik]
        row = self.db.execute("SELECT payload FROM fundamentals WHERE cik = ?", (cik,)).fetchone()
        if row is None:
            return None
        facts = self._memo[cik] = Fundamentals.from_json(json.loads(row[0]))
        return facts

    def newest_ends(self) -> dict[int, date]:
        """CIK -> the newest period end its stored facts cover."""
        rows = self.db.execute("SELECT cik, newest_end FROM fundamentals WHERE newest_end NOT NULL")
        return {int(cik): date.fromisoformat(end) for cik, end in rows}

    def info(self, cik: int) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT symbol, fetched_at, newest_end, newest_filed FROM fundamentals WHERE cik = ?",
            (cik,),
        ).fetchone()
        if row is None:
            return None
        return dict(zip(("symbol", "fetched_at", "newest_end", "newest_filed"), row, strict=True))

    def __contains__(self, cik: object) -> bool:
        if cik in self._memo:
            return True
        row = self.db.execute("SELECT 1 FROM fundamentals WHERE cik = ?", (cik,)).fetchone()
        return row is not None
