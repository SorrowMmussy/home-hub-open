"""Maxima prices from Barbora's product pages (switch
``HUB_FITNESS_PRICE_IMPORT``, off by default).

Polite by design: only the pinned product pages (``importers.barbora.pinned``: one an
ingredient, about 130), at most one request a second, a fixed honest ``User-Agent`` with no
person's name or address in it, no cookies (none is sent, none is kept), no login, redirects not
followed, no retry. The whole run stops on the first 403, 429 or bot check page, and after 3
failed pages in a row (no answer, another status, a page without a price). Pages are read up to
3 MB. Parsing and the sanity rules are pure (``importers/barbora.py``); this module only fetches.
Log lines hold counts and status numbers, never an address or page text.
"""

import logging
import time
from collections.abc import Callable, Sequence
from datetime import date
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx

from homehub_fitness.catalog.model import Catalog
from homehub_fitness.importers import barbora as page
from homehub_fitness.importers.base import FAILED, NO_PRICE, ImportRun, IngredientLinks, Outcome

USER_AGENT = "HomeHubFitness-PriceCheck/1.0 (private weekly price check; one page a second)"
GAP = 1.0  # seconds between two requests
TIMEOUT = 15.0
MAX_BYTES = 3_000_000
STOP_AFTER = 3  # failed pages in a row
log = logging.getLogger("homehub_fitness.prices")


class _NoCookies(DefaultCookiePolicy):
    """Nothing is stored and nothing is sent back."""

    def set_ok(self, cookie: object, request: object) -> bool:
        return False

    def return_ok(self, cookie: object, request: object) -> bool:
        return False


class BarboraSource:
    """A :class:`~homehub_fitness.importers.base.PriceSource`. One object may run several
    batches (the bot's job): the gap is kept between them, from the last request's start."""

    name = page.NAME
    shop_id = page.SHOP

    def __init__(
        self,
        catalog: Catalog,
        transport: httpx.BaseTransport | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        gap: float = GAP,
    ) -> None:
        self.catalog = catalog
        self.transport = transport
        self.sleep = sleep
        self.monotonic = monotonic
        self.gap = gap
        self.requests = 0
        self._last: float | None = None

    def _client(self) -> httpx.Client:
        return httpx.Client(
            transport=self.transport,
            timeout=TIMEOUT,
            follow_redirects=False,
            trust_env=False,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html",
                "Accept-Language": "lt,en;q=0.5",
            },
            cookies=CookieJar(policy=_NoCookies()),
        )

    def _wait(self) -> None:
        if self._last is not None:
            left = self._last + self.gap - self.monotonic()
            if left > 0:
                self.sleep(left)
        self._last = self.monotonic()

    def _get(self, client: httpx.Client, url: str) -> tuple[int | None, httpx.Headers, str]:
        """(status, headers, text). Status None: no answer, or a body over ``MAX_BYTES`` (not a
        product page; the rest is not read)."""
        self._wait()
        self.requests += 1
        try:
            with client.stream("GET", url) as r:
                chunks: list[bytes] = []
                size = 0
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        return None, r.headers, ""
                    chunks.append(chunk)
                text = b"".join(chunks).decode(r.encoding or "utf-8", errors="replace")
                return r.status_code, r.headers, text
        except httpx.HTTPError:  # its text names the address; not kept
            return None, httpx.Headers(), ""

    def fetch(self, items: Sequence[IngredientLinks], today: date, failures: int = 0) -> ImportRun:
        outcomes: list[Outcome] = []
        stopped: str | None = None
        with self._client() as client:
            for item in items:
                url = item.urls[0] if item.urls else ""
                if not page.PAGE_RE.fullmatch(url):  # never asked: not a pinned product page
                    outcomes.append(Outcome(item.ingredient_id, url, FAILED, detail="address"))
                    continue
                status, headers, text = self._get(client, url)
                if status is not None and page.challenge(status, headers, text):
                    stopped = "challenge"
                elif status in (403, 429):
                    stopped = str(status)
                if stopped is not None:
                    outcomes.append(Outcome(item.ingredient_id, url, FAILED, detail=stopped))
                    break
                if status == 200:
                    parsed = page.parse_product(text, url)
                    outcome = page.judge(self.catalog, item.ingredient_id, url, parsed, today)
                else:
                    detail = "no answer" if status is None else str(status)
                    outcome = Outcome(item.ingredient_id, url, FAILED, detail=detail)
                outcomes.append(outcome)
                failures = failures + 1 if outcome.verdict in (FAILED, NO_PRICE) else 0
                if failures >= STOP_AFTER:
                    stopped = "failures"
                    break
        run = ImportRun(self.name, tuple(outcomes), stopped, failures)
        log.info(
            "prices: %d pages, %d priced, stopped: %s",
            len(outcomes), len(run.observations), stopped or "no",
        )  # fmt: skip
        return run
