"""Typed words find the exercise, typos and all (``bot/search.py``).

Pure: the packaged catalog and alias table, no database, no Telegram. The corpus is made here
from every name and alias with a seeded generator, so it is the same on every run:

- every name and alias finds its exercise as typed;
- a list of mistakes people really make opens the right card by itself;
- 6,000 and more made-up typos: most open the right card, the rest offer it, and none is
  answered with one card while a second exercise is within the tie margin.
"""

import random
import time
from collections import Counter
from functools import cache

import pytest

from homehub_fitness.bot import search
from homehub_fitness.bot.aliases import default_aliases, implicit_names, read_raw
from homehub_fitness.catalog.loader import default_catalog

C = default_catalog()
INDEX = search.index_for(C, default_aliases())
SEED = 20261130
# A letter and the key next to it that a thumb hits instead.
NEIGHBOUR = dict(zip("asdertioumnlcbpghqwzxkfjvy", "saferyoiymnkvvohgwqxzldkbt", strict=True))


def all_names() -> list[tuple[str, str]]:
    """(exercise id, a name as written): the English and Lithuanian names, the name without
    its brackets, the id's words and every explicit alias."""
    explicit = read_raw()["aliases"]
    out: list[tuple[str, str]] = []
    for x in C.exercises.values():
        if x.retired:
            continue
        for name in dict.fromkeys(implicit_names(x)):
            out.append((x.id, name))
        out += [(x.id, alias) for alias in explicit.get(x.id, [])]
    return out


NAMES = all_names()


def typos(rng: random.Random, name: str) -> list[tuple[str, str]]:
    """The mistakes made of one name: two letters swapped, one dropped, one doubled, the key
    next to it, the hyphen or the space left out, capitals, a plural."""
    letters = [i for i, ch in enumerate(name) if ch.isalpha()]
    out: list[tuple[str, str]] = []
    if len(letters) >= 2:
        i = rng.choice(letters[:-1])
        if name[i + 1].isalpha() and name[i] != name[i + 1]:
            out.append(("swap", name[:i] + name[i + 1] + name[i] + name[i + 2 :]))
        i = rng.choice(letters)
        out.append(("drop", name[:i] + name[i + 1 :]))
        i = rng.choice(letters)
        out.append(("double", name[:i] + name[i] + name[i:]))
        i = rng.choice(letters)
        if name[i].lower() in NEIGHBOUR:
            out.append(("key", name[:i] + NEIGHBOUR[name[i].lower()] + name[i + 1 :]))
    if "-" in name:
        out.append(("no hyphen", name.replace("-", "")))
    if " " in name:
        out.append(("no space", name.replace(" ", "", 1)))
    out.append(("capitals", name.upper()))
    out.append(("plural", name + "s"))
    return out


def corpus() -> list[tuple[str, str, str, str]]:
    """(exercise id, the name, the kind of mistake, the text typed), the same every run."""
    rng = random.Random(SEED)
    return [(xid, name, kind, text) for xid, name in NAMES for kind, text in typos(rng, name)]


CORPUS = corpus()


@cache
def find(typed: str) -> search.Result:
    """One search per text, whichever test asks first (the corpus is walked twice)."""
    return search.search(INDEX, typed)


def test_the_corpus_is_large_and_covers_every_exercise() -> None:
    live = {x.id for x in C.exercises.values() if not x.retired}
    assert len(live) == 172
    assert {xid for xid, _ in NAMES} == live
    assert len(NAMES) >= 1000 and len(CORPUS) >= 6000
    assert {kind for _, _, kind, _ in CORPUS} >= {"swap", "drop", "double", "key", "no hyphen"}
    assert corpus() == CORPUS  # seeded: the same on every run


def test_every_name_and_alias_finds_itself() -> None:
    for xid, name in NAMES:
        found = search.search(INDEX, name)
        assert found.exact, (xid, name)
        assert xid in found.ids, (xid, name, found)
        if found.pick is not None:  # one exercise: it is this one
            assert found.pick == xid, (xid, name, found)


