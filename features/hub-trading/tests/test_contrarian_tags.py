"""Sleeve D: the tags of a story or a filing and the thesis check each opens.
Made-up companies, people and firms only."""

import pytest

from homehub_trading import rules
from homehub_trading.contrarian.params import DEFAULT_RISK_DISCOUNTS
from homehub_trading.contrarian.tags import (
    FORM_RULES,
    ITEM_RULES,
    MAJOR,
    MAJOR_LABELS,
    MINOR,
    NEVER_OPEN,
    NONE,
    SEVERITIES,
    TAGS,
    THESIS_BREAK_ITEMS,
    WORD_RULES,
    TagHit,
    form_type,
    item_numbers,
    opens_check,
    tag_story,
    thesis_break_items,
)


def hit(tag: str, title: str, summary: str = "", form: str = "", *items: str) -> TagHit | None:
    return next((h for h in tag_story(title, summary, form, items) if h.tag == tag), None)


def tags_of(title: str, summary: str = "") -> set[str]:
    return {h.tag for h in tag_story(title, summary)}


# --------------------------------------------------------------------- headlines

# What a headline alone is tagged: (tag, severity, label) and the headlines that say it.
SAID: list[tuple[str, str, str, list[str]]] = [
    (
        "earnings",
        NONE,
        "results",
        [
            "Northwind Tools reports third-quarter results",
            "Northwind Tools Q3 EPS beats estimates",
            "Northwind Tools earnings fall 12 %",
            "Northwind Tools revenue misses as orders slow",
            "Northwind Tools posts preliminary results for fiscal 2026",
        ],
    ),
    (
        "guidance",
        MAJOR,
        "guidance cut",
        [
            "Northwind Tools cuts full-year guidance",
            "Northwind Tools lowers outlook",
            "Northwind Tools slashes guidance after a weak summer",
            "Northwind Tools slashes its annual profit forecast",
            "Northwind Tools lowers 2026 revenue outlook",
            "Northwind Tools trims FY2026 sales forecast",
            "Northwind Tools issues profit warning",
        ],
    ),
    (
        "guidance",
        MAJOR,
        "guidance withdrawn",
        [
            "Northwind Tools withdraws forecast",
            "Northwind Tools suspends its full-year guidance",
            "Northwind Tools guidance withdrawn amid strike",
        ],
    ),
    (
        "guidance",
        NONE,
        "guidance raised",
        [
            "Northwind Tools raises guidance",
            "Northwind Tools lifts full-year profit outlook",
        ],
    ),
    (
        "guidance",
        NONE,
        "guidance",
        [
            "Northwind Tools reaffirms full-year outlook",
            "Northwind Tools gives guidance for 2027",
        ],
    ),
    (
        "management",
        MAJOR,
        "CEO leaves",
        [
            "Northwind Tools CEO steps down",
            "Northwind Tools chief executive Jane Doe to depart in June",
            "Jane Doe steps down as Northwind Tools CEO",
            "Northwind Tools board ousts chief executive",
            "Northwind Tools CEO Jane Doe is set to retire",
            "Northwind Tools announces resignation of CEO",
        ],
    ),
    (
        "management",
        MAJOR,
        "CFO leaves",
        [
            "Northwind Tools CFO resigns",
            "Northwind Tools chief financial officer is leaving the company",
            "Northwind Tools replaces CFO after audit",
            "Northwind Tools finance chief John Roe quits",
        ],
    ),
    (
        "management",
        MINOR,
        "management change",
        [
            "Northwind Tools names new CEO",
            "Northwind Tools appoints Jane Doe as chief financial officer",
            "Northwind Tools chair resigns",
            "Northwind Tools chairman John Roe steps down",
            "Northwind Tools appoints three new directors",
            "Northwind Tools COO ousted in management shake-up",
        ],
    ),
    (
        "legal",
        MAJOR,
        "DOJ or criminal case",
        [
            "DOJ opens probe into Northwind Tools pricing",
            "Justice Department subpoenas Northwind Tools",
        ],
    ),
    (
        "legal",
        MAJOR,
        "SEC charges",
        [
            "SEC charges Northwind Tools with misleading buyers",
        ],
    ),
    (
        "legal",
        MAJOR,
        "indictment",
        [
            "Former Northwind Tools executive indicted",
        ],
    ),
    (
        "legal",
        MAJOR,
        "fraud case",
        [
            "Northwind Tools accused of fraud by a supplier",
        ],
    ),
    (
        "legal",
        MAJOR,
        "antitrust suit",
        [
            "FTC sues to block Northwind Tools on antitrust grounds",
            "Northwind Tools hit with antitrust lawsuit",
        ],
    ),
    (
        "legal",
        MINOR,
        "legal",
        [
            "Northwind Tools faces class action lawsuit over drills",
            "Northwind Tools recalls 40,000 drills",
            "Northwind Tools reaches settlement with dealers",
            "Regulator opens probe into Northwind Tools",
            "Northwind Tools receives subpoena over exports",
        ],
    ),
    (
        "mna",
        MINOR,
        "merger, acquisition or sale",
        [
            "Northwind Tools to acquire Brightwheel for $2 billion",
            "Northwind Tools agrees merger with Brightwheel",
            "Northwind Tools receives takeover approach",
            "Brightwheel launches tender offer for Northwind Tools",
            "Northwind Tools announces spin-off of its saw unit",
            "Northwind Tools to divest its saw unit",
            "Northwind Tools buys 60% stake in Brightwheel",
        ],
    ),
    (
        "debt",
        MINOR,
        "debt",
        [
            "Northwind Tools prices $500 million senior notes offering",
            "Northwind Tools amends credit facility",
            "Northwind Tools completes refinancing of term loan",
            "Greyrock downgrades Northwind Tools credit rating",
            "Greyrock cuts Northwind Tools outlook to negative",
        ],
    ),
    (
        "debt",
        MAJOR,
        "default",
        [
            "Northwind Tools defaults on bond payment",
            "Northwind Tools misses interest payment",
        ],
    ),
    (
        "debt",
        MAJOR,
        "covenant breach",
        [
            "Northwind Tools breaches loan covenants",
            "Northwind Tools seeks covenant waiver from lenders",
        ],
    ),
    (
        "debt",
        MAJOR,
        "going-concern doubt",
        [
            "Northwind Tools warns of going concern doubt",
        ],
    ),
    (
        "debt",
        MAJOR,
        "bankruptcy",
        [
            "Northwind Tools files for Chapter 11",
            "Northwind Tools files for bankruptcy protection",
        ],
    ),
    (
        "dilution",
        MAJOR,
        "share offering",
        [
            "Northwind Tools announces public offering of common stock",
            "Northwind Tools prices secondary offering",
            "Northwind Tools plans rights issue",
        ],
    ),
    (
        "dilution",
        MAJOR,
        "at-the-market program",
        [
            "Northwind Tools launches at-the-market program",
        ],
    ),
    (
        "dilution",
        MAJOR,
        "convertible notes",
        [
            "Northwind Tools to sell $300 million of convertible notes",
        ],
    ),
    (
        "dilution",
        MAJOR,
        "private placement",
        [
            "Northwind Tools raises cash in private placement",
        ],
    ),
    (
        "trial",
        MAJOR,
        "trial failed",
        [
            "Northwind Bio's late-stage trial fails",
            "Northwind Bio drug fails in Phase 3 study",
        ],
    ),
    (
        "trial",
        MAJOR,
        "trial halted",
        [
            "Northwind Bio halts Phase 2 study after safety signal",
            "FDA places clinical hold on Northwind Bio trial",
        ],
    ),
    (
        "trial",
        MAJOR,
        "missed the endpoint",
        [
            "Northwind Bio drug misses primary endpoint",
            "Northwind Bio therapy did not meet its main endpoint",
        ],
    ),
    (
        "trial",
        MINOR,
        "trial news",
        [
            "Northwind Bio drug meets primary endpoint in Phase 3 trial",
            "Northwind Bio reports topline data",
            "Northwind Bio wins FDA approval for its inhaler",
            "Northwind Bio receives complete response letter",
        ],
    ),
    (
        "accounting",
        MAJOR,
        "restatement",
        [
            "Northwind Tools to restate 2025 results",
            "Northwind Tools announces restatement",
        ],
    ),
    (
        "accounting",
        MAJOR,
        "material weakness",
        [
            "Northwind Tools discloses material weakness",
        ],
    ),
    (
        "accounting",
        MAJOR,
        "auditor change",
        [
            "Northwind Tools auditor resigns",
            "Northwind Tools dismisses its auditor",
        ],
    ),
    (
        "accounting",
        MAJOR,
        "accounting problem",
        [
            "Northwind Tools delays 10-K filing",
            "Northwind Tools finds accounting errors",
        ],
    ),
    (
        "dividend",
        MAJOR,
        "dividend cut",
        [
            "Northwind Tools cuts quarterly dividend by half",
            "Northwind Tools dividend cut stuns holders",
        ],
    ),
    (
        "dividend",
        MAJOR,
        "dividend suspended",
        [
            "Northwind Tools suspends dividend",
            "Northwind Tools scraps its final dividend",
        ],
    ),
    (
        "dividend",
        MINOR,
        "dividend raised",
        [
            "Northwind Tools raises dividend 10%",
            "Northwind Tools hikes quarterly payout",
        ],
    ),
    (
        "delisting",
        MAJOR,
        "delisting notice",
        [
            "Northwind Tools receives Nasdaq delisting notice",
            "Northwind Tools gets NYSE notice of non-compliance",
            "Northwind Tools falls below minimum bid price",
        ],
    ),
    (
        "short_report",
        MAJOR,
        "short-seller report",
        [
            "Northwind Tools plunges after short-seller report",
            "Short seller Greywolf Research targets Northwind Tools",
            "Greywolf Research discloses short position in Northwind Tools",
        ],
    ),
    (
        "activist",
        MINOR,
        "activist stake",
        [
            "Activist investor Corvid Partners takes 6% stake in Northwind Tools",
            "Corvid Partners launches proxy fight at Northwind Tools",
            "Corvid Partners files 13D on Northwind Tools",
        ],
    ),
    (
        "dependency",
        MINOR,
        "new dependency",
        [
            "Northwind Tools says its largest customer is leaving",
            "Brightwheel accounts for 45% of revenue at Northwind Tools",
            "One buyer accounts for about 30 percent of its sales",
            "Northwind Tools signs exclusive supply agreement",
            "Northwind Tools names Brightwheel its sole supplier",
        ],
    ),
    (
        "insider",
        NONE,
        "insider trade",
        [
            "Northwind Tools CEO sells $2 million of shares",
            "Northwind Tools director buys 10,000 shares",
            "Insider selling picks up at Northwind Tools",
            "Northwind Tools: Form 4 filings on 2026-11-20",
        ],
    ),
]
HEADLINES = [
    (headline, tag, severity, label)
    for tag, severity, label, headlines in SAID
    for headline in headlines
]

