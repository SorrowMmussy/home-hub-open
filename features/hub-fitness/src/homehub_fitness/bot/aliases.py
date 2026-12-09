"""Exercise words to catalog ids.

The table has three sources:

- implicit aliases of every exercise that is not retired: ``name_en``, ``name_en`` without its
  bracket part, the id with spaces, ``name_lt`` and ``name_lt`` without its bracket part;
- explicit aliases in ``data/aliases.json``: short English and Lithuanian gym words;
- ``ambiguous`` words that name several exercises (``press``): the grammar asks.

Table and input meet in one normal form (:func:`normal`). An alias that names two exercises
outside ``ambiguous`` is a problem (``AliasTable.problems``, refused by :func:`load_aliases`);
:func:`build` then treats it as ambiguous, so the grammar asks instead of guessing.
"""

import json
import unicodedata
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog, Exercise

ALIASES_FILE = Path(__file__).parent / "data" / "aliases.json"
VERSION = 1
MAX_WORDS = 5  # longest alias the grammar tries ("longest match first, up to 5 words")
MAX_OPTIONS = 3  # an ambiguous word offers at most this many exercises, by catalog rank
TOP_KEYS = frozenset({"version", "note", "aliases", "ambiguous"})
# Line keywords of the grammar (normal form). No alias may be one of them.
JOURNAL_WORDS = ("journal", "j", "#journal", "dienoraštis", "dienorastis")
WEIGHT_WORDS = ("weight", "bw", "svoris", "sveriu")

# Hyphens, dashes, underscores, slashes and brackets separate words; quotes, apostrophes and
# the degree sign vanish ("Farmer's" -> "farmers", "„hack“" -> "hack", "45°" -> "45").
# Escapes for the look-alikes: hyphen, non-breaking hyphen, figure dash, en and em dash, bar.
_SPACE = dict.fromkeys(map(ord, "-\u2010\u2011\u2012\u2013\u2014\u2015_/\\()[]{}"), " ")
_DROP = dict.fromkeys(map(ord, "'\u2019\u2018`\u00b4\"“”„«»\u2039\u203a°"), None)
_TRANSLATE = {**_SPACE, **_DROP}


