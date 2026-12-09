"""Exchange rates: the ECB's daily euro reference rates (free; the ECB is named as the source
wherever a converted amount is shown). One request a day, kept in the data dir.

``<cache>/ecb-rates.json`` maps a day to ``{currency: units per EUR}``. A day without rates
(weekends, holidays, days never fetched) uses the newest earlier day. With nothing stored the
module's ``HUB_TRADING_EURUSD`` setting stands in for the dollar.
"""

import json
import os
import tempfile
from datetime import date
from pathlib import Path

from defusedxml import ElementTree

from homehub_trading.contrarian.net import Fetcher
from homehub_trading.data.protocol import DataError
from homehub_trading.http import FetchError

ECB_DAILY = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
SOURCE = "ECB euro foreign exchange reference rates"


def parse_ecb(body: bytes) -> tuple[date, dict[str, float]]:
    """``eurofxref-daily.xml`` -> (the day, currency -> units per EUR)."""
    try:
        root = ElementTree.fromstring(body)
    except Exception:
        raise DataError("the ECB answered something that is not XML") from None
    day: date | None = None
    rates: dict[str, float] = {}
    for node in root.iter():
        if not node.tag.endswith("Cube"):
            continue
        if node.get("time"):
            try:
                day = date.fromisoformat(node.get("time", ""))
            except ValueError:
                raise DataError("the ECB file has a date that cannot be read") from None
        currency, rate = node.get("currency"), node.get("rate")
        if currency and rate:
            try:
                value = float(rate)
            except ValueError:
                continue
            if value > 0:
                rates[currency.upper()] = value
    if day is None or not rates:
        raise DataError("the ECB file has no rates")
    return day, rates


class FxRates:
    def __init__(self, path: Path, eurusd_fallback: float) -> None:
        self.path = path
        self.eurusd_fallback = eurusd_fallback
        self._days: dict[date, dict[str, float]] | None = None

    def _load(self) -> dict[date, dict[str, float]]:
        if self._days is None:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._days = {date.fromisoformat(d): dict(r) for d, r in raw.items()}
            except (OSError, ValueError, AttributeError, TypeError):
                self._days = {}
        return self._days

    def newest(self) -> date | None:
        return max(self._load(), default=None)

    def store(self, day: date, rates: dict[str, float]) -> None:
        days = self._load()
        days[day] = rates
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({d.isoformat(): r for d, r in sorted(days.items())}, sort_keys=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".ecb-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def update(self, fetcher: Fetcher, today: date) -> str:
        """Fetch today's file unless a rate from today (or newer) is stored. Returns a word for
        the run log; a failed fetch keeps what is stored."""
        newest = self.newest()
        if newest is not None and newest >= today:
            return "cached"
        try:
            day, rates = parse_ecb(fetcher.get(ECB_DAILY).body)
        except (FetchError, DataError) as e:
            return f"failed: {e}"
        if newest is not None and day <= newest:
            return "no new rates"
        self.store(day, rates)
        return f"rates of {day.isoformat()}"

    def per_eur(self, currency: str, day: date) -> float | None:
        """Units of ``currency`` per euro on the newest day on or before ``day``."""
        currency = currency.upper()
        if currency == "EUR":
            return 1.0
        days = self._load()
        for d in sorted(days, reverse=True):
            if d <= day and currency in days[d]:
                return days[d][currency]
        return self.eurusd_fallback if currency == "USD" else None

    def rate(self, source: str, target: str, day: date) -> float | None:
        """Units of ``target`` per unit of ``source``; ``None`` when a rate is not known."""
        if source.upper() == target.upper():
            return 1.0
        a, b = self.per_eur(source, day), self.per_eur(target, day)
        return b / a if a and b else None
