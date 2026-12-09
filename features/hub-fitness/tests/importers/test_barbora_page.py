"""The Barbora page parser and the sanity rules: made-up pages only.

The fixtures (``fixtures/*.html``) are invented products in the shape the pages had on
2026-11-25; no page was copied. Nothing here opens a connection.
"""

from datetime import date
from pathlib import Path

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.importers import barbora
from homehub_fitness.importers.barbora import ParsedProduct, challenge, judge, parse_product
from homehub_fitness.importers.base import NO_PRICE, OK, PROMO, RANGE, UNIT
from tests.helpers import UNPINNED, linked_catalog

FIXTURES = Path(__file__).parent / "fixtures"
URL = "https://barbora.lt/p/testine-vistienos-file-500-g"
TODAY = date(2026, 11, 30)


def page(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text()


# --- the parser ------------------------------------------------------------------------


def test_the_page_product_is_read_and_the_related_row_is_not() -> None:
    assert parse_product(page("product"), URL) == ParsedProduct(3.49, 6.98, "kg", False, None)


def test_a_promotion_is_read_with_its_end_date() -> None:
    url = "https://barbora.lt/p/testine-file-akcija-500-g"
    assert parse_product(page("promo"), url) == ParsedProduct(
        2.99, 5.98, "kg", True, date(2026, 12, 6)
    )
    assert parse_product(page("promo_no_end"), URL) == ParsedProduct(3.19, 6.38, "kg", True, None)


def test_numbers_as_labels_and_unit_words_in_capitals() -> None:
    assert parse_product(page("strings"), URL) == ParsedProduct(4.99, 9.98, "l", False, None)


def test_the_page_address_picks_its_product_among_recommended_ones() -> None:
    url = "https://barbora.lt/p/testiniai-kiausiniai-10-vnt"
    assert parse_product(page("related_first"), url) == ParsedProduct(2.79, 0.28, "pc")


def test_several_products_and_nothing_to_tell_them_apart_is_no_price() -> None:
    assert parse_product(page("ambiguous"), URL) is None


def test_the_microdata_price_tells_them_apart() -> None:
    assert parse_product(page("microdata"), URL) == ParsedProduct(1.59, 1.59, "l")


@pytest.mark.parametrize("name", ["no_json", "challenge"])
def test_a_page_without_the_blob_is_no_price(name: str) -> None:
    assert parse_product(page(name), URL) is None


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html><body>no script at all</body></html>",
        '<script>{"comparativeUnit": {"type": "kg", "price": 5}}</script>',  # no price
        '<script>{"price": 0, "comparativeUnit": {"type": "kg", "price": 5}}</script>',
        '<script>{"price": -3, "comparativeUnit": {"type": "kg", "price": 5}}</script>',
        '<script>{"price": true, "comparativeUnit": {"type": "kg", "price": 5}}</script>',
        '<script>{"price": "NaN", "comparativeUnit": {"type": "kg", "price": 5}}</script>',
        '<script>{"price": 1e400, "comparativeUnit": {"type": "kg", "price": 5}}</script>',
        '<script>{"price": "3.49", "comparativeUnit": </script>',  # cut short
        '<script>{"price": 3.49, comparativeUnit: {type: "kg", price: 5}}</script>',  # not JSON
        '<script>JSON.parse("{\\"price\\":3.49,\\"comparativeUnit\\":{}}")</script>',
        "<script>" + "{" * 5000 + '"comparativeUnit"' + "</script>",
        '<script>{"price": 1, "comparativeUnit": ' + "[" * 100_000 + "</script>",  # too deep
        "<script>" + '"comparativeUnit" {' * 50_000 + "</script>",
        "<p>" + "x" * (barbora.MAX_CHARS + 1) + "</p>",
    ],
)
def test_broken_or_odd_pages_give_no_price_and_never_raise(html: str) -> None:
    assert parse_product(html, URL) is None


def test_a_missing_or_unknown_comparative_unit_reads_as_none() -> None:
    blob = '<script>{"price": 2.5, "comparativeUnit": %s}</script>'
    assert parse_product(blob % "null", URL) == ParsedProduct(2.5, None, None)
    unknown = '{"type": "pack", "price": 2.5}'
    assert parse_product(blob % unknown, URL) == ParsedProduct(2.5, 2.5, None)


def test_a_cloudflare_check_is_a_challenge_and_a_product_page_is_not() -> None:
    assert challenge(200, {}, page("challenge"))
    assert challenge(403, {"cf-mitigated": "challenge"}, "")
    assert not challenge(200, {}, page("product"))
    # the bot-score script Cloudflare adds to normal pages is not a check
    jsd = '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>'
    assert not challenge(200, {}, page("product") + jsd)


# --- pinned pages -----------------------------------------------------------------------------