def test_a_name_of_one_exercise_opens_it_and_a_word_of_several_asks() -> None:
    table = default_aliases()
    for key, xid in table.unique.items():
        found = search.search(INDEX, key.replace("pres ", "press "))  # typed, not normal form
        assert xid in found.ids, key
    assert search.search(INDEX, "curl") == search.Result(
        options=("barbell-curl", "dumbbell-curl", "cable-curl", "hammer-curl"), exact=True
    )
    assert search.search(INDEX, "press").options == ("bench-press", "overhead-press", "leg-press")


# What people type, and the card it must open by itself.
COMMON = {
    "sqaut": "back-squat",
    "squats": "back-squat",
    "Squat": "back-squat",
    "squa": "back-squat",
    "sqat": "back-squat",
    "back sqaut": "back-squat",
    "bench": "bench-press",
    "bnech": "bench-press",
    "benchpress": "bench-press",
    "bench pres": "bench-press",
    "bench-press": "bench-press",
    "dedlift": "deadlift",
    "deadlfit": "deadlift",
    "dead lift": "deadlift",
    "deadlifts": "deadlift",
    "pullup": "pull-up",
    "pullups": "pull-up",
    "pull ups": "pull-up",
    "pull-up": "pull-up",
    "pul up": "pull-up",
    "pushup": "push-up",
    "push ups": "push-up",
    "puhs up": "push-up",
    "lat puldown": "lat-pulldown",
    "lat pull down": "lat-pulldown",
    "latpulldown": "lat-pulldown",
    "ovrhead press": "overhead-press",
    "ohp": "overhead-press",
    "leg pres": "leg-press",
    "legpress": "leg-press",
    "hip thrust": "hip-thrust",
    "hipthrust": "hip-thrust",
    "hip thurst": "hip-thrust",
    "hip trust": "hip-thrust",
    "hamer curl": "hammer-curl",
    "hammer curls": "hammer-curl",
    "glut bridge": "glute-bridge",
    "plnak": "plank",
    "planks": "plank",
    "skullcrusher": "skull-crusher",
    "skull crushers": "skull-crusher",
    "facepull": "face-pull",
    "face pulls": "face-pull",
    "rdl": "romanian-deadlift",
    "romanian deadlfit": "romanian-deadlift",
    "burpees": "burpee",
    "goblet sqaut": "goblet-squat",
    "squat goblet": "goblet-squat",
    # Lithuanian: with and without the accents, another ending, a missing letter
    "pritūpimai": "back-squat",
    "pritupimai": "back-squat",
    "pritupimu": "back-squat",
    "pritup": "back-squat",
    "mirties trauka": "deadlift",
    "mirtiestrauka": "deadlift",
    "atsispaudimai": "push-up",
    "atsispaudmai": "push-up",
    "prisitraukimai": "pull-up",
    "prisitraukmai": "pull-up",
    # words around the name
    "how to do a squat properly": "back-squat",
    "squat please": "back-squat",
    "the plank": "plank",
}


@pytest.mark.parametrize(("typed", "exercise_id"), sorted(COMMON.items()))
def test_common_mistakes_open_the_right_card(typed: str, exercise_id: str) -> None:
    found = search.search(INDEX, typed)
    assert found.pick == exercise_id, (typed, found, search.scores(INDEX, typed)[:3])


