"""An exercise from typed words, forgiving typos (pure).

``/how sqaut``, ``how bench``, ``pritupimai``, ``pullups``, ``lat puldown``: the member should
not have to spell a name. No model, no network, no clock: the same text always gives the same
answer.

The names of an exercise are the alias table's (``bot/aliases.py``: the English and Lithuanian
names, the id, the short gym words, the words that name several) plus its full names, which
the table leaves out when they are long or hold a digit. Text and names meet in the table's
normal form (lowercase, accents folded, hyphens and brackets to spaces, a plural ``s`` dropped)
with every other sign made a space.

:func:`search` answers in this order, and stops at the first that says something:

1. the whole text is a name: one exercise is ``pick``, a word that names several is ``options``;
2. the text without its spaces is a name without its spaces (``pullup``, ``benchpress``);
3. the same words in another order (``squat goblet``);
4. the nearest names by :func:`ranked`. One exercise is taken by itself only when it scores at
   least :data:`PICK`, the text has :data:`MIN_PICK` letters, every word of it is near a word we
   know (an unknown word means we may not have what was asked for) and the next exercise is more
   than :data:`MARGIN` behind (a gap of exactly the margin is a tie, whatever the last bit of the
   floats says). Anything closer is never guessed: up to :data:`MAX_OPTIONS` are offered ("Did
   you mean").

Nothing near :data:`SUGGEST`: ``none``, and the caller shows the picker.

A word may be off by one letter from 4 letters on and by two from 8 (a swapped pair counts as
one); shorter words must be right, so ``dl`` never becomes ``rdl``. The start of a word counts
(``pritup``, ``pull`` for pulldown), and so does a word with an ending (``squatting``).
"""

from dataclasses import dataclass
from functools import lru_cache

from homehub_fitness.bot.aliases import AliasTable, implicit_names, normal
from homehub_fitness.catalog.model import Catalog

MAX_OPTIONS = 4  # "Did you mean" buttons
MAX_WORDS = 8  # words of a query that are read
MAX_CHARS = 80  # letters of a query that are read
PICK = 0.75  # the least score an exercise is taken at by itself
MARGIN = 0.05  # and how far the next one must be behind (the tie margin): more than this
TIE = 1e-9  # scores are sums of fractions: 0.8 - 0.75 and 0.85 - 0.8 differ in the last bit
SUGGEST = 0.5  # the least score that is offered
NEAR = 0.25  # an option is at most this far behind the best
FULL = 0.8  # the share of a score that is the text being explained; the rest: the name covered
MIN_PICK = 4  # letters a text needs before a near miss is taken by itself
PREFIX_LEAST, PREFIX_MOST = 0.7, 0.95  # the start of a word (3 letters or more), by its share
ENDING = 0.85  # a word with up to 3 letters more than the name's ("squatting")
# Words around the name that say nothing about it ("how to do a squat properly").
FILLER = frozenset(
    {"how", "to", "do", "i", "a", "an", "the", "my", "you", "me", "can", "should", "is", "are"}
    | {"of", "for", "with", "please", "pls", "properly", "correctly", "right", "form"}
    | {"technique", "exercise", "show", "kaip", "daryti", "atlikti"}
)


@dataclass(frozen=True)
class Name:
    text: str  # normal form, words separated by one space
    words: tuple[str, ...]
    joined: str  # the text without its spaces
    ids: tuple[str, ...]  # the exercises it names, by catalog rank


@dataclass(frozen=True)
class Index:
    names: tuple[Name, ...]
    by_text: dict[str, Name]
    by_joined: dict[str, tuple[str, ...]]
    by_words: dict[tuple[str, ...], tuple[str, ...]]  # sorted words -> ids
    vocabulary: frozenset[str]
    with_word: dict[str, tuple[int, ...]]  # a word -> the places in ``names`` that hold it
    of_length: dict[int, tuple[int, ...]]  # letters of ``joined`` -> places in ``names``
    order: dict[str, int]  # exercise id -> place by (rank, catalog order)


@dataclass(frozen=True)
class Result:
    """``pick``: the one exercise; else ``options`` (may be empty: nothing near). ``exact``: the
    text was a name as typed (stages 1 to 3), not a near miss."""

    pick: str | None = None
    options: tuple[str, ...] = ()
    exact: bool = False

    @property
    def ids(self) -> tuple[str, ...]:
        return (self.pick,) if self.pick is not None else self.options


NONE = Result()


def clean(text: str) -> str:
    """The form names and text are compared in: the alias table's normal form, every other
    sign a space. Apply it to raw text only (the normal form is not idempotent)."""
    return _signs(normal(text[:MAX_CHARS]))


def _signs(normal_text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in normal_text).split())