# (headline, the tag it must not get): near misses of each tag.
NOT_TAGGED = [
    ("Northwind Tools opens a plant in Ohio", "earnings"),
    ("A quarter of Northwind Tools dealers stock the new drill", "earnings"),
    ("Northwind Tools opens a plant in Ohio", "guidance"),
    ("Analyst cuts price target on Northwind Tools", "guidance"),
    ("Northwind Tools cuts jobs as outlook darkens", "guidance"),
    ("Greyrock cuts Northwind Tools outlook to negative", "guidance"),
    ("Storm forecast shuts Northwind Tools plant", "guidance"),
    ("Northwind Tools CEO praises the new drill", "management"),
    ("CEO says Northwind Tools will not resign from the trade group", "management"),
    ("Northwind Tools CEO Says Company Leaves Russia", "management"),
    ("Northwind Tools hires 500 workers in Texas", "management"),
    ("Northwind Tools wins award for its drills", "legal"),
    ("Northwind Tools suits up for the trade show", "legal"),
    ("Northwind Tools buys back $500 million of shares", "mna"),
    ("Northwind Tools director buys 10,000 shares", "mna"),
    ("Northwind Tools opens a plant in Ohio", "mna"),
    ("Northwind Tools ships drills with default settings", "debt"),
    ("Northwind Tools notes strong demand", "debt"),
    ("Northwind Tools completes initial public offering of its unit", "dilution"),
    ("Northwind Tools offers a discount on drills", "dilution"),
    ("Northwind Tools buys back $500 million of shares", "dilution"),
    ("Northwind Tools starts phase 2 of plant expansion", "trial"),
    ("Northwind Tools goes on trial over patents", "trial"),
    ("Northwind Tools enters amended and restated credit agreement", "accounting"),
    ("Northwind Tools approves amendment and restatement of its bylaws", "accounting"),
    ("Northwind Tools hires an accounting chief", "accounting"),
    ("Northwind Tools declares quarterly dividend of $0.25", "dividend"),
    ("Northwind Tools cuts distribution centers", "dividend"),
    ("Northwind Tools lists new drills on its site", "delisting"),
    ("Northwind Tools short interest rises", "short_report"),
    ("Northwind Tools issues a short report on drill safety tips", "activist"),
    ("Northwind Tools activates new plant", "activist"),
    ("Northwind Tools wins a large customer", "dependency"),
    ("Northwind Tools accounts for its inventory at cost", "dependency"),
    ("Northwind Tools CEO sells the firm's vision to staff", "insider"),
    ("Northwind Tools shares fall", "insider"),
]


