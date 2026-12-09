"""Which tracked company a story is about: a relevance of 0 to 100 from the title and
the summary, by the evidence table below.

Pure and deterministic: a story and the tracked companies in, links out. No LLM, no network, no
clock. The points are a fixed table; the word lists are data in
:mod:`homehub_trading.contrarian.words`.

How the table is read (where it leaves room):

- **Rows add up, each at most once.** Two aliases in a title are one "alias in the title". A
  ticker counts once, as its strongest form: a ``$TICKER`` is not also a bare ticker.
- **Words.** Names, aliases and negative keywords match whole words, in any letter case, and
  punctuation between words does not matter ("Coca-Cola" = "coca cola", "Macy's" = "macy s").
  Tickers match in upper case only, and ``BRK.B`` = ``BRK-B``.
- **Former names** count like the core name. They are given as EDGAR has them and cleaned here
  by :func:`core_form`; ``Tracked.core_name`` is taken as given.
- **Ambiguous name.** The penalty applies when every name found in the story (core name, former
  name or alias) is one everyday word from ``AMBIGUOUS_NAMES``, unless such a name shares a text
  with a finance word. "Nearby" is: in the same text, the title or the summary. A finance word in
  the summary does not vouch for a name in the title.
- **Own filing.** A company's own EDGAR filing is 100, whatever else the text says, and a roundup
  never caps it. It still counts as one of the companies of a roundup.
- **Roundup.** Four or more companies linked (40 or more) by one story: every link but an own
  filing is capped at 40, so it is a mention at most, and carries the evidence ``roundup``.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from homehub_trading.contrarian.words import AMBIGUOUS_NAMES, COMMON_WORD_TICKERS, FINANCE_WORDS

ABOUT, MENTION = 60, 40
FILING = 100  # an own filing: fixed, not a sum
ROUNDUP_COMPANIES = 4
ROUNDUP_CAP = 40
BARE_TICKER_LETTERS = 3  # a shorter ticker counts only as $TICKER or (NYSE: TICKER)

# The points table, in its order: evidence name -> points. ``matched_by`` uses these names.
POINTS: Mapping[str, int] = {
    "ticker_tag": 70,  # $TICKER, (NYSE: TICKER), (NASDAQ: TICKER)
    "core_name_title": 60,
    "alias_title": 50,
    "core_name_summary": 40,  # in the summary only
    "alias_summary": 30,  # in the summary only
    "query": 25,  # the source's query named this company
    "ticker_word": 30,  # the bare ticker: 3+ letters and not a common word
    "ambiguous_name": -40,
    "negative_keyword": -30,
}
OWN_FILING = "own_filing"
ROUNDUP = "roundup"

# The legal forms universe.core_name drops (a test keeps the two in step).
LEGAL_FORMS = frozenset(
    {
        *("incorporated", "inc", "corporation", "corp", "company", "co", "limited", "ltd"),
        *("plc", "holdings", "holding", "group", "sa", "nv", "ag", "se", "lp", "llc"),
    }
)

_AMBIGUOUS = frozenset(AMBIGUOUS_NAMES)
_COMMON_TICKERS = frozenset(COMMON_WORD_TICKERS)
_FINANCE = frozenset(FINANCE_WORDS)

_WORD = re.compile(r"[^\W_]+(?:&[^\W_]+)*|&")  # "AT&T" is one word, "Johnson & Johnson" three
_STATE_TAG = re.compile(r"\s*[/\\][A-Za-z]{2,3}[/\\]?\s*$")  # EDGAR's "/DE/" after a name
_DOT_COM = re.compile(r"(?<=\w)\.com\b", re.IGNORECASE)  # "Amazon.com, Inc." is "Amazon"
_NAME_PUNCTUATION = re.compile(r"[^\w\s&-]|_")
_TICKER = r"[A-Z][A-Z0-9]*(?:[.-][A-Z]{1,2})?"
_END = r"(?![A-Za-z0-9])"
_TIER = r"(?: ?(?:American|Arca|MKT|GS|GM|CM|Global Select|Global Market|Capital Market))?"
_TAGGED = re.compile(
    rf"\$({_TICKER}){_END}"
    rf"|(?i:\b(?:NYSE|NASDAQ){_TIER}):\s?({_TICKER}){_END}"  # "(NYSE: X)", "(NasdaqGS:X)"
)
_BARE = re.compile(rf"(?<![\w$])({_TICKER}){_END}")


@dataclass(frozen=True)
class Tracked:
    """A tracked company as the matcher sees it."""

    id: int
    symbol: str
    name: str  # legal name
    core_name: str  # legal name without Inc, Corp ... (universe.core_name made it)
    former_names: tuple[str, ...] = ()  # as EDGAR lists them
    aliases: tuple[str, ...] = ()  # brand names the owner added
    negative_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class Story:
    """A story as the matcher sees it. ``origin`` is carried for the caller; the matcher reads
    ``filing_of`` and ``asked``."""

    title: str
    summary: str = ""
    origin: str = "feed"  # feed | filing | gdelt | provider
    filing_of: int | None = None  # the company id whose own EDGAR filing this is
    asked: frozenset[int] = frozenset()  # company ids the source's query named


@dataclass(frozen=True)
class Match:
    """A link between a story and a company."""

    company_id: int
    relevance: int  # 0..100
    kind: str  # "about" (>= 60) or "mention" (40..59)
    matched_by: tuple[str, ...]  # evidence names, e.g. ("core_name_title", "query")


@dataclass(frozen=True)
class _Text:
    """A story read once: its words, its tickers and where a finance word stands."""

    title: str  # folded: " lower case words with one space between "
    summary: str
    tagged: frozenset[str]  # $TICKER and (NYSE: TICKER), in the SEC's form
    bare: frozenset[str]  # upper-case words that could be a ticker
    finance_in_title: bool
    finance_in_summary: bool


def core_form(name: str) -> str:
    """A legal name without its legal form: "NORTHWIND TOOLS INC /DE/" -> "NORTHWIND TOOLS".

    Only legal forms at the end go ("Group 1 Motors Inc" keeps its "Group"), and a ".com" on a
    word ("Amazon.com, Inc." -> "Amazon"). A name made of legal forms only is returned whole,
    so the answer is never empty for a real name.
    """
    words = _NAME_PUNCTUATION.sub(" ", _DOT_COM.sub("", _STATE_TAG.sub("", name))).split()
    kept = list(words)
    while kept and kept[-1].casefold() in LEGAL_FORMS:
        kept.pop()
    return " ".join(kept or words).strip(" &-")


def kind_of(relevance: int) -> str:
    """The kind of a link: "about" from 60, "mention" from 40, "" (no link) under 40."""
    if relevance >= ABOUT:
        return "about"
    return "mention" if relevance >= MENTION else ""


def relevance(story: Story, company: Tracked) -> tuple[int, tuple[str, ...]]:
    """How much ``story`` is about ``company``, 0 to 100, and the evidence, in table order.

    This is the company's own score: the roundup cap needs the other companies and is applied by
    :func:`match`.
    """
    return _score(_read(story), story, company)


def match(story: Story, companies: Sequence[Tracked]) -> list[Match]:
    """The links of a story (relevance 40 or more), by company id, after the roundup cap."""
    text = _read(story)
    scored = sorted((c.id, *_score(text, story, c)) for c in companies)
    links = [(company_id, score, by) for company_id, score, by in scored if score >= MENTION]
    roundup = len(links) >= ROUNDUP_COMPANIES
    return [
        _link(company_id, score, by, capped=roundup and by != (OWN_FILING,))
        for company_id, score, by in links
    ]


def _link(company_id: int, score: int, by: tuple[str, ...], *, capped: bool) -> Match:
    if capped:
        score, by = min(score, ROUNDUP_CAP), (*by, ROUNDUP)
    return Match(company_id, score, kind_of(score), by)


def _score(text: _Text, story: Story, company: Tracked) -> tuple[int, tuple[str, ...]]:
    if story.filing_of == company.id:
        return FILING, (OWN_FILING,)
    found = _evidence(text, story, company)
    by = tuple(row for row in POINTS if row in found)
    return max(0, min(100, sum(POINTS[row] for row in by))), by


def _evidence(text: _Text, story: Story, company: Tracked) -> set[str]:
    """The rows of the table that hold for one company."""
    names = _phrases([company.core_name or core_form(company.name)])
    names |= _phrases(core_form(former) for former in company.former_names)
    aliases = _phrases(company.aliases)
    found = _ticker_rows(text, company.symbol)
    found |= _name_rows(text, names, "core_name") | _name_rows(text, aliases, "alias")
    if company.id in story.asked:
        found.add("query")
    if _ambiguous_only(text, names | aliases):
        found.add("ambiguous_name")
    if any(_in(text.title, p) or _in(text.summary, p) for p in _phrases(company.negative_keywords)):
        found.add("negative_keyword")
    return found


def _ticker_rows(text: _Text, symbol: str) -> set[str]:
    """The ticker's row: tagged beats bare, and a ticker counts once."""
    ticker = _sec_form(symbol.strip())
    if ticker and ticker in text.tagged:
        return {"ticker_tag"}
    if ticker in text.bare and counts_bare(ticker):
        return {"ticker_word"}
    return set()


