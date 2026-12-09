"""Sleeve D: which company a story is about. Made-up companies only; "Target",
"Gap" and "Block" are invented firms with names that are everyday words."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from homehub_trading.contrarian import universe
from homehub_trading.contrarian.matcher import (
    ABOUT,
    FILING,
    LEGAL_FORMS,
    MENTION,
    POINTS,
    ROUNDUP_CAP,
    ROUNDUP_COMPANIES,
    Match,
    Story,
    Tracked,
    core_form,
    counts_bare,
    kind_of,
    match,
    relevance,
)
from homehub_trading.contrarian.words import AMBIGUOUS_NAMES, COMMON_WORD_TICKERS, FINANCE_WORDS

NORTHWIND = Tracked(
    id=1,
    symbol="NWTL",
    name="Northwind Tools Inc",
    core_name="Northwind Tools",
    former_names=("NORTHWIND HAND TOOLS CORP /DE/",),
    aliases=("Brightwheel", "Iron Otter"),
    negative_keywords=("wind farm", "Northwind Tools Museum"),
)
TARGET = Tracked(id=2, symbol="TGXX", name="Target Example Corp", core_name="Target")
BLOCK = Tracked(
    id=3, symbol="BLXX", name="Block Example Inc", core_name="Block", aliases=("Square",)
)
HARBOR = Tracked(id=4, symbol="HV", name="Harbor & Vale Holdings Ltd", core_name="Harbor & Vale")
SERVICE = Tracked(id=5, symbol="NOW", name="Quillon Service Corp", core_name="Quillon Service")
KESTREL = Tracked(id=6, symbol="KSTL-B", name="Kestrel Freight Co", core_name="Kestrel Freight")
FIELDS = Tracked(id=7, symbol="TFLD", name="Target Fields Corp", core_name="Target Fields")
EVERYONE = (NORTHWIND, TARGET, BLOCK, HARBOR, SERVICE, KESTREL, FIELDS)

SPEC_FINANCE_WORDS = (
    *("shares", "stock", "earnings", "CEO", "revenue", "investors", "quarter", "guidance"),
    *("Inc", "Corp"),
)


def score(company: Tracked, title: str, summary: str = "") -> int:
    return relevance(Story(title, summary), company)[0]


def rows(company: Tracked, title: str, summary: str = "") -> tuple[str, ...]:
    return relevance(Story(title, summary), company)[1]


# ------------------------------------------------------------------------------ the table


def test_the_points_are_the_table_of_spec_6_3() -> None:
    assert (ABOUT, MENTION, FILING, ROUNDUP_COMPANIES, ROUNDUP_CAP) == (60, 40, 100, 4, 40)
    assert dict(POINTS) == {
        "ticker_tag": 70,
        "core_name_title": 60,
        "alias_title": 50,
        "core_name_summary": 40,
        "alias_summary": 30,
        "query": 25,
        "ticker_word": 30,
        "ambiguous_name": -40,
        "negative_keyword": -30,
    }


@pytest.mark.parametrize(
    ("relevance_", "kind"),
    [(100, "about"), (60, "about"), (59, "mention"), (40, "mention"), (39, ""), (0, "")],
)
def test_about_from_60_mention_from_40_no_link_under_40(relevance_: int, kind: str) -> None:
    assert kind_of(relevance_) == kind


# Each row of the table alone: (company, title, summary, points, evidence).
ROWS = [
    (NORTHWIND, "Tool makers rally $NWTL", "", 70, ("ticker_tag",)),
    (NORTHWIND, "Tool maker (NYSE: NWTL) rallies", "", 70, ("ticker_tag",)),
    (NORTHWIND, "Tool maker (NASDAQ: NWTL) rallies", "", 70, ("ticker_tag",)),
    (NORTHWIND, "Tool maker (Nasdaq:NWTL) rallies", "", 70, ("ticker_tag",)),
    (NORTHWIND, "Tool maker (NYSE American: NWTL) rallies", "", 70, ("ticker_tag",)),
    (NORTHWIND, "Tool makers rally", "Among them (NasdaqGS: NWTL).", 70, ("ticker_tag",)),
    (NORTHWIND, "Northwind Tools opens a plant in Ohio", "", 60, ("core_name_title",)),
    (NORTHWIND, "NORTHWIND TOOLS OPENS A PLANT", "", 60, ("core_name_title",)),
    (NORTHWIND, "Northwind Tools' new drill ships", "", 60, ("core_name_title",)),
    (NORTHWIND, "Northwind Hand Tools opens a plant", "", 60, ("core_name_title",)),  # former name
    (NORTHWIND, "Brightwheel drills sell out", "", 50, ("alias_title",)),
    (NORTHWIND, "iron otter saws sell out", "", 50, ("alias_title",)),
    (NORTHWIND, "Tool makers rally", "Northwind Tools rose 3 %.", 40, ("core_name_summary",)),
    (NORTHWIND, "Drills sell out", "The Brightwheel line led.", 30, ("alias_summary",)),
    (NORTHWIND, "NWTL jumps on volume", "", 30, ("ticker_word",)),
    (NORTHWIND, "Tool makers rally", "Movers: NWTL, up 3 %.", 30, ("ticker_word",)),
    (HARBOR, "Harbor & Vale opens a pier", "", 60, ("core_name_title",)),
    (KESTREL, "Freight movers: $KSTL.B", "", 70, ("ticker_tag",)),  # a dot or a dash
    (KESTREL, "Freight movers: $KSTL-B", "", 70, ("ticker_tag",)),
]


@pytest.mark.parametrize(("company", "title", "summary", "points", "by"), ROWS)
def test_each_row_of_the_table_scores_its_points(
    company: Tracked, title: str, summary: str, points: int, by: tuple[str, ...]
) -> None:
    assert relevance(Story(title, summary), company) == (points, by)


# The same rows, just missed: (company, title, summary).
MISSES = [
    (NORTHWIND, "Tool makers rally $NWTLX", ""),  # another ticker
    (NORTHWIND, "Tool makers rally $NWT", ""),
    (NORTHWIND, "Tool makers rally $nwtl", ""),  # tickers are upper case
    (NORTHWIND, "Tool maker (NYSE: NWT) rallies", ""),
    (NORTHWIND, "Northwind opens a plant", ""),  # half the name
    (NORTHWIND, "Northwind Toolsmiths open a plant", ""),  # whole words only
    (NORTHWIND, "Tools of the Northwind", ""),  # the words in a row
    (NORTHWIND, "Brightwheels sell out", ""),
    (NORTHWIND, "Bright wheel sells out", ""),
    (NORTHWIND, "Tool makers rally", "Northwind is a wind. Tool sales rose."),
    (NORTHWIND, "nwtl jumps", ""),
    (NORTHWIND, "NWTLS jumps", ""),
    (HARBOR, "Harbor and Vale opens a pier", ""),
    (KESTREL, "Freight movers: $KSTL", ""),  # another share class
]


@pytest.mark.parametrize(("company", "title", "summary"), MISSES)
def test_each_row_has_a_near_miss_that_scores_nothing(
    company: Tracked, title: str, summary: str
) -> None:
    assert relevance(Story(title, summary), company) == (0, ())


def test_ac40_the_name_in_the_title_and_nothing_else_is_about_at_60() -> None:
    links = match(Story("Northwind Tools opens a plant in Ohio"), EVERYONE)
    assert links == [Match(1, 60, "about", ("core_name_title",))]


# ------------------------------------------------------------------------- an own filing


def test_an_own_filing_is_a_fixed_100() -> None:
    story = Story("8-K: Results of operations", "Items 2.02", origin="filing", filing_of=1)
    assert relevance(story, NORTHWIND) == (100, ("own_filing",))
    assert match(story, EVERYONE) == [Match(1, 100, "about", ("own_filing",))]


def test_an_own_filing_is_not_a_sum_and_no_penalty_touches_it() -> None:
    loud = Story("Northwind Tools $NWTL Brightwheel", "wind farm", filing_of=1)
    assert relevance(loud, NORTHWIND) == (100, ("own_filing",))
    assert relevance(Story("Target", filing_of=2), TARGET) == (100, ("own_filing",))


def test_another_company_s_filing_is_read_like_any_story() -> None:
    story = Story("Kestrel Freight 8-K: agreement with Northwind Tools", filing_of=6)
    assert relevance(story, NORTHWIND) == (60, ("core_name_title",))
    assert relevance(Story("8-K: Results of operations", filing_of=6), NORTHWIND) == (0, ())
    assert [m.company_id for m in match(story, EVERYONE)] == [1, 6]


# ------------------------------------------------------------------------------ tickers


def test_a_ticker_counts_once_as_its_strongest_form() -> None:
    assert rows(NORTHWIND, "$NWTL: why NWTL fell", "(NYSE: NWTL)") == ("ticker_tag",)
    assert score(NORTHWIND, "$NWTL: why NWTL fell") == 70


def test_a_bare_ticker_needs_three_letters_and_must_not_be_a_common_word() -> None:
    assert score(HARBOR, "HV jumps on volume") == 0  # two letters
    assert score(HARBOR, "$HV jumps on volume") == 70  # the tag still counts
    assert score(SERVICE, "NOW is the time to buy tools") == 0  # a common word
    assert score(SERVICE, "Why $NOW moved") == 70
    assert score(SERVICE, "Software (NYSE: NOW) moves") == 70
    assert counts_bare("NWTL") and counts_bare("KSTL-B")
    assert not counts_bare("HV") and not counts_bare("NOW") and not counts_bare("ALL")


def test_an_exchange_tag_of_another_exchange_is_only_a_bare_ticker() -> None:
    assert rows(NORTHWIND, "Tool maker (LSE: NWTL) rallies") == ("ticker_word",)


def test_a_ticker_at_the_end_of_a_sentence_and_in_brackets_counts() -> None:
    assert rows(NORTHWIND, "Buy $NWTL.") == ("ticker_tag",)
    assert relevance(Story("Northwind Tools (NWTL) 8-K: Results"), NORTHWIND) == (
        90,
        ("core_name_title", "ticker_word"),
    )


# -------------------------------------------------------------------------------- names


def test_summary_only_means_not_in_the_title_too() -> None:
    both = Story("Northwind Tools opens a plant", "Northwind Tools said so. Brightwheel too.")
    assert relevance(both, NORTHWIND) == (90, ("core_name_title", "alias_summary"))
    alias = Story("Brightwheel drills sell out", "Brightwheel is a Northwind Tools brand.")
    assert relevance(alias, NORTHWIND) == (90, ("alias_title", "core_name_summary"))


def test_rows_add_up_each_at_most_once_and_the_sum_is_clamped() -> None:
    story = Story("Northwind Tools, Northwind Hand Tools, Brightwheel and Iron Otter $NWTL")
    assert relevance(story, NORTHWIND) == (100, ("ticker_tag", "core_name_title", "alias_title"))
    assert score(NORTHWIND, "Brightwheel and Iron Otter") == 50  # two aliases, one row
    assert score(NORTHWIND, "A wind farm", "wind farm") == 0  # never under 0


def test_the_query_that_named_the_company_adds_25() -> None:
    asked = frozenset({1, 4})
    assert relevance(Story("Tool makers rally", asked=asked), NORTHWIND) == (25, ("query",))
    assert relevance(Story("Tool makers rally", asked=asked), TARGET) == (0, ())
    story = Story("Drills sell out", "The Brightwheel line led.", origin="gdelt", asked=asked)
    assert relevance(story, NORTHWIND) == (55, ("alias_summary", "query"))
    assert match(story, EVERYONE) == [Match(1, 55, "mention", ("alias_summary", "query"))]
    named = Story("Northwind Tools opens a plant", origin="provider", asked=frozenset({1}))
    assert relevance(named, NORTHWIND) == (85, ("core_name_title", "query"))


def test_the_query_alone_is_no_link() -> None:
    assert match(Story("Tool makers rally", asked=frozenset({1, 2, 3})), EVERYONE) == []


@pytest.mark.parametrize(
    ("name", "core"),
    [
        ("Northwind Tools, Inc.", "Northwind Tools"),
        ("NORTHWIND HAND TOOLS CORP /DE/", "NORTHWIND HAND TOOLS"),
        ("Northwind Tools Inc/DE", "Northwind Tools"),
        ("Harbor & Vale Holdings Ltd.", "Harbor & Vale"),
        ("Kestrel Freight Group PLC", "Kestrel Freight"),
        ("Brightwheel Corporation", "Brightwheel"),
        ("Quillon Service Co", "Quillon Service"),
        ("Group 1 Motors Inc", "Group 1 Motors"),  # only at the end
        ("Holding Co Inc.", "Holding Co Inc"),  # nothing but legal forms: kept whole
        ("Northwind Tools", "Northwind Tools"),  # a clean name stays
        ("Bramblewick.com, Inc.", "Bramblewick"),  # a ".com" goes with the legal form
        ("BRAMBLEWICK.COM INC", "BRAMBLEWICK"),
        ("Dotcom Freight Co", "Dotcom Freight"),
        ("", ""),
    ],
)
def test_core_form_drops_the_legal_form_at_the_end(name: str, core: str) -> None:
    assert core_form(name) == core
    assert core_form(core_form(name)) == core_form(name)


@pytest.mark.parametrize(
    "name",
    [
        "Northwind Tools, Inc.",
        "Harbor & Vale Holdings Ltd.",
        "Kestrel Freight Group PLC",
        "Brightwheel Corporation",
        "Quillon Service Co",
        "Iron-Otter Saws LLC",
        "Target Corp",
        "Holding Co Inc.",
        "Shopwell.com, Inc.",
    ],
)
def test_core_form_agrees_with_the_universe_s_core_name(name: str) -> None:
    assert core_form(name) == universe.core_name(name)


def test_the_legal_forms_are_the_universe_s() -> None:
    theirs = universe._SUFFIXES.pattern.split("(")[1].split(")")[0].split("|")
    assert set(theirs) == LEGAL_FORMS


# --------------------------------------------------------------------- ambiguous names


def test_ac40_target_in_a_headline_with_no_finance_word_is_not_linked() -> None:
    story = Story("Target paints its garden fence")
    assert relevance(story, TARGET) == (20, ("core_name_title", "ambiguous_name"))
    assert match(story, EVERYONE) == []


def test_ac40_target_with_its_dollar_ticker_is_linked() -> None:
    story = Story("Target paints its garden fence $TGXX")
    assert match(story, EVERYONE) == [
        Match(2, 90, "about", ("ticker_tag", "core_name_title", "ambiguous_name"))
    ]


@pytest.mark.parametrize("word", SPEC_FINANCE_WORDS)
def test_a_finance_word_in_the_same_text_vouches_for_an_ambiguous_name(word: str) -> None:
    assert relevance(Story(f"Target {word} news today"), TARGET) == (60, ("core_name_title",))
    assert relevance(Story(f"Why the {word.lower()} of Target moved"), TARGET)[0] == 60


def test_ac40_a_cfo_vouches_for_an_ambiguous_name_as_a_ceo_does() -> None:
    for role in ("CEO", "CFO"):
        assert relevance(Story(f"Target {role} visits a store"), TARGET) == (
            60,
            ("core_name_title",),
        )


def test_ac40_a_dot_com_name_is_found_by_its_core() -> None:
    from homehub_trading.contrarian import newsroom
    from homehub_trading.contrarian.models import Company

    stored = Company(id=8, symbol="BWCK", name="Bramblewick.com, Inc.", core_name="Bramblewick com")
    tracked = newsroom.as_tracked(stored)  # what an older universe stored is read again
    assert tracked.core_name == "Bramblewick" == newsroom.as_target(stored).name
    story = Story("Bramblewick cuts full-year guidance")
    assert relevance(story, tracked) == (60, ("core_name_title",))
    plain = Company(id=1, symbol="NWTL", name="Northwind Tools Inc", core_name="Northwind")
    assert newsroom.as_tracked(plain).core_name == "Northwind"  # other stored names stand


def test_nearby_is_the_same_text_title_or_summary() -> None:
    # a finance word in the summary does not vouch for the name in the title
    apart = Story("Target paints its garden fence", "Retail stocks were mixed.")
    assert relevance(apart, TARGET) == (20, ("core_name_title", "ambiguous_name"))
    # the name and the word together in the summary do
    together = Story("Retailers ready for the holidays", "Target shares rose 2 %.")
    assert relevance(together, TARGET) == (40, ("core_name_summary",))
    alone = Story("Retailers ready for the holidays", "Target has a new fence.")
    assert relevance(alone, TARGET) == (0, ("core_name_summary", "ambiguous_name"))
    # the name in both texts: one of them with a finance word is enough
    both = Story("Target paints its garden fence", "Target stock rose 2 %.")
    assert relevance(both, TARGET) == (60, ("core_name_title",))


def test_only_a_name_of_one_everyday_word_is_ambiguous() -> None:
    assert relevance(Story("Target Fields opens a store"), FIELDS) == (60, ("core_name_title",))
    assert relevance(Story("Northwind Tools opens a plant"), NORTHWIND)[1] == ("core_name_title",)
    assert relevance(Story("On target: rates to hold"), TARGET)[0] == 20  # any letter case


def test_an_alias_of_one_everyday_word_is_ambiguous_too() -> None:
    assert relevance(Story("Crowds fill the square"), BLOCK) == (
        10,
        ("alias_title", "ambiguous_name"),
    )
    assert relevance(Story("Square revenue jumps"), BLOCK) == (50, ("alias_title",))
    plain = Tracked(8, "BWHL", "Brightwheel Inc", "Brightwheel", aliases=("Square",))
    story = Story("Brightwheel opens on the square")  # a plain name is in the story too
    assert relevance(story, plain) == (100, ("core_name_title", "alias_title"))


def test_without_a_name_in_the_story_there_is_nothing_ambiguous() -> None:
    assert relevance(Story("Retailers rally $TGXX"), TARGET) == (70, ("ticker_tag",))
    assert relevance(Story("Retailers rally", asked=frozenset({2})), TARGET) == (25, ("query",))


def test_the_query_does_not_vouch_for_an_ambiguous_name() -> None:
    story = Story("Target practice at the range", origin="gdelt", asked=frozenset({2}))
    assert relevance(story, TARGET) == (45, ("core_name_title", "query", "ambiguous_name"))
    assert match(story, EVERYONE) == [
        Match(2, 45, "mention", ("core_name_title", "query", "ambiguous_name"))
    ]


# ------------------------------------------------------------------- negative keywords


def test_a_negative_keyword_takes_30_off() -> None:
    story = Story("Northwind Tools backs a wind farm")
    assert relevance(story, NORTHWIND) == (30, ("core_name_title", "negative_keyword"))
    assert match(story, EVERYONE) == []
    in_summary = Story("Northwind Tools opens a plant", "Next to a Wind Farm.")
    assert relevance(in_summary, NORTHWIND)[0] == 30


def test_a_negative_keyword_matches_whole_words_and_counts_once() -> None:
    assert score(NORTHWIND, "Northwind Tools backs wind farming") == 60
    assert score(NORTHWIND, "Northwind Tools and the wind. Farm prices rise") == 30
    twice = Story("Northwind Tools Museum gets a wind farm", "$NWTL")
    assert relevance(twice, NORTHWIND) == (
        100,
        ("ticker_tag", "core_name_title", "negative_keyword"),
    )
    assert score(NORTHWIND, "Northwind Tools Museum gets a wind farm") == 30


# ------------------------------------------------------------------------------ roundup


def test_four_companies_in_one_story_are_capped_at_a_mention() -> None:
    story = Story("Movers: Northwind Tools, Kestrel Freight, Harbor & Vale, Target Fields $TFLD")
    assert match(story, EVERYONE) == [
        Match(1, 40, "mention", ("core_name_title", "roundup")),
        Match(4, 40, "mention", ("core_name_title", "roundup")),
        Match(6, 40, "mention", ("core_name_title", "roundup")),
        Match(7, 40, "mention", ("ticker_tag", "core_name_title", "roundup")),
    ]
    assert relevance(story, FIELDS)[0] == 100  # the company's own score is not capped


def test_three_companies_are_not_a_roundup() -> None:
    story = Story("Movers: Northwind Tools, Kestrel Freight, Harbor & Vale")
    assert [(m.company_id, m.relevance, m.kind) for m in match(story, EVERYONE)] == [
        (1, 60, "about"),
        (4, 60, "about"),
        (6, 60, "about"),
    ]


def test_a_company_under_40_does_not_make_a_roundup() -> None:
    # Target is in the title, but as an everyday word: three links, no cap
    story = Story("On target: Northwind Tools, Kestrel Freight, Harbor & Vale")
    assert [(m.company_id, m.relevance) for m in match(story, EVERYONE)] == [
        (1, 60),
        (4, 60),
        (6, 60),
    ]


def test_an_own_filing_counts_in_a_roundup_and_is_never_capped() -> None:
    story = Story(
        "8-K: agreements with Northwind Tools, Harbor & Vale and Target Fields",
        "Brightwheel is named too.",
        origin="filing",
        filing_of=6,
    )
    assert match(story, EVERYONE) == [
        Match(1, 40, "mention", ("core_name_title", "alias_summary", "roundup")),
        Match(4, 40, "mention", ("core_name_title", "roundup")),
        Match(6, 100, "about", ("own_filing",)),
        Match(7, 40, "mention", ("core_name_title", "roundup")),
    ]


def test_a_mention_in_a_roundup_stays_what_it_was() -> None:
    story = Story(
        "Movers: Northwind Tools, Kestrel Freight, Harbor & Vale",
        "Target Fields rose as well.",
    )
    assert match(story, EVERYONE)[-1] == Match(7, 40, "mention", ("core_name_summary", "roundup"))


# ------------------------------------------------------------------------------- match()


def test_match_returns_links_only_sorted_by_company_id() -> None:
    story = Story("Kestrel Freight and Northwind Tools sign a deal", "Brightwheel. Target.")
    shuffled = (KESTREL, TARGET, NORTHWIND, BLOCK)
    assert match(story, shuffled) == [
        Match(1, 90, "about", ("core_name_title", "alias_summary")),
        Match(6, 60, "about", ("core_name_title",)),
    ]
    assert match(story, ()) == [] and match(Story(""), EVERYONE) == []


def test_the_same_story_gives_the_same_links() -> None:
    story = Story("Northwind Tools (NYSE: NWTL) and Target shares move", "Brightwheel")
    assert match(story, EVERYONE) == match(story, tuple(reversed(EVERYONE)))


VOCABULARY = [
    *("Northwind", "Tools", "Target", "Brightwheel", "Square", "Block", "shares", "wind", "farm"),
    *("$NWTL", "NWTL", "(NYSE: TGXX)", "NOW", "Harbor", "&", "Vale", "Kestrel", "Freight", "the"),
]
TEXT = st.lists(st.sampled_from(VOCABULARY), max_size=12).map(" ".join)


@given(title=TEXT, summary=TEXT, asked=st.frozensets(st.integers(1, 7)))
def test_any_story_scores_0_to_100_and_the_cap_only_lowers(
    title: str, summary: str, asked: frozenset[int]
) -> None:
    story = Story(title, summary, asked=asked)
    own = {c.id: relevance(story, c) for c in EVERYONE}
    assert all(0 <= points <= 100 for points, _ in own.values())
    links = match(story, EVERYONE)
    assert [m.company_id for m in links] == sorted(m.company_id for m in links)
    assert {m.company_id for m in links} == {i for i, (points, _) in own.items() if points >= 40}
    for link in links:
        assert link.kind == kind_of(link.relevance) != ""
        assert link.relevance <= own[link.company_id][0]
        if len(links) >= ROUNDUP_COMPANIES:
            assert link.relevance == ROUNDUP_CAP and link.matched_by[-1] == "roundup"
        else:
            assert (link.relevance, link.matched_by) == own[link.company_id]


# --------------------------------------------------------------------------- word lists


@pytest.mark.parametrize("words", [AMBIGUOUS_NAMES, COMMON_WORD_TICKERS, FINANCE_WORDS])
def test_the_word_lists_are_sorted_and_have_no_doubles(words: tuple[str, ...]) -> None:
    assert list(words) == sorted(set(words))
    assert all(word.isalpha() for word in words)


def test_the_ambiguous_names_are_lower_case_and_hold_the_spec_s_examples() -> None:
    assert all(name == name.lower() for name in AMBIGUOUS_NAMES)
    assert {"target", "gap", "block", "unity", "match"} <= set(AMBIGUOUS_NAMES)
    assert {"apple", "amazon", "oracle", "visa", "shell"} <= set(AMBIGUOUS_NAMES)
    assert 100 <= len(AMBIGUOUS_NAMES) <= 500


def test_the_common_word_tickers_are_upper_case_words_of_3_letters_or_more() -> None:
    assert all(t == t.upper() and len(t) >= 3 for t in COMMON_WORD_TICKERS)
    spec = "ALL ARE CAN FOR HAS NOW ONE OUT SEE TWO YOU BIG CAR CAT DAY FUN KEY LOW MAN NEW OLD"
    assert set(spec.split()) | {"PAY", "RUN", "CEO"} <= set(COMMON_WORD_TICKERS)
    assert 100 <= len(COMMON_WORD_TICKERS) <= 500


def test_the_finance_words_are_lower_case_and_hold_the_spec_s_ten() -> None:
    assert all(word == word.lower() for word in FINANCE_WORDS)
    assert {word.lower() for word in SPEC_FINANCE_WORDS} <= set(FINANCE_WORDS)
    assert len(SPEC_FINANCE_WORDS) == 10
