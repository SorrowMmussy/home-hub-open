"""SEC EDGAR 8-K filings and insider (Form 4) filings of the ~50 largest S&P 500 companies.
DISABLED by default.

One request per company (``submissions/CIK….json``) carries both: the Form 4 rows come for
free. Insider filings are routine and many, so they become one low-importance item per company
and filing day (tag ``insider``) that links to the SEC's own list of that day's Form 4s.

The SEC's fair-access policy requires a User-Agent with a contact address. It comes from the
``HUB_TRADING_SEC_CONTACT`` setting and is only ever sent to SEC hosts; without it the source
refuses to run. The value is never logged or stored.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from homehub_trading.http import USER_AGENT, PoliteClient
from homehub_trading.parsers import ParseError
from homehub_trading.sources.base import Batch, Kind, NewsDraft
from homehub_trading.text import parse_feed_date

SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"
LOOKBACK = timedelta(days=7)

# The ~50 largest S&P 500 weights (ticker -> CIK), CIKs checked against the SEC's
# company_tickers.json on 2026-11-24. Weights drift; edit this list (and rules.TICKERS) as they do.
TOP_COMPANIES: dict[str, int] = {
    "NVDA": 1045810,
    "AAPL": 320193,
    "MSFT": 789019,
    "AMZN": 1018724,
    "GOOGL": 1652044,
    "META": 1326801,
    "AVGO": 1730168,
    "TSLA": 1318605,
    "BRK.B": 1067983,
    "JPM": 19617,
    "LLY": 59478,
    "V": 1403161,
    "XOM": 2115436,  # ExxonMobil Holdings Corp (the old Exxon Mobil Corp was 34088)
    "UNH": 731766,
    "MA": 1141391,
    "ORCL": 1341439,
    "COST": 909832,
    "WMT": 104169,
    "NFLX": 1065280,
    "JNJ": 200406,
    "PLTR": 1321655,
    "HD": 354950,
    "PG": 80424,
    "ABBV": 1551152,
    "BAC": 70858,
    "KO": 21344,
    "GE": 40545,
    "CVX": 93410,
    "CSCO": 858877,
    "AMD": 2488,
    "WFC": 72971,
    "CRM": 1108524,
    "PM": 1413329,
    "IBM": 51143,
    "ABT": 1800,
    "MS": 895421,
    "GS": 886982,
    "LIN": 1707925,
    "MCD": 63908,
    "DIS": 1744489,
    "MRK": 310158,
    "RTX": 101829,
    "PEP": 77476,
    "NOW": 1373715,
    "T": 732717,
    "CAT": 18230,
    "INTU": 896878,
    "UBER": 1543151,
    "TMO": 97745,
    "VZ": 732712,
}
FORM4_LIST = (
    "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=4"
    "&dateb={day}&owner=include&count=40"
)

ITEMS: dict[str, str] = {
    "1.01": "material agreement",
    "1.03": "bankruptcy",
    "2.01": "acquisition or disposal",
    "2.02": "results of operations",
    "2.05": "restructuring costs",
    "2.06": "impairment",
    "4.02": "non-reliance on financials",
    "5.02": "officer or director change",
    "5.07": "shareholder vote",
    "7.01": "Regulation FD disclosure",
    "8.01": "other events",
}
_EMAIL = re.compile(r"[^\s@<>()\"']+@[^\s@<>()\"']+\.[A-Za-z]{2,}")


class MissingContact(Exception):
    """The SEC source was asked to run without ``HUB_TRADING_SEC_CONTACT``."""


def parse_submissions(body: bytes, ticker: str, cik: int, since: datetime) -> list[NewsDraft]:
    try:
        data = json.loads(body)
        name = str(data.get("name") or ticker)
        recent = data["filings"]["recent"]
        forms = recent["form"]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ParseError(f"EDGAR answered unexpected JSON for {ticker}") from None
    out: list[NewsDraft] = []
    insider_days: dict[str, datetime] = {}  # filing day -> first acceptance time seen
    for i, form in enumerate(forms):
        if form in ("4", "4/A"):
            try:
                accepted = parse_feed_date(str(recent["acceptanceDateTime"][i]))
            except (KeyError, IndexError, TypeError):
                continue
            if accepted is not None and accepted >= since:
                day = accepted.date().isoformat()
                insider_days[day] = min(accepted, insider_days.get(day, accepted))
            continue
        if form not in ("8-K", "8-K/A"):
            continue
        try:
            accession = str(recent["accessionNumber"][i])
            accepted = parse_feed_date(str(recent["acceptanceDateTime"][i]))
            document = str(recent["primaryDocument"][i])
            items = [x.strip() for x in str(recent["items"][i]).split(",") if x.strip()]
        except (KeyError, IndexError, TypeError):
            continue
        if accepted is None or accepted < since:
            continue
        what = [ITEMS[x] for x in items if x in ITEMS] or ["filing"]
        tags = ["sec-8k"] + (["earnings"] if "2.02" in items else [])
        out.append(
            NewsDraft(
                external_id=accession,
                url=ARCHIVE.format(
                    cik=cik, accession=accession.replace("-", ""), document=document
                ),
                title=f"{name} ({ticker}) {form}: {', '.join(what)}",
                summary="Items " + ", ".join(items) if items else "",
                published_at=accepted,
                default_category="earnings" if "2.02" in items else "company",
                tags=tags,
                tickers=[ticker],
            )
        )
    for day, accepted in sorted(insider_days.items(), reverse=True):
        out.append(
            NewsDraft(
                external_id=f"form4-{cik}-{day}",
                url=FORM4_LIST.format(cik=cik, day=day.replace("-", "")),
                title=f"{name} ({ticker}): insider Form 4 filings on {day}",
                summary="Form 4: insiders reported buying, selling or being granted shares",
                published_at=accepted,
                default_category="insider",
                tags=["insider", "sec-form4"],
                tickers=[ticker],
            )
        )
    return out


@dataclass
class EdgarSource:
    contact: str = field(default="", repr=False)
    companies: dict[str, int] = field(default_factory=lambda: dict(TOP_COMPANIES))
    name: str = "edgar"
    kind: Kind = "news"
    min_interval: timedelta = field(default=timedelta(minutes=30))

    def user_agent(self) -> str:
        contact = self.contact.strip()
        if not contact or not _EMAIL.fullmatch(contact):
            raise MissingContact(
                "HUB_TRADING_SEC_CONTACT is not set to an e-mail address; the SEC requires "
                "a contact in the User-Agent, so the edgar source will not run"
            )
        return f"{USER_AGENT} {contact}"

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        headers = {"User-Agent": self.user_agent()}
        batch = Batch()
        for ticker, cik in self.companies.items():
            url = SUBMISSIONS.format(cik=cik)
            r = client.get(url, headers=headers)
            if not r.not_modified:
                batch.news.extend(parse_submissions(r.body, ticker, cik, now - LOOKBACK))
        return batch