@pytest.mark.parametrize(("headline", "tag", "severity", "label"), HEADLINES)
def test_ac43_a_headline_gets_its_tag(headline: str, tag: str, severity: str, label: str) -> None:
    assert hit(tag, headline) == TagHit(tag, severity, label, in_title=True, by="words")


@pytest.mark.parametrize(("headline", "tag"), NOT_TAGGED)
def test_ac43_a_near_miss_does_not_get_the_tag(headline: str, tag: str) -> None:
    assert hit(tag, headline) is None


def test_ac43_every_tag_has_a_positive_and_a_negative_headline() -> None:
    assert {tag for _, tag, _, _ in HEADLINES} == set(TAGS)
    assert {tag for _, tag in NOT_TAGGED} == set(TAGS)
    # every word rule (each major and minor variety) is shown by a headline
    shown = {(tag, severity, label) for _, tag, severity, label in HEADLINES}
    assert shown == {(r.tag, r.severity, r.label) for r in WORD_RULES}


def test_a_plain_headline_has_no_tag() -> None:
    assert tag_story("Northwind Tools opens a plant in Ohio") == []
    assert tag_story("") == [] and tag_story("", "", "", ()) == []


def test_words_match_in_any_letter_case_on_word_boundaries() -> None:
    assert tags_of("NORTHWIND TOOLS TO RESTATE 2025 RESULTS") == {"accounting"}
    assert tags_of("northwind tools cfo resigns") == {"management"}
    assert hit("legal", "Northwind Tools sprobes the market") is None
    assert hit("debt", "Northwind Tools bankruptcylike sale") is None


