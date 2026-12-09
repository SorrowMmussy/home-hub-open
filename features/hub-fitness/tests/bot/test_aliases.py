"""The exercise alias table.

The clash check is recomputed here from the raw file and the catalog, not read from ``build``.
"""

import json
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from homehub_fitness.bot.aliases import (
    ALIASES_FILE,
    MAX_WORDS,
    AliasError,
    alias_problem,
    build,
    default_aliases,
    implicit_names,
    load_aliases,
    normal,
    read_raw,
)
from homehub_fitness.bot.grammar import Lift, Parsed, SetSpec, parse
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog

CATALOG = default_catalog()
T = default_aliases()
RAW = read_raw()
LIVE = [x for x in CATALOG.exercises.values() if not x.retired]

SHORT = {
    "bench": "bench-press",
    "bp": "bench-press",
    "Bench press": "bench-press",
    "squat": "back-squat",
    "dl": "deadlift",
    "ohp": "overhead-press",
    "rdl": "romanian-deadlift",
    "leg press": "leg-press",
    "pullups": "pull-up",
    "pull-ups": "pull-up",
    "Pull ups": "pull-up",
    "chin-ups": "chin-up",
    "dips": "dips",
    "push-ups": "push-up",
    "plank": "plank",
    "lat pulldown": "lat-pulldown",
    "face pulls": "face-pull",
    "hip thrust": "hip-thrust",
    "bss": "bulgarian-split-squat",
    "farmers walk": "farmer-carry",
}
LITHUANIAN = {
    "pritūpimai": "back-squat",
    "pritupimai": "back-squat",
    "mirties trauka": "deadlift",
    "spaudimas gulint": "bench-press",
    "Štangos spaudimas gulint": "bench-press",
    "prisitraukimai": "pull-up",
    "atsispaudimai": "push-up",
    "lenta": "plank",
    "kojų spaudimas": "leg-press",
    "bėgimas": "running",
    "begimas": "running",
    "dviratis": "cycling",
}


def test_the_packaged_table_has_no_problems() -> None:
    assert ALIASES_FILE.is_file()
    assert T.problems == ()
    assert set(T.exercises) == {x.id for x in LIVE}


def test_every_id_in_the_file_exists_and_is_not_retired() -> None:
    ids = set(RAW["aliases"]) | {i for group in RAW["ambiguous"].values() for i in group}
    assert ids
    for xid in sorted(ids):
        assert xid in CATALOG.exercises, xid
        assert not CATALOG.exercises[xid].retired, xid


def test_no_alias_names_two_exercises_outside_ambiguous() -> None:
    names: defaultdict[str, set[str]] = defaultdict(set)
    for x in LIVE:
        for name in implicit_names(x):
            if alias_problem(key := normal(name)) is None:
                names[key].add(x.id)
    for xid, words in RAW["aliases"].items():
        for word in words:
            names[normal(word)].add(xid)
    ambiguous = {normal(w) for w in RAW["ambiguous"]}
    clashes = {k: sorted(v) for k, v in names.items() if len(v) > 1 and k not in ambiguous}
    assert clashes == {}
    explicit = {normal(w) for words in RAW["aliases"].values() for w in words}
    assert explicit.isdisjoint(ambiguous)


@pytest.mark.parametrize(("word", "xid"), sorted((SHORT | LITHUANIAN).items()))
def test_short_and_lithuanian_words_find_the_exercise(word: str, xid: str) -> None:
    assert T.lookup(normal(word)) == (xid,)


@pytest.mark.parametrize("word", ["press", "row", "curl", "spaudimas", "fly", "calf"])
def test_words_naming_several_exercises_ask(word: str) -> None:
    ids = T.lookup(normal(word))
    assert len(ids) >= 2
    ranks = [T.exercises[i].rank for i in ids]
    assert ranks == sorted(ranks)


def test_sixty_exercises_have_an_explicit_alias_including_every_rank_1_and_2() -> None:
    assert len(T.explicit) >= 60
    top = [x.id for x in LIVE if x.rank <= 2]
    assert len(top) == 42  # 21 patterns
    assert [xid for xid in top if xid not in T.explicit] == []


def test_each_explicit_list_adds_a_word_beyond_the_names() -> None:
    for xid, keys in T.explicit.items():
        implicit = {normal(n) for n in implicit_names(CATALOG.exercises[xid])}
        assert set(keys) - implicit, xid