class AliasError(ValueError):
    """``aliases.json`` has problems. ``problems`` lists every one."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__(f"{len(problems)} alias problem(s): " + "; ".join(problems[:10]))
        self.problems = problems


@lru_cache(maxsize=8192)
def _normal_token(token: str) -> str:
    text = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", token).lower())
    text = "".join(c for c in text if not unicodedata.combining(c)).translate(_TRANSLATE)
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in text.split())


def normal(text: str) -> str:
    """The form aliases and input are compared in.

    NFKC, lowercase, Lithuanian letters folded (ą→a … ž→z, any accent goes), hyphens and
    underscores to spaces, one trailing ``s`` dropped from words longer than 3 letters
    ("Pull-ups" -> "pull ups", "dips" -> "dip", "abs" stays). Word by word, so the grammar can
    normalise a message's tokens once and join prefixes. Not idempotent ("press" -> "pres"):
    apply it once, to raw text only.
    """
    return " ".join(w for w in map(_normal_token, text.split()) if w)


RESERVED = frozenset(normal(w) for w in JOURNAL_WORDS + WEIGHT_WORDS)


def alias_problem(key: str) -> str | None:
    """Why a normal-form alias cannot be used, or None. Words need a letter and no digit, so an
    alias never swallows the numbers of a log line."""
    words = key.split()
    if not words:
        return "is empty"
    if len(words) > MAX_WORDS:
        return f"has more than {MAX_WORDS} words"
    if any(not any(c.isalpha() for c in w) or any("0" <= c <= "9" for c in w) for w in words):
        return "has a word without letters or with a digit"
    if key in RESERVED:
        return "is a journal or weight keyword"
    return None


@dataclass(frozen=True)
class ExerciseInfo:
    """What the grammar needs to know about one exercise."""

    id: str
    name_en: str
    name_lt: str
    measure: str  # reps | seconds
    load: str  # external | bodyweight | assisted
    rank: int


@dataclass(frozen=True, eq=False)
class AliasTable:
    version: int
    exercises: Mapping[str, ExerciseInfo]  # every exercise that is not retired
    unique: Mapping[str, str]  # normal alias -> exercise id
    ambiguous: Mapping[str, tuple[str, ...]]  # normal alias -> ids, by catalog rank
    explicit: Mapping[str, tuple[str, ...]]  # exercise id -> its explicit aliases (normal form)
    problems: tuple[str, ...] = ()

    def lookup(self, key: str) -> tuple[str, ...]:
        """Exercise ids a normal-form alias names: none, one, or several (ask)."""
        hit = self.unique.get(key)
        if hit is not None:
            return (hit,)
        return self.ambiguous.get(key, ())


def _strip_brackets(name: str) -> str:
    head, _, _ = name.partition("(")
    return head


def implicit_names(x: Exercise) -> tuple[str, ...]:
    return (
        x.name_en,
        _strip_brackets(x.name_en),
        x.id.replace("-", " "),
        x.name_lt,
        _strip_brackets(x.name_lt),
    )


def build(catalog: Catalog, raw: Mapping[str, Any]) -> AliasTable:
    """The table from the catalog and the parsed ``aliases.json``; problems are collected."""
    problems: list[str] = []
    if raw.get("version") != VERSION:
        problems.append(f"version must be {VERSION}")
    problems.extend(f"unknown key {k!r}" for k in sorted(set(raw) - TOP_KEYS))
    live = [x for x in catalog.exercises.values() if not x.retired]
    infos = {
        x.id: ExerciseInfo(x.id, x.name_en, x.name_lt, x.measure, x.load, x.rank) for x in live
    }

    claims: defaultdict[str, set[str]] = defaultdict(set)
    id_keys: dict[str, str] = {}
    for x in live:
        id_key = normal(x.id.replace("-", " "))
        if why := alias_problem(id_key):
            problems.append(f"exercise {x.id}: its id {why}")
        id_keys[id_key] = x.id
        for name in implicit_names(x):
            key = normal(name)
            if alias_problem(key) is None:
                claims[key].add(x.id)

    explicit: defaultdict[str, list[str]] = defaultdict(list)
    named: defaultdict[str, set[str]] = defaultdict(set)
    entries = raw.get("aliases", {})
    if not isinstance(entries, Mapping):
        problems.append("aliases must be an object")
        entries = {}
    for xid, words in entries.items():
        where = f"aliases.{xid}"
        if xid not in catalog.exercises:
            problems.append(f"{where}: unknown exercise")
            continue
        if catalog.exercises[xid].retired:
            problems.append(f"{where}: exercise is retired")
            continue
        if not isinstance(words, list) or not words:
            problems.append(f"{where}: must be a non-empty list")
            continue
        for word in words:
            key = normal(word) if isinstance(word, str) else ""
            if why := alias_problem(key):
                problems.append(f"{where}: {word!r} {why}")
            elif key in explicit[xid]:
                problems.append(f"{where}: {word!r} is listed twice")
            else:
                explicit[xid].append(key)
                named[key].add(xid)

    order = {x.id: (x.rank, n) for n, x in enumerate(live)}
    ambiguous: dict[str, tuple[str, ...]] = {}
    groups = raw.get("ambiguous", {})
    if not isinstance(groups, Mapping):
        problems.append("ambiguous must be an object")
        groups = {}
    for word, ids in groups.items():
        where = f"ambiguous.{word}"
        key = normal(word)
        if why := alias_problem(key):
            problems.append(f"{where}: {why}")
            continue
        if not isinstance(ids, list) or len(ids) < 2 or len(set(ids)) != len(ids):
            problems.append(f"{where}: needs a list of at least 2 different exercises")
            continue
        bad = [i for i in ids if i not in infos]
        if bad:
            problems.append(f"{where}: unknown or retired exercise {', '.join(map(str, bad))}")
            continue
        if key in named:
            problems.append(f"{where}: also an explicit alias of {', '.join(sorted(named[key]))}")
        if key in id_keys:
            problems.append(f"{where}: is the id of {id_keys[key]}")
        if key in ambiguous:
            problems.append(f"{where}: listed twice")
        # Rank first; the file's order breaks ties (bench press before overhead press).
        pos = {xid: n for n, xid in enumerate(ids)}
        ambiguous[key] = tuple(sorted(ids, key=lambda i: (infos[i].rank, pos[i])))

    unique: dict[str, str] = {}
    for key in sorted(claims.keys() | named.keys()):
        if key in ambiguous:
            continue
        ids = claims.get(key, set()) | named.get(key, set())
        if len(ids) == 1:
            unique[key] = next(iter(ids))
        else:
            problems.append(
                f"{key!r} names several exercises ({', '.join(sorted(ids))}): "
                "list it under ambiguous"
            )
            ambiguous[key] = tuple(sorted(ids, key=lambda i: order[i]))
    return AliasTable(
        version=VERSION,
        exercises=infos,
        unique=unique,
        ambiguous=ambiguous,
        explicit={xid: tuple(keys) for xid, keys in explicit.items()},
        problems=tuple(problems),
    )


def read_raw(path: Path | None = None) -> dict[str, Any]:
    raw: dict[str, Any] = json.loads((path or ALIASES_FILE).read_text(encoding="utf-8"))
    return raw


def load_aliases(catalog: Catalog | None = None, path: Path | None = None) -> AliasTable:
    """The table; raise :class:`AliasError` listing every problem."""
    table = build(catalog or default_catalog(), read_raw(path))
    if table.problems:
        raise AliasError(list(table.problems))
    return table


@lru_cache(maxsize=4)
def default_aliases() -> AliasTable:
    """The packaged table on the packaged catalog, loaded once per process."""
    return load_aliases()