def test_a_law_firm_advert_is_a_minor_legal_story_not_a_fraud_case() -> None:
    advert = "Hale & Marsh LLP reminds Northwind Tools holders of securities fraud class action"
    assert hit("legal", advert) == TagHit("legal", MINOR, "legal", True, "words")
    charged = "Northwind Tools founder charged with wire fraud"
    assert hit("legal", charged) == TagHit("legal", MAJOR, "fraud case", True, "words")


# ------------------------------------------------------------- 8-K items and forms

ITEMS = [
    ("1.01", "mna", MINOR, "8-K 1.01: material agreement"),
    ("1.03", "debt", MAJOR, "8-K 1.03: bankruptcy or receivership"),
    ("2.01", "mna", MINOR, "8-K 2.01: acquisition or sale completed"),
    ("2.02", "earnings", NONE, "8-K 2.02: results out"),
    ("2.03", "debt", MINOR, "8-K 2.03: new debt"),
    ("2.04", "debt", MAJOR, "8-K 2.04: debt called in early"),
    ("3.01", "delisting", MAJOR, "8-K 3.01: delisting notice"),
    ("3.02", "dilution", MAJOR, "8-K 3.02: unregistered share sale"),
    ("4.01", "accounting", MAJOR, "8-K 4.01: auditor change"),
    ("4.02", "accounting", MAJOR, "8-K 4.02: financial statements can't be relied on"),
    ("5.02", "management", MINOR, "8-K 5.02: director or officer change"),
]
FORMS = [
    ("NT 10-K", "accounting", MAJOR, "NT 10-K: late filing"),
    ("NT 10-Q", "accounting", MAJOR, "NT 10-Q: late filing"),
    ("NT 10-K/A", "accounting", MAJOR, "NT 10-K/A: late filing"),
    ("S-3", "dilution", MAJOR, "S-3: shelf registration"),
    ("S-3/A", "dilution", MAJOR, "S-3/A: shelf registration"),
    ("S-3ASR", "dilution", MAJOR, "S-3ASR: shelf registration"),
    ("424B2", "dilution", MAJOR, "Form 424B2: offering prospectus"),
    ("424B5", "dilution", MAJOR, "Form 424B5: offering prospectus"),
    ("SC 13D", "activist", MINOR, "SC 13D: activist stake"),
    ("SC 13D/A", "activist", MINOR, "SC 13D/A: activist stake"),
    ("SCHEDULE 13D", "activist", MINOR, "SCHEDULE 13D: activist stake"),
    ("Schedule 13D/A", "activist", MINOR, "SCHEDULE 13D/A: activist stake"),
    ("4", "insider", NONE, "Form 4: insider trade"),
    ("4/A", "insider", NONE, "Form 4/A: insider trade"),
    ("Form 4", "insider", NONE, "Form 4: insider trade"),
    ("  nt  10-q ", "accounting", MAJOR, "NT 10-Q: late filing"),
]
FILING_TITLE = "Northwind Tools (NWTL) filing"