def counts_bare(ticker: str) -> bool:
    """A bare ticker counts only with 3+ letters and when it is not a common word."""
    letters = sum(1 for char in ticker if char.isalpha())
    return letters >= BARE_TICKER_LETTERS and ticker not in _COMMON_TICKERS


def _name_rows(text: _Text, phrases: Iterable[str], row: str) -> set[str]:
    """``{row}_title`` when a phrase is in the title, else ``{row}_summary`` when one is in the
    summary ("in the summary only")."""
    phrases = tuple(phrases)
    if any(_in(text.title, p) for p in phrases):
        return {f"{row}_title"}
    return {f"{row}_summary"} if any(_in(text.summary, p) for p in phrases) else set()


def _ambiguous_only(text: _Text, phrases: Iterable[str]) -> bool:
    """Every name the story has is one everyday word, and none stands with a finance word."""
    seen = [(p, _in(text.title, p), _in(text.summary, p)) for p in phrases]
    seen = [(p, in_title, in_summary) for p, in_title, in_summary in seen if in_title or in_summary]
    if not seen or any(p not in _AMBIGUOUS for p, _, _ in seen):
        return False
    return not any(
        (in_title and text.finance_in_title) or (in_summary and text.finance_in_summary)
        for _, in_title, in_summary in seen
    )