def test_every_exercise_is_found_by_its_id_and_its_names() -> None:
    for x in LIVE:
        id_key = normal(x.id.replace("-", " "))
        assert len(id_key.split()) <= MAX_WORDS
        assert T.lookup(id_key) == (x.id,), x.id  # canonical() writes the id
        for name in (x.name_en, x.name_lt):
            if alias_problem(key := normal(name)) is None:
                assert x.id in T.lookup(key), (x.id, name)


def test_lithuanian_words_are_marked_as_working_translations() -> None:
    assert "working translations" in RAW["note"]


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("Bench", "bench"),
        ("PULL-UPS", "pull ups"),
        ("pull_up", "pull up"),
        ("dips", "dip"),
        ("abs", "abs"),
        ("press", "pres"),
        ("Pritūpimai su štanga", "pritupimai su stanga"),
        ("ąčęėįšųūž", "aceeisuuz"),
        ("Farmer's   carry", "farmer carry"),
        ("Hack squat (machine)", "hack squat machine"),
        ("Pritūpimai „hack“", "pritupimai hack"),
        ("Cat–cow", "cat cow"),
        ("\uff42\uff45\uff4e\uff43\uff48", "bench"),  # NFKC folds full-width letters
        ("", ""),
    ],
)
def test_normal_form(raw: str, want: str) -> None:
    assert normal(raw) == want


def _with_retired(xid: str) -> Catalog:
    exercises = dict(CATALOG.exercises)
    exercises[xid] = replace(exercises[xid], retired=True)
    return replace(CATALOG, exercises=exercises)


def test_build_reports_every_kind_of_problem() -> None:
    raw = {
        "version": 2,
        "extra": True,
        "aliases": {
            "nope": ["x"],
            "floor-press": ["fp"],
            "bench-press": ["bench", "Bench", "100 club", "j", "a b c d e f"],
            "deadlift": ["bench"],
            "plank": [],
        },
        "ambiguous": {
            "press": ["bench-press"],
            "pressy": ["bench-press", "nope"],
            "deadlift": ["deadlift", "romanian-deadlift"],
            "bench": ["bench-press", "deadlift"],
        },
    }
    problems = build(_with_retired("floor-press"), raw).problems
    for fragment in [
        "version must be 1",
        "unknown key 'extra'",
        "aliases.nope: unknown exercise",
        "aliases.floor-press: exercise is retired",
        "aliases.bench-press: 'Bench' is listed twice",
        "'100 club' has a word without letters or with a digit",
        "'j' is a journal or weight keyword",
        "has more than 5 words",
        "aliases.plank: must be a non-empty list",
        "ambiguous.press: needs a list of at least 2",
        "ambiguous.pressy: unknown or retired exercise nope",
        "ambiguous.deadlift: is the id of deadlift",
        "ambiguous.bench: also an explicit alias of bench-press, deadlift",
    ]:
        assert any(fragment in p for p in problems), (fragment, problems)
    clash = build(CATALOG, {**RAW, "aliases": {"deadlift": ["Bench press"]}})
    assert clash.problems == (
        "'bench pres' names several exercises (bench-press, deadlift): list it under ambiguous",
    )
    # Still safe while broken: a clash asks instead of picking one (catalog rank, then order).
    assert clash.lookup(normal("bench press")) == ("deadlift", "bench-press")


def test_a_retired_exercise_is_never_named() -> None:
    table = build(_with_retired("floor-press"), RAW)
    assert "floor-press" not in table.exercises
    assert table.lookup(normal("floor press")) == ()
    assert table.lookup(normal("db floor press")) == ()
    # The member's old choice of a retired exercise falls back to the table.
    got = parse("bench 100x5", table, {"bench": "floor-press"})
    assert got == Parsed((Lift("bench-press", (SetSpec(Decimal(100), 5, None),)),))


def test_load_aliases_refuses_a_broken_file(tmp_path: Path) -> None:
    bad = tmp_path / "aliases.json"
    raw = {**RAW, "aliases": {**RAW["aliases"], "nope": ["x"]}}
    bad.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(AliasError) as err:
        load_aliases(CATALOG, bad)
    assert err.value.problems == ["aliases.nope: unknown exercise"]
    assert load_aliases(CATALOG).problems == ()
