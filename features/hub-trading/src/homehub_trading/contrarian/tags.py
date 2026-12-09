"""What a story or a filing is about: tags, and the thesis check each would open.

Pure and deterministic: three rule tables in the manner of ``rules.TAG_RULES``. No LLM.

- ``WORD_RULES``: words in the title and the summary, in any letter case, on word boundaries.
- ``ITEM_RULES``: 8-K item numbers.
- ``FORM_RULES``: form types. Items and forms are the SEC's own labels, so they beat words.

A tag has at most one **major** variety (``MAJOR_LABELS``, the kinds a risk discount is set
for), so discounts and open checks are keyed by tag. One :class:`TagHit` per tag comes back:
the most severe evidence, and at equal severity an item or a form before words.

To add a phrasing, add it to a row here and a headline to ``tests/test_contrarian_tags.py``.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

TAGS = (
    *("earnings", "guidance", "management", "legal", "mna", "debt", "dilution", "trial"),
    *("accounting", "dividend", "delisting", "short_report", "activist", "dependency", "insider"),
)
MAJOR, MINOR, NONE = "major", "minor", "none"
SEVERITIES = (MAJOR, MINOR, NONE)  # most severe first
WORDS, ITEM, FORM = "words", "item", "form"

# The major variety of each tag that has one, in the words of the discount list.
MAJOR_LABELS: Mapping[str, str] = {
    "guidance": "guidance cut",
    "management": "CEO or CFO leaves",
    "legal": "regulator or criminal case",
    "debt": "debt distress",
    "dilution": "dilution",
    "trial": "failed trial",
    "accounting": "accounting",
    "dividend": "dividend cut",
    "delisting": "delisting notice",
    "short_report": "short-seller report",
}
# Spider tags whose stories never open a check (the same keys as rules.LOW_KEY_TAGS).
NEVER_OPEN = frozenset({"social", "insider"})
# TB1: 8-K items that are a hard thesis break (bankruptcy; statements can't be relied on).
THESIS_BREAK_ITEMS = ("1.03", "4.02")


@dataclass(frozen=True)
class TagHit:
    """One tag of a story, with the evidence that won."""

    tag: str  # one of TAGS
    severity: str  # "major" | "minor" | "none": the thesis check it would open
    label: str  # short words for the alert and the UI, e.g. "CFO leaves (8-K 5.02)"
    in_title: bool  # the tag's words were found in the title (not only the summary)
    by: str  # "words" | "item" | "form"


@dataclass(frozen=True)
class WordRule:
    tag: str
    severity: str
    label: str
    pattern: str
    regex: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "regex", re.compile(rf"\b(?:{self.pattern})\b", re.IGNORECASE))


@dataclass(frozen=True)
class ItemRule:
    item: str  # the 8-K item number
    tag: str
    severity: str
    label: str
    needs_words: bool = False  # counts only when the tag's words are in the story too


@dataclass(frozen=True)
class FormRule:
    pattern: str  # the whole form type, upper case
    tag: str
    severity: str
    label: str
    regex: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "regex", re.compile(self.pattern))


# ---------------------------------------------------------------------------- pattern parts

# The words between a verb and its noun: "cuts [its full-year profit] forecast".
_OF_WHAT = (
    r"(?:(?:its|the|their|full[- ]year|fiscal[- ]year|annual|yearly|quarterly|fiscal|FY ?\d{2,4}"
    r"|20\d\d|(?:first|second|third|fourth|current|next)[- ]quarter|Q[1-4]|year|profit|earnings"
    r"|revenue|sales|EPS|growth|margin|income|adjusted|operating|financial|net|organic"
    r"|cash[- ]flow|and) ){0,6}"
)
_GUIDANCE = r"(?:guidance|outlook|forecasts?)"
_IS = r"(?:(?:is|was|are|were|will be|to be|has been|have been) )?"  # "the dividend is cut"
_NOT_A_RATING = r"(?! (?:to|at) (?:negative|stable|positive))"  # "outlook to negative" is debt
_CUTS = (
    r"(?:cuts?|cutting|lowers?|lowered|lowering|slash(?:es|ed|ing)?|reduc(?:es|ed|ing)|trims?"
    r"|trimmed|trimming)"
)
_DROPS = (
    r"(?:withdraws?|withdrew|withdrawing|suspends?|suspended|suspending|pulls?|pulled|pulling"
    r"|scraps?|scrapped|abandons?|abandoned|drops?|dropped)"
)
_RAISES = (
    r"(?:raises?|raised|raising|lifts?|lifted|lifting|boosts?|boosted|boosting|hikes?|hiked"
    r"|increases?|increased|increasing|upgrades?|upgraded)"
)

_CEO = r"(?:CEO|chief executive(?: officer)?)"
_CFO = r"(?:CFO|chief financial officer|finance chief)"
_ROLE = (
    r"(?:CEO|CFO|COO|CTO|chief \w+(?: officer)?|finance chief|chair(?:man|woman|person)?"
    r"|president|general counsel|directors?|board members?|founder|treasurer|controller)"
)
_NAME_CHAR = rf"[\w.'{chr(0x2019)}-]"  # letters, digits and both kinds of apostrophe
# A person's name, or small words, between a role and what happens: "CFO [Jane Doe is set to]".
# A name starts with a capital, so "CEO says he will not resign" is not read as a departure.
_WHO = (
    rf"(?:(?-i:[A-Z]{_NAME_CHAR}*|of|and|at|the|its|is|are|was|will|has|had|to|set|plans"
    r"|expected|due|abruptly|suddenly|unexpectedly),? ){0,5}?"
)
_PLACE = r"(?:the )?(?:company|firm|post|role|job|position)"
_LEAVES = (
    r"(?:resign(?:s|ed|ing|ation)?|step(?:s|ped|ping)? (?:down|aside)|depart(?:s|ed|ing|ure)?"
    r"|retir(?:es?|ed|ing|ement)|quits?|quitting|ousted|ouster|fired|sacked|dismissed|removed"
    rf"|terminated|(?:leave|leaves|leaving) {_PLACE})"
)
_SMALL = r"(?:its |the |a )?"
_MONEY = r"(?:\$?[\d.,]+(?: (?:million|billion|thousand))?[mbk]? (?:(?:of|in|worth of) )?)?"


def _leaves(role: str) -> str:
    """The ways a headline says that ``role`` goes."""
    return (
        rf"{role},? {_WHO}(?:to )?{_LEAVES}"  # "CFO Jane Doe resigns", "CEO to step down"
        rf"|{role} (?:leaves|leaving|exits|exiting|to leave|to exit|is leaving|will leave)"
        rf"|{_LEAVES} (?:as|of) {_SMALL}(?:[\w-]+ ){{0,3}}?{role}"  # "steps down as chair and CEO"
        rf"|(?:fires|ousts|removes|dismisses|sacks|replaces|pushes out|parts ways with) "
        rf"(?:its |the |longtime )?(?:[\w-]+ ){{0,2}}?{role}"
        rf"|(?:exit|firing|removal) of {_SMALL}(?:[\w-]+ ){{0,2}}?{role}"
        rf"|{role} (?:departure|exit|resignation|ouster|retirement)"
    )


_DIVIDEND = (
    r"(?:(?:its|the|their|quarterly|annual|interim|final|common|cash|regular|shareholder|special"
    r"|monthly|semi-annual|full-year|year-end|stock|and) ){0,4}(?:dividends?|payout)"
)
_PHASE = r"phase (?:[1-3]|I{1,3}|one|two|three)(?:[ab]|/[1-3]|/I{1,3})?"
_TRIAL = r"(?:trial|study|studies)"
_FAILS = r"(?:fails?|failed|flops?|flopped|unsuccessful)"
_HALTS = (
    r"(?:halts?|halted|pauses?|paused|suspends?|suspended|stops?|stopped|terminates?|terminated"
    r"|discontinues?|discontinued)"
)
_NOT_A_CONTRACT = (
    r"(?! of (?:(?:the|its|a) )?(?:[\w-]+ ){0,4}?"
    r"(?:agreement|plan|bylaws|by-laws|certificate|charter|articles|lease|indenture))"
)
# "buys back shares" and "buys 10,000 shares" are not a takeover
_NOT_SHARES = r"(?!back\b|\$?[\d,.]+ (?:\w+ )?(?:(?:of|in) )?(?:shares|stock|worth)\b)"
_INSIDER = r"(?:CEO|CFO|COO|directors?|chair(?:man|woman)?|president|officers?|insiders?|founder)"


# ---------------------------------------------------------------------------------- tables

# Words (table 6.4). Within a tag the most severe row that matches wins, then the first.
WORD_RULES: tuple[WordRule, ...] = (
    WordRule(
        "earnings",
        NONE,
        "results",
        r"earnings|EPS|(?:first|second|third|fourth)[- ]quarter|Q[1-4]|[1-4]Q(?:\d\d)?"
        r"|quarterly (?:results|profit|loss|revenue|sales|report)"
        r"|(?:full[- ]year|annual|fiscal(?: year)?(?: 20\d\d)?|preliminary|financial) results"
        r"|reports? (?:record |strong |weak |mixed )?results|results of operations"
        r"|(?:profit|revenue|sales) (?:beats?|miss(?:es)?|tops?|falls? short)"
        r"|(?:beats?|miss(?:es)?|tops?) (?:\w+ )?(?:estimates|expectations|forecasts)",
    ),
    WordRule(
        "guidance",
        MAJOR,
        "guidance cut",
        rf"{_CUTS} {_OF_WHAT}{_GUIDANCE}{_NOT_A_RATING}"
        rf"|{_GUIDANCE} {_IS}(?:cuts?|lowered|reduced|slashed|trimmed)"
        r"|profit warning|warns (?:on|of|about) (?:\w+ )?(?:profits?|earnings|sales|revenue)"
        r"|guides (?:lower|below|down)",
    ),
    WordRule(
        "guidance",
        MAJOR,
        "guidance withdrawn",
        rf"{_DROPS} {_OF_WHAT}{_GUIDANCE}"
        rf"|{_GUIDANCE} {_IS}(?:withdrawn|suspended|pulled|scrapped|abandoned)",
    ),
    WordRule(
        "guidance",
        NONE,
        "guidance raised",
        rf"{_RAISES} {_OF_WHAT}{_GUIDANCE}"
        rf"|{_GUIDANCE} {_IS}(?:raised|lifted|boosted|hiked|increased)",
    ),
    WordRule(
        "guidance",
        NONE,
        "guidance",
        r"guidance|(?:reaffirms?|reiterates?|maintains?|confirms?|issues?|provides?|updates?"
        rf"|narrows?|sets?|gives?) {_OF_WHAT}(?:outlook|forecasts?)"
        r"|(?:full[- ]year|annual|fiscal|profit|earnings|revenue|sales) (?:outlook|forecasts?)",
    ),
    WordRule("management", MAJOR, "CEO leaves", _leaves(_CEO)),
    WordRule("management", MAJOR, "CFO leaves", _leaves(_CFO)),
    WordRule(
        "management",
        MINOR,
        "management change",
        rf"{_ROLE},? {_WHO}(?:to )?{_LEAVES}|{_LEAVES} (?:as|of) {_SMALL}(?:[\w-]+ ){{0,3}}?{_ROLE}"
        r"|(?:names?|named|appoints?|appointed|hires?|hired|taps?|tapped|promotes?|promoted"
        rf"|elects?|elected|picks?|picked) (?:{_NAME_CHAR}+ ){{0,5}}?(?:as |to be )?"
        rf"{_SMALL}(?:new |next |interim |acting |permanent )?{_ROLE}"
        rf"|(?:new|next|interim|acting|incoming|outgoing) {_ROLE}"
        rf"|{_ROLE} (?:search|succession|transition|change|appointment|appointed|named"
        r"|departure|exit|resignation)"
        r"|management (?:changes?|shake-?up|reshuffle|overhaul)"
        r"|leadership (?:changes?|transition|shake-?up)"
        r"|executive (?:departures?|shake-?up|changes?)|board (?:shake-?up|changes?|reshuffle)"
        r"|departure of (?:directors|certain officers)|election of directors"
        r"|appointment of (?:certain )?officers",
    ),
    WordRule(
        "legal",
        MAJOR,
        "DOJ or criminal case",
        r"DOJ|Department of Justice|Justice Department|U\.?S\.? attorney|federal prosecutors?"
        r"|criminal (?:probe|investigation|charges?|case|complaint)|grand jury",
    ),
    WordRule(
        "legal",
        MAJOR,
        "SEC charges",
        r"SEC (?:charges?|charged|sues|sued|accuses|accused|complaint|enforcement action"
        r"|lawsuit|files (?:suit|charges))|(?:charged|sued|accused) by (?:the )?SEC"
        r"|Securities and Exchange Commission (?:charges?|sues|accuses)|Wells notice",
    ),
    WordRule(
        "legal",
        MAJOR,
        "indictment",
        r"indict(?:s|ed|ment|ments)?|arrested|pleads? guilty|pleaded guilty|convicted|conviction",
    ),
    WordRule(
        "legal",
        MAJOR,
        "fraud case",
        # "securities fraud" alone is the wording of law-firm adverts: left to the minor row
        r"(?<!securities )fraud|fraudulent|defrauded|embezzl\w+|bribery|bribes?"
        r"|money[- ]laundering|ponzi",
    ),
    WordRule(
        "legal",
        MAJOR,
        "antitrust suit",
        r"antitrust (?:\w+ ){0,2}?(?:suit|lawsuit|case|complaint|charges?|trial|action)"
        r"|(?:sues?|sued|lawsuit|suit|complaint) (?:[\w-]+ ){0,6}?(?:antitrust|monopol\w+)"
        r"|FTC (?:sues|sued|lawsuit|suit|complaint)",
    ),
    WordRule(
        "legal",
        MINOR,
        "legal",
        r"lawsuits?|sues?|sued|suing|class[- ]action|settlements?|settles?|settled|probes?"
        r"|investigations?|investigat(?:es|ed|ing)|subpoenas?|subpoenaed|recalls?|recalled"
        r"|litigation|verdict|injunction|fined|civil penalty",
    ),
    WordRule(
        "mna",
        MINOR,
        "merger, acquisition or sale",
        rf"acquires?|acquired|acquiring|acquisitions?|(?:to buy|buys|buying) {_NOT_SHARES}|buyout"
        r"|mergers?|merges?|merging|to merge|takeover|take[- ]private|tender offer"
        r"|spin[- ]?offs?|spins? off|spinning off|divest(?:s|ed|ing|iture|ment)?"
        r"|to be acquired|unsolicited (?:bid|offer|proposal)|hostile bid|business combination"
        r"|sells? (?:[\w-]+ ){0,3}?(?:unit|division|business|subsidiary)",
    ),
    WordRule(
        "debt",
        MAJOR,
        "default",
        r"defaults? on|defaulted|in default|(?:event|notice) of default"
        r"|(?:payment|debt|loan|bond) default"
        r"|miss(?:es|ed)? (?:an? )?(?:interest|bond|debt|coupon|loan) payment",
    ),
    WordRule(
        "debt",
        MAJOR,
        "covenant breach",
        r"covenant (?:breach|violation|default|waiver)"
        r"|(?:breach(?:es|ed)?|violat(?:es|ed|ion)) (?:of )?(?:[\w-]+ ){0,3}?covenants?",
    ),
    WordRule("debt", MAJOR, "going-concern doubt", r"going[- ]concern|substantial doubt"),
    WordRule(
        "debt",
        MAJOR,
        "bankruptcy",
        r"chapter (?:7|11|15)|bankruptcy|bankrupt|insolven(?:t|cy)|creditor protection"
        r"|receivership",
    ),
    WordRule(
        "debt",
        MINOR,
        "debt",
        r"notes offering|senior notes|(?:offering|pricing|issuance|sale) of (?:[\w$.,%-]+ ){0,5}?"
        r"(?:notes|bonds|debentures)|bond (?:offering|sale|issue)"
        r"|credit (?:facility|agreement|line)|revolving (?:credit|facility)|term loan"
        r"|refinanc(?:e|es|ed|ing)|debt (?:offering|refinancing|restructuring|exchange)"
        r"|(?:rating|credit rating|debt rating) (?:downgrades?|cut|lowered)"
        r"|downgrad(?:e|es|ed) (?:[\w-]+ ){0,4}?(?:credit|debt|rating|to junk)"
        r"|outlook (?:revised )?to negative|junk (?:status|rating)",
    ),
    WordRule(
        "dilution",
        MAJOR,
        "share offering",
        r"(?<!initial )(?:public|secondary|follow[- ]on|registered direct|underwritten|equity"
        r"|share|stock) offering|offering of (?:[\w$.,-]+ ){0,4}?(?:shares|stock|units)"
        r"|rights (?:offering|issue)|shelf registration|capital raise|equity raise"
        r"|unregistered sales? of equity|dilut(?:ion|ive|es?|ed|ing)",
    ),
    WordRule(
        "dilution",
        MAJOR,
        "at-the-market program",
        r"at[- ]the[- ]market|ATM (?:program|offering|facility)",
    ),
    WordRule(
        "dilution",
        MAJOR,
        "convertible notes",
        r"convertible (?:senior |subordinated )?(?:notes?|bonds?|debentures?|preferred)",
    ),
    WordRule(
        "dilution",
        MAJOR,
        "private placement",
        r"private placement|PIPE (?:deal|financing|offering|transaction)",
    ),
    WordRule(
        "trial",
        MAJOR,
        "trial failed",
        rf"{_TRIAL} (?:[\w-]+ ){{0,3}}?{_FAILS}|{_FAILS} (?:[\w-]+ ){{0,4}}?{_TRIAL}"
        rf"|{_TRIAL} failure",
    ),
    WordRule(
        "trial",
        MAJOR,
        "trial halted",
        rf"(?:{_TRIAL}|enrollment|dosing) (?:[\w-]+ ){{0,3}}?{_HALTS}"
        rf"|{_HALTS} (?:[\w-]+ ){{0,4}}?(?:{_TRIAL}|enrollment|dosing)|clinical hold",
    ),
    WordRule(
        "trial",
        MAJOR,
        "missed the endpoint",
        r"(?:miss(?:es|ed)?|fail(?:s|ed)? to (?:meet|achieve|reach|hit)"
        r"|(?:did not|does not|didn't|doesn't) (?:meet|achieve|reach)) (?:[\w-]+ ){0,4}?"
        r"end ?points?|end ?points? (?:not met|missed)",
    ),
    WordRule(
        "trial",
        MINOR,
        "trial news",
        rf"{_PHASE} (?:[\w-]+ ){{0,2}}?(?:{_TRIAL}|data|results|readout|program)"
        rf"|{_TRIAL} (?:[\w-]+ ){{0,2}}?{_PHASE}|clinical (?:trial|study|data)"
        r"|(?:late|mid|early)[- ]stage (?:trial|study|data)|pivotal (?:trial|study)"
        r"|top[- ]?line|primary end ?point|FDA (?:approv\w+|clearance|clears|accepts|grants"
        r"|reject\w*|declines|advisory|panel|decision)|approved by (?:the )?FDA|PDUFA"
        r"|complete response letter|new drug application|breakthrough therapy",
    ),
    WordRule(
        "accounting",
        MAJOR,
        "restatement",
        rf"(?<!amendment and )restatements?{_NOT_A_CONTRACT}"
        r"|(?:restates?|restated|restating) (?:its |their |the )?(?:[\w-]+ ){0,3}?"
        r"(?:results|earnings|financials?|statements|accounts|figures|numbers|revenue|profit)"
        r"|(?:to|will|must) restate|non[- ]reliance|no longer be relied (?:up)?on",
    ),
    WordRule("accounting", MAJOR, "material weakness", r"material weakness(?:es)?"),
    WordRule(
        "accounting",
        MAJOR,
        "auditor change",
        r"auditor (?:[\w-]+ ){0,2}?(?:resigns?|resigned|resignation|quits?|dismissed|fired"
        r"|replaced|departs?|steps down)|(?:dismiss(?:es|ed)?|fires?|fired|replaces?|replaced"
        r"|changes?|changed) (?:its )?(?:[\w-]+ ){0,2}?(?:auditors?|accounting firm)"
        r"|resignation of (?:[\w-]+ ){0,3}?(?:auditors?|accounting firm)"
        r"|(?:change of|changes in) (?:[\w'-]+ ){0,2}?(?:auditors?|certifying accountant)",
    ),
    WordRule(
        "accounting",
        MAJOR,
        "accounting problem",
        r"accounting (?:irregularit\w+|errors?|probe|investigation|scandal|issues?|problems?"
        r"|misstatements?)|misstat\w+|audit committee (?:investigation|review|probe)"
        r"|delays? (?:[\w-]+ ){0,3}?(?:10-K|10-Q|annual report|quarterly report)|late filing"
        r"|unable to (?:timely )?file|notification of late filing",
    ),
    WordRule(
        "dividend",
        MAJOR,
        "dividend cut",
        rf"(?:{_CUTS}|halves|halved) {_DIVIDEND}"
        rf"|(?:dividends?|payout) {_IS}(?:cuts?|reduction|reduced|slashed|halved|lowered)",
    ),
    WordRule(
        "dividend",
        MAJOR,
        "dividend suspended",
        r"(?:suspends?|suspended|suspending|halts?|halted|scraps?|scrapped|eliminat(?:es|ed|ing)"
        r"|omits?|omitted|cancels?|cancell?ed|axes|axed|pauses?|paused|stops?|stopped) "
        rf"{_DIVIDEND}|(?:dividends?|payout) {_IS}(?:suspension|suspended|halted|scrapped"
        r"|eliminated|omitted|cancell?ed|axed|paused)",
    ),
    WordRule(
        "dividend",
        MINOR,
        "dividend raised",
        rf"{_RAISES} {_DIVIDEND}"
        rf"|(?:dividends?|payout) {_IS}(?:increases?|hikes?|raises?|raised|increased|boost)",
    ),
    WordRule(
        "delisting",
        MAJOR,
        "delisting notice",
        r"delist(?:s|ed|ing)?|de-list\w*|(?:continued )?listing (?:standards?|requirements?|rules?"
        r"|deficiency)|(?:Nasdaq|NYSE) (?:deficiency|non-?compliance|notice|notification)"
        r"|notice of (?:non-?compliance|deficiency)|minimum bid price|regain compliance",
    ),
    WordRule(
        "short_report",
        MAJOR,
        "short-seller report",
        rf"short[- ]seller{_NAME_CHAR}{{0,2}} (?:{_NAME_CHAR}+ ){{0,4}}?(?:reports?|attacks?"
        r"|targets?|targeted"
        r"|alleg\w+|accus\w+|claims?|says|calls|bets? against|discloses|takes aim)"
        r"|short (?:report|thesis|attack|position (?:in|on|against))"
        r"|(?:takes|discloses|reveals|announces|unveils) (?:a |new )?short position"
        rf"|report (?:by|from) (?:a )?(?:{_NAME_CHAR}+ ){{0,3}}?short[- ]seller",
    ),
    WordRule(
        "activist",
        MINOR,
        "activist stake",
        r"activist (?:investor|shareholder|hedge fund|fund|stake|campaign|pressure)|13D"
        r"|proxy (?:fight|contest|battle|war)|board seats?"
        r"|nominates? (?:[\w-]+ ){0,3}?directors?"
        r"|(?:takes?|discloses?|reports?|builds?|unveils?|reveals?) (?:an? )?"
        r"(?:[\d.]+ ?%|[\d.]+ percent|activist|large|sizable|new|significant) "
        r"(?:[\w-]+ ){0,2}?stake",
    ),
    WordRule(
        "dependency",
        MINOR,
        "new dependency",
        r"(?:largest|biggest|single|sole|only) customers?|customer concentration"
        r"|(?:sole|single|only) (?:supplier|source)|(?:sole|single)[- ]sourced?"
        r"|exclusive (?:supply |distribution |licen[sc]e |licen[sc]ing |manufacturing "
        r"|marketing )?(?:agreement|contract|deal|partnership|supplier|distributor)"
        r"|accounts? for (?:(?:about|around|roughly|nearly|approximately|over|almost"
        r"|more than) )?\d{1,3}(?:\.\d+)? ?(?:%|percent|per cent) of (?:(?:its|the|total|net"
        r"|annual|company's) )*(?:revenues?|sales)"
        r"|(?:depends?|dependent|relies|reliant|reliance|dependence) on (?:a |one |its )?"
        r"(?:single|sole|one|largest|biggest) (?:[\w-]+ )?(?:customer|supplier|client|vendor)",
    ),
    WordRule(
        "insider",
        NONE,
        "insider trade",
        r"insider (?:buying|selling|sales?|purchases?|transactions?|filings?|buys?|sells?)|Form 4"
        rf"|{_INSIDER} {_WHO}(?:sells?|sold|buys?|bought|purchases?|purchased|acquires?"
        rf"|acquired|disposes of|dumps?|unloads?) (?:(?:about|nearly|over|another) )?{_MONEY}"
        r"(?:company |common |his |her |their )?(?:shares|stock)",
    ),
)

# 8-K items (table 6.4). The label follows "8-K <item>: ". When a filing has two items of one
# tag and one severity the first listed here wins, so the graver one stands first (4.02).
ITEM_RULES: tuple[ItemRule, ...] = (
    ItemRule("1.01", "mna", MINOR, "material agreement"),
    ItemRule("1.01", "dependency", MINOR, "agreement that makes a dependency", needs_words=True),
    ItemRule("1.03", "debt", MAJOR, "bankruptcy or receivership"),
    ItemRule("2.01", "mna", MINOR, "acquisition or sale completed"),
    ItemRule("2.02", "earnings", NONE, "results out"),
    ItemRule("2.03", "debt", MINOR, "new debt"),
    ItemRule("2.04", "debt", MAJOR, "debt called in early"),
    ItemRule("3.01", "delisting", MAJOR, "delisting notice"),
    ItemRule("3.02", "dilution", MAJOR, "unregistered share sale"),
    ItemRule("4.02", "accounting", MAJOR, "financial statements can't be relied on"),
    ItemRule("4.01", "accounting", MAJOR, "auditor change"),
    ItemRule("5.02", "management", MINOR, "director or officer change"),
)

# Form types (table 6.4). 10-Q, 10-K, 20-F, 40-F, 6-K and a bare 8-K carry no tag by themselves.
# S-3D (a dividend reinvestment plan) is not an offering and is left out.
FORM_RULES: tuple[FormRule, ...] = (
    FormRule(r"NT 10-[KQ](?:/A)?", "accounting", MAJOR, "late filing"),
    FormRule(r"S-3(?:ASR|MEF)?(?:/A)?", "dilution", MAJOR, "shelf registration"),
    FormRule(r"424B\d", "dilution", MAJOR, "offering prospectus"),
    FormRule(r"(?:SC|SCHEDULE) 13D(?:/A)?", "activist", MINOR, "activist stake"),
    FormRule(r"4(?:/A)?", "insider", NONE, "insider trade"),
)

_ITEM_NUMBER = re.compile(r"(?<![\d.])(\d)\.(\d{1,2})(?![\d.])")


# ------------------------------------------------------------------------------- functions


@dataclass(frozen=True)
class _Evidence:
    tag: str
    severity: str
    label: str
    by: str
    ref: str = ""  # "8-K 5.02" or the form type
    in_title: bool = False


def tag_story(
    title: str, summary: str = "", form: str = "", items: Sequence[str] = ()
) -> list[TagHit]:
    """The tags of a story or a filing, in the order of ``TAGS``.

    ``form`` is the filing's form type ("8-K", "NT 10-K", "SC 13D/A", "4") and ``items`` its
    8-K item numbers ("5.02" or "Item 5.02"); both are empty for a news story.

    At most one hit per tag: the most severe evidence wins (major > minor > none), an 8-K item or
    form beats words at equal severity. When words win and the filing agrees, the label names
    it: "CFO leaves (8-K 5.02)". ``in_title`` is true when any of the tag's words are in the
    title, whichever evidence won.

    A news story (no form, no items) is read by its title (only words in the title
    open a check): when the title has the tag's words, the summary's words of that tag do not
    set the severity, so "X reaffirms outlook" over "a rival cut its forecast" is no guidance
    cut. A filing's text is the filer's own: all its words count.
    """
    worded = list(_word_evidence(title, summary))
    filed = [*_item_evidence(items, {e.tag for e in worded}), *_form_evidence(form)]
    filing = bool(form_type(form) or item_numbers(items))
    hits = (_hit(tag, worded, filed, filing=filing) for tag in TAGS)
    return [hit for hit in hits if hit is not None]


def opens_check(hit: TagHit, *, kind: str, origin: str, source_tags: Sequence[str] = ()) -> bool:
    """Whether this tag of a story opens a thesis check on the company.

    Only a major or minor hit of a story that is "about" the company can, and then only with the
    tag's words in the title or when the story is the company's EDGAR filing (``origin ==
    "filing"``: pass it for the company's own filing only). A mention never does, and neither
    does a story the spider tagged ``social`` or ``insider``.
    """
    if hit.severity == NONE or kind != "about" or not NEVER_OPEN.isdisjoint(source_tags):
        return False
    return origin == "filing" or hit.in_title


def thesis_break_items(items: Sequence[str]) -> tuple[str, ...]:
    """The 8-K items that are a hard thesis break (TB1): 1.03 (bankruptcy) and 4.02 (financial
    statements can't be relied on)."""
    given = item_numbers(items)
    return tuple(item for item in THESIS_BREAK_ITEMS if item in given)


def item_numbers(items: Sequence[str]) -> tuple[str, ...]:
    """8-K item numbers in one form: "Item 5.02", " 5.02" and "5.2" are all "5.02"."""
    found = (_ITEM_NUMBER.search(item) for item in items)
    return tuple(f"{m.group(1)}.{m.group(2):0>2}" for m in found if m)


def form_type(form: str) -> str:
    """A form type in one form: upper case, single spaces, no "Form" in front."""
    return " ".join(form.upper().split()).removeprefix("FORM ")


def _word_evidence(title: str, summary: str) -> Iterator[_Evidence]:
    for rule in WORD_RULES:
        in_title = rule.regex.search(title) is not None
        if in_title or rule.regex.search(summary):
            yield _Evidence(rule.tag, rule.severity, rule.label, WORDS, in_title=in_title)


def _item_evidence(items: Sequence[str], worded: set[str]) -> Iterator[_Evidence]:
    given = item_numbers(items)
    for rule in ITEM_RULES:
        if rule.item in given and (rule.tag in worded or not rule.needs_words):
            ref = f"8-K {rule.item}"
            yield _Evidence(rule.tag, rule.severity, f"{ref}: {rule.label}", ITEM, ref)


def _form_evidence(form: str) -> Iterator[_Evidence]:
    filed = form_type(form)
    for rule in FORM_RULES:
        if rule.regex.fullmatch(filed):
            ref = f"Form {filed}" if filed[0].isdigit() else filed
            yield _Evidence(rule.tag, rule.severity, f"{ref}: {rule.label}", FORM, ref)


def _hit(
    tag: str, worded: Sequence[_Evidence], filed: Sequence[_Evidence], *, filing: bool
) -> TagHit | None:
    """The one hit of a tag from its evidence, or ``None`` without any. In a news story with
    the tag's words in its title, only the title's words count."""
    words = [e for e in worded if e.tag == tag]
    papers = [e for e in filed if e.tag == tag]
    if not words and not papers:
        return None
    in_title = any(e.in_title for e in words)
    counted = words if filing or not in_title else [e for e in words if e.in_title]
    best = min([*papers, *counted], key=lambda e: SEVERITIES.index(e.severity))  # first wins
    label = f"{best.label} ({papers[0].ref})" if best.by == WORDS and papers else best.label
    return TagHit(tag, best.severity, label, in_title, best.by)