def _read(story: Story) -> _Text:
    both = f"{story.title}\n{story.summary}"
    tagged = {a or b for a, b in _TAGGED.findall(both)}
    return _Text(
        title=_fold(story.title),
        summary=_fold(story.summary),
        tagged=frozenset(map(_sec_form, tagged)),
        bare=frozenset(map(_sec_form, _BARE.findall(both))),
        finance_in_title=_has_finance(story.title),
        finance_in_summary=_has_finance(story.summary),
    )


def _words(text: str) -> list[str]:
    return [word.casefold() for word in _WORD.findall(text)]


def _fold(text: str) -> str:
    """The text as lower-case words with one space between and around them, so that a phrase is
    in it exactly when its words stand there as whole words, in a row."""
    return f" {' '.join(_words(text))} "


def _phrases(names: Iterable[str]) -> set[str]:
    """Names as folded phrases, without the empty ones."""
    return {" ".join(_words(name)) for name in names} - {""}


def _in(folded: str, phrase: str) -> bool:
    return f" {phrase} " in folded


def _has_finance(text: str) -> bool:
    return not _FINANCE.isdisjoint(_words(text))


def _sec_form(ticker: str) -> str:
    """The SEC's ticker form: a dash before the share class (``BRK-B``)."""
    return ticker.replace(".", "-")