@pytest.mark.parametrize(("item", "tag", "severity", "label"), ITEMS)
def test_ac43_every_8k_item_maps_to_its_tag(item: str, tag: str, severity: str, label: str) -> None:
    expected = [TagHit(tag, severity, label, in_title=False, by="item")]
    assert tag_story(FILING_TITLE, "", "8-K", [item]) == expected
    assert tag_story(FILING_TITLE, "", "8-K/A", [f"Item {item}", "9.01"]) == expected


@pytest.mark.parametrize(("form", "tag", "severity", "label"), FORMS)
def test_ac43_every_form_type_maps_to_its_tag(
    form: str, tag: str, severity: str, label: str
) -> None:
    assert tag_story(FILING_TITLE, "", form) == [TagHit(tag, severity, label, False, "form")]


def test_ac43_the_item_and_form_tables_are_the_spec_s() -> None:
    assert {item for item, _, _, _ in ITEMS} == {rule.item for rule in ITEM_RULES}
    listed = "1.01 1.03 2.01 2.02 2.03 2.04 3.01 3.02 4.01 4.02 5.02"
    assert {rule.item for rule in ITEM_RULES} == set(listed.split())
    for rule in FORM_RULES:
        assert any(rule.regex.fullmatch(form_type(form)) for form, _, _, _ in FORMS), rule.pattern


@pytest.mark.parametrize(
    "form",
    ["10-Q", "10-K", "10-K/A", "20-F", "40-F", "6-K", "8-K", "SC 13G", "S-3D", "S-8", "144", ""],
)
def test_other_forms_carry_no_tag_by_themselves(form: str) -> None:
    assert tag_story(FILING_TITLE, "", form) == []
    assert tag_story(FILING_TITLE, "", form, ["9.01", "7.01", "8.01", "5.07"]) == []


def test_item_1_01_is_a_dependency_only_with_the_words() -> None:
    plain = tag_story(FILING_TITLE, "A supply agreement was signed.", "8-K", ["1.01"])
    assert [h.tag for h in plain] == ["mna"]
    said = tag_story(FILING_TITLE, "Brightwheel becomes its sole supplier.", "8-K", ["1.01"])
    assert said == [
        TagHit("mna", MINOR, "8-K 1.01: material agreement", False, "item"),
        TagHit("dependency", MINOR, "8-K 1.01: agreement that makes a dependency", False, "item"),
    ]
    # the words with another item are still words
    other = hit("dependency", FILING_TITLE, "Brightwheel becomes its sole supplier.", "8-K", "8.01")
    assert other == TagHit("dependency", MINOR, "new dependency", False, "words")