def _order(catalog: Catalog) -> dict[str, int]:
    live = [x for x in catalog.exercises.values() if not x.retired]
    ranked = sorted(enumerate(live), key=lambda nx: (nx[1].rank, nx[0]))
    return {x.id: place for place, (_, x) in enumerate(ranked)}


def build(catalog: Catalog, table: AliasTable) -> Index:
    """Every name of every exercise that is not retired."""
    order = _order(catalog)
    claims: dict[str, list[str]] = {}  # a name -> its exercises, in the order they are offered

    def claim(key: str, ids: tuple[str, ...]) -> None:
        have = claims.setdefault(key, [])
        have.extend(i for i in ids if i in order and i not in have)

    for key, ids in table.ambiguous.items():  # the table's own order: rank, then the file's
        claim(_signs(key), ids)
    for key, xid in table.unique.items():
        claim(_signs(key), (xid,))
    for x in catalog.exercises.values():
        if x.retired:
            continue
        for raw in implicit_names(x):
            key = clean(raw)
            if key and key not in claims:  # a long name, or one with a digit
                claim(key, (x.id,))
    names = []
    for text in sorted(claims):
        if text and claims[text]:
            words = tuple(text.split())
            names.append(Name(text, words, "".join(words), tuple(claims[text])))
    by_joined: dict[str, set[str]] = {}
    by_words: dict[tuple[str, ...], set[str]] = {}
    with_word: dict[str, list[int]] = {}
    of_length: dict[int, list[int]] = {}
    for place, n in enumerate(names):
        by_joined.setdefault(n.joined, set()).update(n.ids)
        by_words.setdefault(tuple(sorted(n.words)), set()).update(n.ids)
        of_length.setdefault(len(n.joined), []).append(place)
        for w in dict.fromkeys(n.words):
            with_word.setdefault(w, []).append(place)

    def by_rank(ids: set[str]) -> tuple[str, ...]:
        return tuple(sorted(ids, key=order.__getitem__))

    return Index(
        names=tuple(names),
        by_text={n.text: n for n in names},
        by_joined={k: by_rank(v) for k, v in by_joined.items()},
        by_words={k: by_rank(v) for k, v in by_words.items()},
        vocabulary=frozenset(with_word),
        with_word={k: tuple(v) for k, v in with_word.items()},
        of_length={k: tuple(v) for k, v in of_length.items()},
        order=order,
    )


_INDEXES: dict[tuple[int, int], Index] = {}


def index_for(catalog: Catalog, table: AliasTable) -> Index:
    """The index of this catalog and table, built once per process."""
    key = (id(catalog), id(table))
    if key not in _INDEXES:
        _INDEXES[key] = build(catalog, table)
    return _INDEXES[key]


# --- how near two words are -----------------------------------------------------------------


def allowed(length: int) -> int:
    """Letters a word of this length may be off by."""
    if length < 4:
        return 0
    return 1 if length < 8 else 2


