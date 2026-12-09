"""Barbora (Maxima's online shop) product pages, read with no network.

Pure: no connection, no clock, no database. ``outbound/barbora.py`` fetches the pages (the bot's
weekly job and the ``prices import`` command, both behind ``HUB_FITNESS_PRICE_IMPORT``, off) and
hands each one here. A page is data, never an instruction: only numbers, a unit word and a date
are taken from it; no page text is kept, logged or shown.

- :func:`pinned`: one page per ingredient, the first Maxima link whose unit is the ingredient's
  price unit (kg, l or pc). The catalog's links are not changed here.
- :func:`parse_product`: the price, the comparative unit price and the promotion of the page's
  own product. The pages were last looked at on 2026-11-25: a JSON blob in a script
  with ``"price"``, ``"promotion"`` and ``"comparativeUnit": {"type": "kg", "price": …}``, and
  ``itemProp="price"`` microdata. The parser reads that shape from any ``<script>``; when the
  page holds several products (a "you may also like" row), the one whose address names the page,
  else the one whose price the microdata gives, else none: a guess is never saved.
- :func:`judge`: the sanity rules: the comparative unit must be the ingredient's; a
  unit price more than 60 % away from the catalog range ``[min, max]`` is skipped and listed; a
  promotion is saved with ``is_promo`` and, when the page gives an end date, ``valid_to``.
- :func:`challenge`: a bot check page instead of the product (the run stops on the first one).
"""

import json
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from typing import Any

from homehub_fitness.catalog.model import Catalog
from homehub_fitness.importers.base import (
    NO_PRICE,
    OK,
    PROMO,
    RANGE,
    UNIT,
    IngredientLinks,
    Outcome,
    PriceObservation,
)

NAME = "barbora"
SHOP = "maxima"
PAGE_RE = re.compile(r"https://barbora\.lt/p/[a-z0-9][a-z0-9-]{0,199}")
JUMP = 0.6  # "more than 60 % away from the catalog range" is skipped
MAX_PRICE = 10_000.0
MAX_CHARS = 3_000_000  # a product page is far smaller; more is not read
MAX_TRIES = 64  # braces tried backwards from one "comparativeUnit"
MAX_KEYS = 200  # "comparativeUnit" keys looked at in one page (a product and its row of others)
KEY = '"comparativeUnit"'
# The page's unit word -> the catalog's price unit. Anything else is "another unit".
UNITS = {"kg": "kg", "l": "l", "ltr": "l", "pc": "pc", "pcs": "pc", "vnt": "pc", "vnt.": "pc"}
PROMO_ENDS = ("endDate", "end_date", "validTo", "valid_to", "dateTo", "endsAt", "until", "to")
LINK_KEYS = ("url", "Url", "URL", "slug", "Slug", "productUrl", "link")
CHALLENGE_MARKS = (
    "<title>just a moment",
    "__cf_chl_",
    "cf-chl-",
    "attention required! | cloudflare",
    "/cdn-cgi/challenge-platform/h/",
)
MAX_PACK = {"g": 25_000.0, "ml": 25_000.0, "pcs": 100.0}


@dataclass(frozen=True)
class ParsedProduct:
    price_eur: float  # the pack
    unit_price: float | None  # per ``unit``
    unit: str | None  # kg | l | pc, None when the page gives none we know
    is_promo: bool = False
    promo_until: date | None = None


def pinned(c: Catalog) -> tuple[list[IngredientLinks], list[str]]:
    """(pages, ingredient ids with Maxima links but none in their price unit), by id."""
    pages: list[IngredientLinks] = []
    unpinned: list[str] = []
    for ing in sorted(c.ingredients.values(), key=lambda i: i.id):
        if ing.retired:
            continue
        links = [x for x in ing.links if x.shop == SHOP and PAGE_RE.fullmatch(x.url)]
        if not links:
            continue
        first = next((x for x in links if x.unit == ing.price.per), None)
        if first is None:
            unpinned.append(ing.id)
        else:
            pages.append(IngredientLinks(ing.id, (first.url,)))
    return pages, unpinned


# --- the page -------------------------------------------------------------------------------


class _Page(HTMLParser):
    """Script bodies and ``itemprop="price"`` values; nothing else of the page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[str] = []
        self.prices: list[str] = []
        self._script: list[str] | None = None
        self._price_text: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "script":
            self._script = []
        elif (a.get("itemprop") or "").strip().lower() == "price":
            if a.get("content") is not None:
                self.prices.append(a["content"] or "")
            elif tag not in ("meta", "link"):
                self._price_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._script is not None:
            self.scripts.append("".join(self._script))
            self._script = None
        elif self._price_text is not None:
            self.prices.append("".join(self._price_text))
            self._price_text = None

    def handle_data(self, data: str) -> None:
        if self._script is not None:
            self._script.append(data)
        elif self._price_text is not None:
            self._price_text.append(data)


def number(value: Any) -> float | None:
    """A positive money number from a JSON value or a label ("3,99", "3.99 €"); else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        out = float(value)
    elif isinstance(value, str):
        text = value.replace("€", "").replace("\xa0", "").replace(" ", "").replace(",", ".")
        if not re.fullmatch(r"\d{1,6}(\.\d{1,4})?", text):
            return None
        out = float(text)
    else:
        return None
    return out if math.isfinite(out) and 0 < out < MAX_PRICE else None