# ----------------------------------------------------------------------- which evidence wins


def test_item_5_02_alone_is_a_minor_management_change() -> None:
    assert tag_story(FILING_TITLE, "", "8-K", ["5.02"]) == [
        TagHit("management", MINOR, "8-K 5.02: director or officer change", False, "item")
    ]


def test_item_5_02_is_major_when_the_words_say_the_ceo_or_cfo_leaves() -> None:
    cfo = hit("management", "Northwind Tools CFO resigns", "", "8-K", "5.02")
    assert cfo == TagHit("management", MAJOR, "CFO leaves (8-K 5.02)", True, "words")
    ceo = hit("management", FILING_TITLE, "CEO Jane Doe will step down in May.", "8-K", "5.02")
    assert ceo == TagHit("management", MAJOR, "CEO leaves (8-K 5.02)", False, "words")
    director = hit("management", "Northwind Tools director resigns", "", "8-K", "5.02")
    assert director == TagHit(
        "management", MINOR, "8-K 5.02: director or officer change", True, "item"
    )


def test_the_most_severe_evidence_wins() -> None:
    both = "Northwind Tools raises revenue guidance but cuts its profit forecast"
    assert hit("guidance", both) == TagHit("guidance", MAJOR, "guidance cut", True, "words")
    debt = hit("debt", "Northwind Tools amends credit facility after covenant breach")
    assert debt == TagHit("debt", MAJOR, "covenant breach", True, "words")
    # the item is major, the words minor: the item
    filed = hit("debt", "Northwind Tools amends credit facility", "", "8-K", "2.04")
    assert filed == TagHit("debt", MAJOR, "8-K 2.04: debt called in early", True, "item")
    # the words are major, the item minor: the words, and the label names the filing
    words = hit("debt", "Northwind Tools files for Chapter 11", "", "8-K", "2.03")
    assert words == TagHit("debt", MAJOR, "bankruptcy (8-K 2.03)", True, "words")


def test_an_item_or_a_form_beats_words_at_equal_severity() -> None:
    restated = hit("accounting", "Northwind Tools to restate 2025 results", "", "8-K", "4.02")
    assert restated == TagHit(
        "accounting", MAJOR, "8-K 4.02: financial statements can't be relied on", True, "item"
    )
    late = hit("accounting", "Northwind Tools delays 10-K filing", "", "NT 10-K")
    assert late == TagHit("accounting", MAJOR, "NT 10-K: late filing", True, "form")
    results = hit("earnings", "Northwind Tools reports third-quarter results", "", "8-K", "2.02")
    assert results == TagHit("earnings", NONE, "8-K 2.02: results out", True, "item")


def test_the_graver_of_two_items_of_one_tag_names_the_hit() -> None:
    both = hit("accounting", FILING_TITLE, "", "8-K", "4.01", "4.02")
    assert both is not None and both.label.startswith("8-K 4.02")
    debt = hit("debt", FILING_TITLE, "", "8-K", "2.03", "2.04", "1.03")
    assert debt == TagHit("debt", MAJOR, "8-K 1.03: bankruptcy or receivership", False, "item")


def test_one_hit_per_tag_in_the_order_of_the_tag_list() -> None:
    title = "Northwind Tools cuts guidance, CFO resigns and the dividend is suspended"
    summary = "Third-quarter results missed. The auditor resigned. Lenders gave a covenant waiver."
    hits = tag_story(title, summary, "8-K", ["2.02", "5.02", "9.01"])
    assert [(h.tag, h.severity) for h in hits] == [
        ("earnings", NONE),
        ("guidance", MAJOR),
        ("management", MAJOR),
        ("debt", MAJOR),
        ("accounting", MAJOR),
        ("dividend", MAJOR),
    ]
    assert len({h.tag for h in hits}) == len(hits)
    assert tag_story(title, summary, "8-K", ["2.02", "5.02", "9.01"]) == hits  # same in, same out