def distance(a: str, b: str, limit: int) -> int:
    """Edits between two words (insert, delete, replace, swap two neighbours), or
    ``limit + 1`` when it is more than ``limit``."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        new = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            best = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + cost)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                best = min(best, before[j - 2] + 1)
            new[j] = best
        if min(new) > limit:
            return limit + 1
        before, row = row, new
    return row[-1] if row[-1] <= limit else limit + 1


@lru_cache(maxsize=65536)
def letters(word: str) -> int:
    """Which letters a word holds, as bits. One edit changes at most two of them, so two words
    whose letters differ in more than twice the allowed edits are told apart without counting
    (most pairs: the search stays fast in the bot's one loop)."""
    bits = 0
    for ch in word:
        o = ord(ch)
        bits |= 1 << (o - 97 if 97 <= o <= 122 else 26 + o % 6)
    return bits


def _near_enough(a: str, b: str, limit: int) -> float:
    """1 minus the share of letters that differ, or 0 when more than ``limit`` do."""
    if limit == 0 or abs(len(a) - len(b)) > limit:
        return 0.0
    if (letters(a) ^ letters(b)).bit_count() > 2 * limit:
        return 0.0
    d = distance(a, b, limit)
    return 1.0 - d / max(len(a), len(b)) if d <= limit else 0.0


@lru_cache(maxsize=65536)
def word_score(typed: str, word: str) -> float:
    """How well a typed word stands for a name's word: 1 the same, 0 not at all."""
    if typed == word:
        return 1.0
    if len(typed) >= 3 and word.startswith(typed):  # the start of a word: more typed, more sure
        return PREFIX_LEAST + (PREFIX_MOST - PREFIX_LEAST) * len(typed) / len(word)
    if len(word) >= 4 and typed.startswith(word) and len(typed) - len(word) <= 3:
        return ENDING
    return _near_enough(typed, word, allowed(max(len(typed), len(word))))


def _whole_limit(length: int) -> int:
    return allowed(length) + (1 if length >= 14 else 0)


def _whole(typed: str, joined: str) -> float:
    """The text and a name as single words (a missing space, a typo across words)."""
    return _near_enough(typed, joined, _whole_limit(max(len(typed), len(joined))))


def _words(typed: tuple[str, ...], name: tuple[str, ...]) -> float:
    """Typed words placed on a name's words, each name word taken once, best pairs first."""
    pairs = sorted(
        ((word_score(t, w), -i, -j) for i, t in enumerate(typed) for j, w in enumerate(name)),
        reverse=True,
    )
    used_t: set[int] = set()
    used_w: set[int] = set()
    total = 0.0
    for s, i, j in pairs:
        if s <= 0.0:
            break
        if i in used_t or j in used_w:
            continue
        used_t.add(i)
        used_w.add(j)
        total += s
    if not total:
        return 0.0
    explained, covered = total / len(typed), total / len(name)
    return explained * (FULL + (1.0 - FULL) * covered)


def query_words(text: str) -> tuple[str, ...]:
    """The words of a text that may name an exercise: cleaned, filler words left out (unless
    nothing else is there)."""
    words = tuple(clean(text).split())[:MAX_WORDS]
    kept = tuple(w for w in words if w not in FILLER)
    return kept or words


@dataclass(frozen=True)
class Scored:
    score: float
    exercise_id: str
    whole: bool  # the text as one word was the best reading (its spaces do not matter)


def _near(index: Index, word: str) -> tuple[str, ...]:
    """The words of the names that a typed word may stand for."""
    return tuple(w for w in index.vocabulary if word_score(word, w) > 0.0)


def unknown_words(index: Index, text: str) -> tuple[str, ...]:
    """Typed words that are near no word of any name: we may not have what was asked for."""
    return tuple(w for w in query_words(text) if not _near(index, w))


def ranked(index: Index, text: str) -> list[Scored]:
    """Every exercise with a score above 0 for this text, best first (ties: catalog rank). A
    typed word that is near no word of any name is left out of the word-by-word reading."""
    words = query_words(text)
    if not words:
        return []
    near = {w: _near(index, w) for w in dict.fromkeys(words)}
    known = tuple(w for w in words if near[w])
    joined = "".join(words)
    # Only names that share a near word, or are about as long as the whole text, can score.
    places = {p for w in known for v in near[w] for p in index.with_word[v]}
    reach = _whole_limit(len(joined) + 3)
    for length in range(len(joined) - reach, len(joined) + reach + 1):
        places.update(index.of_length.get(length, ()))
    best: dict[str, tuple[float, bool]] = {}
    for place in sorted(places):
        n = index.names[place]
        by_word = _words(known, n.words) if known else 0.0
        whole = _whole(joined, n.joined)
        s = max(by_word, whole)
        if s <= 0.0:
            continue
        for xid in n.ids:
            if s > best.get(xid, (0.0, False))[0]:
                best[xid] = (s, whole >= by_word)
    out = [Scored(s, xid, whole) for xid, (s, whole) in best.items()]
    return sorted(out, key=lambda r: (-r.score, index.order[r.exercise_id]))


def scores(index: Index, text: str) -> list[tuple[float, str]]:
    """:func:`ranked` as (score, exercise id) pairs."""
    return [(r.score, r.exercise_id) for r in ranked(index, text)]


def _exact(ids: tuple[str, ...]) -> Result:
    if len(ids) == 1:
        return Result(pick=ids[0], exact=True)
    return Result(options=ids[:MAX_OPTIONS], exact=True)


def search(index: Index, text: str) -> Result:
    """The exercise a text names, the few it may name, or nothing (see the module text)."""
    whole = clean(text)
    words = query_words(text)
    if not words:
        return NONE
    for candidate in dict.fromkeys((whole, " ".join(words))):  # as typed, then without filler
        hit = index.by_text.get(candidate)
        if hit is not None:
            return _exact(hit.ids)
    joined = "".join(words)
    if len(joined) < 2:
        return NONE
    if joined in index.by_joined:
        return _exact(index.by_joined[joined])
    same = index.by_words.get(tuple(sorted(words)))
    if same is not None:
        return _exact(same)
    found = ranked(index, text)
    if not found or found[0].score < SUGGEST:
        return NONE
    top = found[0]
    behind = found[1].score if len(found) > 1 else 0.0
    clear = top.score - behind > MARGIN + TIE  # a gap of exactly the margin is a tie
    sure = top.score >= PICK - TIE and clear and len(joined) >= MIN_PICK
    if sure and (top.whole or not unknown_words(index, text)):
        return Result(pick=top.exercise_id)
    near = [r.exercise_id for r in found if r.score >= SUGGEST and top.score - r.score <= NEAR]
    return Result(options=tuple(near[:MAX_OPTIONS]))