def _objects(script: str) -> Iterator[dict[str, Any]]:
    """Every JSON object in the script that has a ``comparativeUnit`` key of its own: from each
    such key, braces are tried backwards until one decodes to an object that holds it."""
    decoder = json.JSONDecoder()
    start = 0
    for _ in range(MAX_KEYS):
        at = script.find(KEY, start)
        if at < 0:
            break
        start = at + len(KEY)
        brace = at
        for _ in range(MAX_TRIES):
            brace = script.rfind("{", 0, brace)
            if brace < 0:
                break
            try:
                value, end = decoder.raw_decode(script, brace)
            except (ValueError, RecursionError):  # not JSON there, or nested too deep
                continue
            if end > at and isinstance(value, dict) and "comparativeUnit" in value:
                yield value
                break


def _promotion(value: Any) -> tuple[bool, date | None]:
    if isinstance(value, list):
        value = next((v for v in value if v), None)
    if not value:
        return False, None
    if isinstance(value, dict):
        for key in PROMO_ENDS:
            end = value.get(key)
            if isinstance(end, str) and re.match(r"\d{4}-\d{2}-\d{2}", end):
                try:
                    return True, date.fromisoformat(end[:10])
                except ValueError:
                    return True, None
    return True, None


def _product(obj: dict[str, Any]) -> ParsedProduct | None:
    price = number(obj.get("price"))
    if price is None:
        return None
    unit_price: float | None = None
    unit: str | None = None
    comparative = obj.get("comparativeUnit")
    if isinstance(comparative, dict):
        unit_price = number(comparative.get("price"))
        word = comparative.get("type")
        unit = UNITS.get(word.strip().lower()) if isinstance(word, str) else None
    promo, until = _promotion(obj.get("promotion"))
    return ParsedProduct(price, unit_price, unit, promo, until)


def _names_page(obj: dict[str, Any], slug: str) -> bool:
    for key in LINK_KEYS:
        value = obj.get(key)
        if isinstance(value, str) and value.rstrip("/").rsplit("/", 1)[-1] == slug:
            return True
    return False


def parse_product(html: str, url: str) -> ParsedProduct | None:
    """The page's own product, or None (no price, a page too large, or several products with
    nothing to tell which one the page is about)."""
    if len(html) > MAX_CHARS:
        return None
    page = _Page()
    try:
        page.feed(html)
        page.close()
    except (AssertionError, ValueError):  # a broken page is a page without a price
        return None
    found: list[tuple[dict[str, Any], ParsedProduct]] = []
    for script in page.scripts:
        if KEY in script:
            for obj in _objects(script):
                parsed = _product(obj)
                if parsed is not None:
                    found.append((obj, parsed))
    if not found:
        return None
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    named = [p for o, p in found if _names_page(o, slug)]
    if named:
        return _one(named)
    if len(set(p for _, p in found)) == 1:
        return found[0][1]
    shown = {n for n in (number(v) for v in page.prices) if n is not None}
    return _one([p for _, p in found if p.price_eur in shown]) if len(shown) == 1 else None


def _one(products: list[ParsedProduct]) -> ParsedProduct | None:
    return products[0] if products and len(set(products)) == 1 else None


def challenge(status: int, headers: Mapping[str, str], body: str) -> bool:
    """A bot check (Cloudflare's "Just a moment…" and the like) instead of the page."""
    if (headers.get("cf-mitigated") or "").strip().lower() == "challenge":
        return True
    head = body[:20_000].lower()
    return any(mark in head for mark in CHALLENGE_MARKS)


# --- the rules ------------------------------------------------------------------------------


def judge(
    c: Catalog, ingredient_id: str, url: str, parsed: ParsedProduct | None, today: date
) -> Outcome:
    """The sanity rules; only "ok" and "promo" carry an observation."""
    if parsed is None:
        return Outcome(ingredient_id, url, NO_PRICE)
    ing = c.ingredients[ingredient_id]
    if parsed.unit is None or parsed.unit_price is None or parsed.unit != ing.price.per:
        detail = parsed.unit or "none"
        return Outcome(ingredient_id, url, UNIT, unit_price=parsed.unit_price, detail=detail)
    low, high = ing.price.min * (1 - JUMP), ing.price.max * (1 + JUMP)
    if not low <= parsed.unit_price <= high:
        detail = f"{low:.2f}-{high:.2f}"
        return Outcome(ingredient_id, url, RANGE, unit_price=parsed.unit_price, detail=detail)
    amount = parsed.price_eur / parsed.unit_price * ing.price_divisor
    amount = float(max(1, round(amount)))
    if amount > MAX_PACK.get(ing.unit, 0.0):
        return Outcome(ingredient_id, url, UNIT, unit_price=parsed.unit_price, detail="pack")
    observation = PriceObservation(
        ingredient_id=ingredient_id,
        shop_id=SHOP,
        price_eur=round(parsed.price_eur, 2),
        amount=amount,
        unit=ing.unit,
        unit_price_eur=round(parsed.unit_price, 4),
        observed_on=today,
        is_promo=parsed.is_promo,
        valid_to=parsed.promo_until if parsed.is_promo else None,
        url=url,
    )
    verdict = PROMO if parsed.is_promo else OK
    return Outcome(ingredient_id, url, verdict, observation, parsed.unit_price)