def test_in_title_is_about_the_tag_s_words_in_the_title() -> None:
    in_title = hit("guidance", "Northwind Tools cuts guidance")
    in_summary = hit("guidance", "Northwind Tools has a hard week", "It cuts guidance.")
    assert in_title is not None and in_title.in_title
    assert in_summary == TagHit("guidance", MAJOR, "guidance cut", False, "words")
    # the title has the tag's words, the summary graver ones: the title's severity
    mixed = hit("management", "Northwind Tools names new CFO", "CFO Jane Doe resigned in May.")
    assert mixed == TagHit("management", MINOR, "management change", True, "words")
    # in a filing the summary is the filer's own text: its graver words count
    filed = hit("management", "Northwind Tools names new CFO", "CFO Jane Doe resigned.", "8-K")
    assert filed == TagHit("management", MAJOR, "CFO leaves", True, "words")
    # an item says nothing about the title
    assert hit("management", "Northwind Tools names new CFO", "", "8-K", "5.02") == TagHit(
        "management", MINOR, "8-K 5.02: director or officer change", True, "item"
    )


@pytest.mark.parametrize(
    ("title", "summary", "tag", "severity"),
    [
        ("Northwind Tools reaffirms outlook", "Rival Acme cut its forecast.", "guidance", NONE),
        ("Northwind Tools settles patent lawsuit", "The DOJ is probing a rival.", "legal", MINOR),
        ("Northwind Tools names new CFO", "Acme's CEO Jane Doe resigned.", "management", MINOR),
    ],
)
def test_ac41_grave_words_in_the_summary_do_not_make_a_title_s_check_major(
    title: str, summary: str, tag: str, severity: str
) -> None:
    found = hit(tag, title, summary)
    assert found is not None and found.in_title and found.severity == severity
    if severity == NONE:
        assert not opens_check(found, kind="about", origin="feed")
    else:
        assert opens_check(found, kind="about", origin="feed")  # a minor check, not a major one


def test_a_long_text_is_read_quickly() -> None:
    summary = "Northwind Tools CEO Jane Doe said the plant cuts its costs and raises its output. "
    assert tags_of("Northwind Tools opens a plant", summary * 400) == set()


# --------------------------------------------------------------------------- the tables

# Every rule of the three tables as (tag, severity, label).
RULES: list[tuple[str, str, str]] = [
    *((r.tag, r.severity, r.label) for r in WORD_RULES),
    *((r.tag, r.severity, r.label) for r in ITEM_RULES),
    *((r.tag, r.severity, r.label) for r in FORM_RULES),
]


def test_the_tags_are_the_15_of_the_spec() -> None:
    assert len(TAGS) == len(set(TAGS)) == 15
    assert SEVERITIES == ("major", "minor", "none")
    assert {tag for tag, _, _ in RULES} == set(TAGS)
    assert {severity for _, severity, _ in RULES} == set(SEVERITIES)


def test_each_tag_s_severities_are_the_table_s() -> None:
    by_tag: dict[str, set[str]] = {tag: set() for tag in TAGS}
    for tag, severity, _ in RULES:
        by_tag[tag].add(severity)
    assert by_tag == {
        "earnings": {NONE},
        "guidance": {MAJOR, NONE},
        "management": {MAJOR, MINOR},
        "legal": {MAJOR, MINOR},
        "mna": {MINOR},
        "debt": {MAJOR, MINOR},
        "dilution": {MAJOR},
        "trial": {MAJOR, MINOR},
        "accounting": {MAJOR},
        "dividend": {MAJOR, MINOR},
        "delisting": {MAJOR},
        "short_report": {MAJOR},
        "activist": {MINOR},
        "dependency": {MINOR},
        "insider": {NONE},
    }


def test_the_major_labels_are_keyed_like_the_risk_discounts() -> None:
    majors = {tag for tag, severity, _ in RULES if severity == MAJOR}
    assert set(MAJOR_LABELS) == majors == set(DEFAULT_RISK_DISCOUNTS)
    assert MAJOR_LABELS["debt"] == "debt distress" and MAJOR_LABELS["trial"] == "failed trial"


def test_labels_are_short() -> None:
    assert all(0 < len(label) <= 40 for _, _, label in RULES)


# ------------------------------------------------------------------- opens_check