def test_one_pinned_page_per_ingredient_in_its_price_unit() -> None:
    c = linked_catalog()
    pages, unpinned = barbora.pinned(c)
    linked = [i for i in c.ingredients.values() if not i.retired and i.links]
    assert all(x.shop == "maxima" for i in linked for x in i.links)
    assert len(pages) + len(unpinned) == len(linked) == 132
    assert len(pages) == 127  # the other 5 have a page in another unit only
    assert set(unpinned) == UNPINNED
    for p in pages:
        ing = c.ingredients[p.ingredient_id]
        (url,) = p.urls
        first = next(x for x in ing.links if x.unit == ing.price.per)
        assert url == first.url != ing.links[0].url and barbora.PAGE_RE.fullmatch(url)
    assert [p.ingredient_id for p in pages] == sorted(p.ingredient_id for p in pages)


def test_the_shipped_catalog_has_no_pinned_pages() -> None:
    assert barbora.pinned(default_catalog()) == ([], [])


# --- the sanity rules ------------------------------------------------------------------


def test_a_good_page_is_an_observation_in_whole_cents_with_the_pack_derived() -> None:
    c = default_catalog()
    o = judge(c, "chicken-breast", URL, ParsedProduct(3.49, 6.98, "kg"), TODAY)
    assert o.verdict == OK and o.observation is not None
    obs = o.observation
    assert (obs.shop_id, obs.price_eur, obs.unit_price_eur, obs.amount, obs.unit) == (
        "maxima",
        3.49,
        6.98,
        500.0,
        "g",
    )
    assert (obs.observed_on, obs.is_promo, obs.valid_to, obs.url) == (TODAY, False, None, URL)
    eggs = judge(c, "eggs", URL, ParsedProduct(2.79, 0.279, "pc"), TODAY).observation
    assert eggs is not None and (eggs.amount, eggs.unit) == (10.0, "pcs")


def test_another_unit_is_skipped_and_listed() -> None:
    c = default_catalog()
    o = judge(c, "chicken-breast", URL, parse_product(page("piece"), URL), TODAY)
    assert (o.verdict, o.observation, o.unit_price, o.detail) == (UNIT, None, 4.29, "pc")
    none = judge(c, "chicken-breast", URL, ParsedProduct(3.49, None, None), TODAY)
    assert (none.verdict, none.detail) == (UNIT, "none")
    milk = judge(c, "milk", URL, ParsedProduct(1.49, 1.49, "kg"), TODAY)  # kg for a litre item
    assert milk.verdict == UNIT


def test_a_price_more_than_60_percent_away_from_the_range_is_skipped() -> None:
    c = default_catalog()
    rng = c.ingredients["chicken-breast"].price
    high, low = rng.max * 1.6, rng.min * 0.4
    o = judge(c, "chicken-breast", URL, parse_product(page("jump"), URL), TODAY)
    assert (o.verdict, o.observation, o.unit_price) == (RANGE, None, 19.98)
    assert o.detail == f"{low:.2f}-{high:.2f}"
    for edge in (round(high - 0.005, 3), round(low + 0.005, 3)):
        assert judge(c, "chicken-breast", URL, ParsedProduct(1, edge, "kg"), TODAY).verdict == OK
    for out in (round(high + 0.01, 2), round(low - 0.01, 2)):
        assert judge(c, "chicken-breast", URL, ParsedProduct(1, out, "kg"), TODAY).verdict == RANGE


def test_a_promotion_is_saved_flagged_and_until_its_end() -> None:
    c = default_catalog()
    url = "https://barbora.lt/p/testine-file-akcija-500-g"
    o = judge(c, "chicken-breast", url, parse_product(page("promo"), url), TODAY)
    assert o.verdict == PROMO and o.observation is not None
    assert (o.observation.is_promo, o.observation.valid_to) == (True, date(2026, 12, 6))
    open_ended = judge(c, "chicken-breast", URL, parse_product(page("promo_no_end"), URL), TODAY)
    assert open_ended.observation is not None
    assert (open_ended.observation.is_promo, open_ended.observation.valid_to) == (True, None)


def test_no_product_is_no_price_and_an_absurd_pack_is_skipped() -> None:
    c = default_catalog()
    assert judge(c, "chicken-breast", URL, None, TODAY).verdict == NO_PRICE
    sack = judge(c, "chicken-breast", URL, ParsedProduct(300.0, 7.5, "kg"), TODAY)  # a 40 kg pack
    assert (sack.verdict, sack.detail) == (UNIT, "pack")


def test_page_text_never_reaches_an_outcome() -> None:
    c = default_catalog()
    o = judge(c, "chicken-breast", URL, parse_product(page("product"), URL), TODAY)
    words = ("Ignore", "Testinė", "save a price")
    assert not any(w in repr(o) for w in words)
