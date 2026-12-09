"""The Shiller P/E from ``ie_data.xls``: find the file, read the monthly CAPE.

The file's link on ``shillerdata.com`` carries a version, so the home page is read first and the
link that ends in ``ie_data.xls`` is followed (2 requests a week). The spreadsheet is untrusted
bytes: it is only parsed as numbers.
"""

import re
from datetime import date
from urllib.parse import urljoin

import xlrd

from homehub_trading.contrarian.gauge import Reading
from homehub_trading.contrarian.net import Fetcher
from homehub_trading.data.protocol import DataError

HOME = "https://shillerdata.com/"
_LINK = re.compile(r"""href\s*=\s*["']([^"']*ie_data\.xls(?:\?[^"']*)?)["']""", re.I)
HEADER_ROWS = 12
MIN_ROWS = 100


def find_link(html: str, base: str = HOME) -> str | None:
    """The absolute URL of the link that ends in ``ie_data.xls``."""
    found = _LINK.search(html)
    return urljoin(base, found.group(1).replace("&amp;", "&")) if found else None


def _month(value: object) -> date | None:
    """Shiller's dates are numbers: 1881.01 is January 1881 and 1881.1 is October."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    year = int(value)
    month = round((float(value) - year) * 100)
    if not 1800 <= year <= 2200 or not 1 <= month <= 12:
        return None
    return date(year, month, 1)


def parse_ie_data(body: bytes) -> list[Reading]:
    """The monthly CAPE column of the ``Data`` sheet, oldest first."""
    try:
        book = xlrd.open_workbook(file_contents=body)
        sheet = (
            book.sheet_by_name("Data") if "Data" in book.sheet_names() else book.sheet_by_index(0)
        )
    except Exception:
        raise DataError("the Shiller file is not a readable .xls workbook") from None
    first = next((r for r in range(sheet.nrows) if _month(sheet.cell_value(r, 0))), None)
    if first is None:
        raise DataError("the Shiller file has no dated rows")
    column = None
    for c in range(1, sheet.ncols):
        title = " ".join(
            str(sheet.cell_value(r, c)) for r in range(max(0, first - HEADER_ROWS), first)
        ).upper()
        if "CAPE" in title and "TR" not in title.split() and "YIELD" not in title:
            column = c
            break
    if column is None:
        raise DataError("the Shiller file has no CAPE column")
    out: list[Reading] = []
    for r in range(first, sheet.nrows):
        month, value = _month(sheet.cell_value(r, 0)), sheet.cell_value(r, column)
        if month is None or isinstance(value, bool) or not isinstance(value, int | float):
            continue  # "NA" before 1881, notes under the table
        if value > 0:
            out.append(Reading(month, float(value)))
    if len(out) < MIN_ROWS:
        raise DataError(f"the Shiller file has only {len(out)} monthly values")
    return sorted(out)


def fetch(fetcher: Fetcher) -> list[Reading]:
    """Read the home page, follow the link, parse. Raises ``FetchError`` or ``DataError``."""
    link = find_link(fetcher.get(HOME).text())
    if link is None:
        raise DataError("shillerdata.com has no link to ie_data.xls")
    return parse_ie_data(fetcher.get(link).body)