CUT = TagHit("guidance", MAJOR, "guidance cut", in_title=True, by="words")
CUT_IN_SUMMARY = TagHit("guidance", MAJOR, "guidance cut", in_title=False, by="words")
DEAL = TagHit("mna", MINOR, "merger, acquisition or sale", in_title=True, by="words")
OFFICER = TagHit("management", MINOR, "8-K 5.02: director or officer change", False, "item")
RESULTS = TagHit("earnings", NONE, "results", in_title=True, by="words")
FORM_4 = TagHit("insider", NONE, "Form 4: insider trade", in_title=False, by="form")


def test_ac41_an_about_story_with_the_words_in_its_title_opens_a_check() -> None:
    assert opens_check(CUT, kind="about", origin="feed")
    assert opens_check(DEAL, kind="about", origin="gdelt")
    assert opens_check(CUT, kind="about", origin="provider", source_tags=["earnings", "megacap"])


def test_ac41_words_only_in_the_summary_do_not() -> None:
    assert not opens_check(CUT_IN_SUMMARY, kind="about", origin="feed")
    assert not opens_check(OFFICER, kind="about", origin="feed")


def test_ac41_a_mention_never_opens_a_check() -> None:
    assert not opens_check(CUT, kind="mention", origin="feed")
    assert not opens_check(CUT, kind="mention", origin="filing")
    assert not opens_check(CUT, kind="", origin="feed")


def test_ac41_an_edgar_filing_opens_a_check_whatever_its_title() -> None:
    assert opens_check(OFFICER, kind="about", origin="filing")
    assert opens_check(CUT_IN_SUMMARY, kind="about", origin="filing")
    assert opens_check(CUT, kind="about", origin="filing", source_tags=["sec-8k"])


@pytest.mark.parametrize("low_key", ["social", "insider"])
def test_ac41_a_social_or_insider_story_never_opens_a_check(low_key: str) -> None:
    assert not opens_check(CUT, kind="about", origin="feed", source_tags=[low_key])
    assert not opens_check(CUT, kind="about", origin="filing", source_tags=["sec", low_key])


def test_ac41_a_tag_without_a_check_never_opens_one() -> None:
    assert not opens_check(RESULTS, kind="about", origin="feed")
    assert not opens_check(RESULTS, kind="about", origin="filing")
    assert not opens_check(FORM_4, kind="about", origin="filing")


def test_never_open_is_the_spider_s_low_key_tags() -> None:
    assert set(rules.LOW_KEY_TAGS) == NEVER_OPEN == {"social", "insider"}


def test_ac41_from_a_story_to_a_check() -> None:
    title, summary = "Northwind Tools opens a plant", "It also withdraws its forecast."
    (in_summary,) = tag_story(title, summary)
    assert not opens_check(in_summary, kind="about", origin="feed")
    (in_title,) = tag_story("Northwind Tools withdraws its forecast")
    assert opens_check(in_title, kind="about", origin="feed")
    assert not opens_check(in_title, kind="mention", origin="feed")
    (filed,) = tag_story(FILING_TITLE, "", "NT 10-Q")
    assert opens_check(filed, kind="about", origin="filing")


# ------------------------------------------------------------------------- small helpers


def test_thesis_break_items_are_1_03_and_4_02() -> None:
    assert THESIS_BREAK_ITEMS == ("1.03", "4.02")
    assert thesis_break_items(["2.02", "9.01"]) == ()
    assert thesis_break_items(["4.02"]) == ("4.02",)
    assert thesis_break_items(["Item 4.02", "5.02", "1.03", "4.02"]) == ("1.03", "4.02")
    assert thesis_break_items([]) == ()
    assert thesis_break_items(["2.04", "4.01", "14.02", "1.031"]) == ()


def test_item_numbers_come_in_one_form() -> None:
    assert item_numbers(["5.02", "Item 2.02", " 1.3 ", "Items", ""]) == ("5.02", "2.02", "1.03")


@pytest.mark.parametrize(
    ("form", "clean"),
    [("8-K", "8-K"), ("form 4", "4"), ("  sc   13d/a ", "SC 13D/A"), ("Form NT 10-K", "NT 10-K")],
)
def test_form_types_come_in_one_form(form: str, clean: str) -> None:
    assert form_type(form) == clean