def test_made_up_typos_find_the_exercise_and_never_pick_a_near_tie() -> None:
    """The whole corpus. A card opened by itself after a near miss must be the best match with
    nobody within the tie margin (checked against the scores, not the search's own verdict)."""
    seen: Counter[str] = Counter()
    for xid, name, kind, typed in CORPUS:
        found = find(typed)
        if found.pick is not None and not found.exact:
            ranked = search.scores(INDEX, typed)
            assert ranked[0][1] == found.pick and ranked[0][0] >= search.PICK, (name, typed)
            if len(ranked) > 1:
                gap = ranked[0][0] - ranked[1][0]
                assert gap >= search.MARGIN, (name, kind, typed, ranked[:2])
        if found.pick == xid:
            seen["opened"] += 1
        elif found.pick is not None:
            # another exercise: only because the typo is that exercise's own name ("fs" for
            # "bs"), or because it reads more like it ("b rdl" for "db rdl")
            seen["another name" if found.exact else "another"] += 1
        elif xid in found.options:
            seen["offered"] += 1
        else:
            seen["not found"] += 1
    total = len(CORPUS)
    assert seen["opened"] >= 0.92 * total, seen
    assert seen["opened"] + seen["offered"] >= 0.98 * total, seen
    assert seen["another"] <= 2, seen  # measured: 1 ("b rdl": the B-stance RDL)
    assert seen["another name"] <= 8, seen  # measured: 4 (two-letter aliases one key apart)
    assert seen["not found"] <= 0.015 * total, seen  # two- and three-letter words mistyped


def test_longer_names_survive_any_one_mistake() -> None:
    """From 6 letters on, one mistake still finds the exercise (opened or offered)."""
    missed = []
    for xid, name, kind, typed in CORPUS:
        if len(search.clean(name).replace(" ", "")) < 6 or kind in ("capitals", "plural"):
            continue
        if xid not in find(typed).ids:
            missed.append((name, kind, typed))
    # measured: 22; all are two-word names where the mistake made the telling word unreadable
    # ("bo squat" for box squat) and the four most common of the rest are offered instead
    assert len(missed) <= 30, missed[:10]


def test_two_close_exercises_are_offered_never_guessed() -> None:
    for typed in ("leg", "crul", "dumbbell press", "shoulder pres", "raise", "table", "plaks"):
        found = search.search(INDEX, typed)
        assert found.pick is None and len(found.options) >= 2, (typed, found)
        assert len(found.options) <= search.MAX_OPTIONS


def test_a_word_we_do_not_know_is_never_guessed_away() -> None:
    """ "zercher squat": we have squats, not that one. The squats are offered, none opened."""
    found = search.search(INDEX, "zercher squat")
    assert found.pick is None and "back-squat" in found.options
    assert search.unknown_words(INDEX, "zercher squat") == ("zercher",)


def test_nothing_near_is_nothing() -> None:
    for typed in ("zumba", "qqqq", "", "   ", "?!", "a", "xx", "12345", "🏋️", "how"):
        assert search.search(INDEX, typed) == search.NONE, typed


def test_short_words_must_be_right() -> None:
    """Two and three letters are too few to guess from: "dl" is the deadlift, "dk" nothing."""
    assert search.search(INDEX, "dl").pick == "deadlift"
    assert search.search(INDEX, "rdl").pick == "romanian-deadlift"
    for typed in ("dk", "rl", "ld", "sqq", "oph"):
        assert search.search(INDEX, typed).pick is None, typed


def test_hostile_text_is_just_text() -> None:
    long = "squat " * 2000
    for typed in (long, "<b>squat</b>", "squat\x00\n\tbench", "s" * 5000, "%s %d {0} ' \" ; --"):
        found = search.search(INDEX, typed)  # never raises, never slow
        assert isinstance(found, search.Result)
    assert search.search(INDEX, "<b>squat</b>").pick is None  # "b" is not a known word here
    assert len(search.clean("x" * 5000)) <= search.MAX_CHARS


def test_the_same_text_always_gives_the_same_answer() -> None:
    fresh = search.build(C, default_aliases())
    for _, _, _, typed in CORPUS[::40]:
        assert search.search(fresh, typed) == search.search(INDEX, typed)
        assert search.scores(fresh, typed) == search.scores(INDEX, typed)


def test_it_is_fast_enough_for_the_bots_one_loop() -> None:
    sample = [typed for _, _, _, typed in CORPUS[::20]]
    start = time.process_time()
    for typed in sample:
        search.search(INDEX, typed)
    each = (time.process_time() - start) / len(sample)
    assert each < 0.05, f"{each * 1000:.1f} ms a search"  # measured: about 4 ms
