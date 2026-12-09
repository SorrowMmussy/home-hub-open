"""The message grammar.

One table holds the must-pass examples and more, one row per grammar form and
rule. Synthetic text only.
"""

import time
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from homehub_fitness.bot.aliases import default_aliases, normal
from homehub_fitness.bot.grammar import (
    ASK_EXERCISE,
    ASK_MANY,
    ASK_ONE,
    MAX_JOURNAL,
    Ask,
    Item,
    Journal,
    Lift,
    NoMatch,
    Option,
    Parsed,
    Result,
    SetSpec,
    Weight,
    canonical,
    parse,
    validate,
)

T = default_aliases()
PROPS = settings(
    max_examples=300,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)


def kg(w: str | int, reps: int, n: int = 1) -> tuple[SetSpec, ...]:
    return (SetSpec(Decimal(str(w)), reps, None),) * n


def bw(reps: int, n: int = 1) -> tuple[SetSpec, ...]:
    return (SetSpec(None, reps, None),) * n


def sec(s: int, n: int = 1) -> tuple[SetSpec, ...]:
    return (SetSpec(None, None, s),) * n


def lift(xid: str, *chunks: tuple[SetSpec, ...]) -> Lift:
    return Lift(xid, tuple(s for c in chunks for s in c))


def P(*items: Item) -> Parsed:
    return Parsed(items)


def W(x: str) -> Weight:
    return Weight(Decimal(x))


def J(text: str) -> Journal:
    return Journal(text)


def Q(question: str, *options: Parsed) -> Ask:
    """An expected question; only the question and each option's ``parsed`` are compared."""
    return Ask(question, tuple(Option("", p) for p in options))


def NO(reason: str, line: int = 1) -> NoMatch:
    return NoMatch(reason, line)


BENCH5 = P(lift("bench-press", kg(100, 5)))
SQUAT3 = P(lift("back-squat", kg(140, 5, 3)))
W824 = P(W("82.4"))

# The must-pass examples.
MUST: list[tuple[str, Result]] = [
    ("bench 100x5", BENCH5),
    ("Bench press 100 kg x 5", BENCH5),
    ("squat 140 3x5", SQUAT3),
    ("squat 3x5 @ 140", SQUAT3),
    ("squat 140x5x3", SQUAT3),
    ("squat 3x5x140", SQUAT3),
    ("bench 100x5, 100x5, 95x6", P(lift("bench-press", kg(100, 5, 2), kg(95, 6)))),
    ("bench 82,5x5", P(lift("bench-press", kg("82.5", 5)))),
    ("bench 225lb x 5", P(lift("bench-press", kg(102, 5)))),
    ("dl 180x3", P(lift("deadlift", kg(180, 3)))),
    ("ohp 50 3x8", P(lift("overhead-press", kg(50, 8, 3)))),
    ("rdl 100 3x8", P(lift("romanian-deadlift", kg(100, 8, 3)))),
    ("leg press 200 4x10", P(lift("leg-press", kg(200, 10, 4)))),
    ("pullups 3x8", P(lift("pull-up", bw(8, 3)))),
    ("pull-ups 8,8,6", P(lift("pull-up", bw(8, 2), bw(6)))),
    ("plank 3x45s", P(lift("plank", sec(45, 3)))),
    ("plank 1:30", P(lift("plank", sec(90)))),
    ("82.4 kg", W824),
    ("82,4kg", W824),
    ("weight 82.4", W824),
    ("svoris 82,4", W824),
    ("journal: slept badly, knee hurts", P(J("slept badly, knee hurts"))),
    ("dienoraštis: gerai", P(J("gerai"))),
    ("bench 100x5\n82.4 kg", P(lift("bench-press", kg(100, 5)), W("82.4"))),
    (
        "press 60x5",
        Q(
            ASK_EXERCISE,
            P(lift("bench-press", kg(60, 5))),
            P(lift("overhead-press", kg(60, 5))),
            P(lift("leg-press", kg(60, 5))),
        ),
    ),
    ("bench 5x100", Q(ASK_ONE, BENCH5)),
    ("squat 10x10x10", Q(ASK_ONE, P(lift("back-squat", kg(10, 10, 10))))),
    ("82.4", NO("not_a_log")),
    ("bench", NO("not_a_log")),
    ("bench 100", NO("bad_numbers")),
    ("I benched 100x5", NO("not_a_log")),
    ("bench 100x5 felt easy", NO("bad_numbers")),
    ("squat 1000x5", NO("out_of_bounds")),
    ("bench 100x5 @ rpe8", NO("bad_numbers")),
    ("see you at 5x5 gym", NO("not_a_log")),
]

# Our own rows: every grammar form and every rule.
MORE: list[tuple[str, Result]] = [
    # x signs, spaces and case
    ("bench 100 x 5", BENCH5),
    ("bench 100×5", BENCH5),
    ("bench 100*5", BENCH5),
    ("bench 100\u04455", BENCH5),  # Cyrillic x
    ("BENCH 100X5", BENCH5),
    ("bench   100kg  x  5", BENCH5),
    # load x reps x count, load count x reps, count x reps @ load, with units
    ("bench 100 kg × 5 × 3", P(lift("bench-press", kg(100, 5, 3)))),
    ("squat 140kg 3x5", SQUAT3),
    ("squat 3x5@140kg", SQUAT3),
    ("squat 3x5x140kg", SQUAT3),
    ("squat 140kgx5x3", SQUAT3),
    ("bench 100x5; 100x5 + 100x5", P(lift("bench-press", kg(100, 5, 3)))),
    ("bench 100x5,95x6", P(lift("bench-press", kg(100, 5), kg(95, 6)))),
    ("squat 140 3x5, 150x3", P(lift("back-squat", kg(140, 5, 3), kg(150, 3)))),
    # two numbers: weight × reps unless the unit or a decimal is on the second
    ("bench 5x100kg", BENCH5),
    ("bench 5x82.5", P(lift("bench-press", kg("82.5", 5)))),
    ("bench 11x31", P(lift("bench-press", kg(11, 31)))),
    ("lateral raise 10x12", P(lift("lateral-raise", kg(10, 12)))),
    (
        "bench 8x40",
        Q(ASK_MANY, P(lift("bench-press", kg(40, 8))), P(lift("bench-press", kg(8, 40)))),
    ),
    ("bench 5x100, 5x100", Q(ASK_ONE, P(lift("bench-press", kg(100, 5, 2))))),
    ("bench 100kg x 5kg", NO("out_of_bounds")),
    # three numbers
    (
        "squat 8x5x3",
        Q(ASK_MANY, P(lift("back-squat", kg(8, 5, 3))), P(lift("back-squat", kg(3, 5, 8)))),
    ),
    ("squat 20x5x20", NO("out_of_bounds")),
    ("squat 2.5x10x3", P(lift("back-squat", kg("2.5", 10, 3)))),
    # decimal comma
    ("bench 82,5kg x 5", P(lift("bench-press", kg("82.5", 5)))),
    ("bench 82,5 x 5", P(lift("bench-press", kg("82.5", 5)))),
    ("squat 3x5 @ 82,5", P(lift("back-squat", kg("82.5", 5, 3)))),
    ("bench 100x5,5", NO("bad_numbers")),
    ("bench 100.25x5", P(lift("bench-press", kg("100.25", 5)))),
    ("bench 100.125x5", NO("bad_numbers")),
    ("bench 100x5.5", NO("out_of_bounds")),
    # pounds: kg = lb × 0.45359237, to the nearest 0.25
    ("bench 135lb x 5", P(lift("bench-press", kg("61.25", 5)))),
    ("bench 45 lbs x 10", P(lift("bench-press", kg("20.5", 10)))),
    ("squat 3x5 @ 315lb", P(lift("back-squat", kg("143", 5, 3)))),
    # bodyweight and assisted: sets × reps, reps lists, no load
    ("pullups 12", P(lift("pull-up", bw(12)))),
    ("dips 12", P(lift("dips", bw(12)))),
    ("pullups 8, 8, 6", P(lift("pull-up", bw(8, 2), bw(6)))),
    ("push-ups 20,15,12", P(lift("push-up", bw(20), bw(15), bw(12)))),
    ("chin ups 3x8, 2x6", P(lift("chin-up", bw(8, 3), bw(6, 2)))),
    ("assisted pull up 3x8", P(lift("assisted-pull-up-machine", bw(8, 3)))),
    ("pullups 3x8 @ 10", NO("bad_numbers")),
    ("pullups 10kg x 5", NO("bad_numbers")),
    # timed: seconds forms only
    ("plank 60s", P(lift("plank", sec(60)))),
    ("plank 3 x 45 s", P(lift("plank", sec(45, 3)))),
    ("plank 45s, 40s, 30s", P(lift("plank", sec(45), sec(40), sec(30)))),
    ("plank 3x1:00", P(lift("plank", sec(60, 3)))),
    ("running 30:00", P(lift("running", sec(1800)))),
    ("farmer's walk 3x40s", P(lift("farmer-carry", sec(40, 3)))),
    ("plank 45", NO("bad_numbers")),
    ("plank 3x45", NO("bad_numbers")),
    ("plank 1:75", NO("bad_numbers")),
    ("plank 4s", NO("out_of_bounds")),
    # weight
    ("82.4 kilos", W824),
    ("weight: 82.4 kg", W824),
    ("Svoris: 82,4 kg", W824),
    ("bw 82", P(W("82"))),
    ("sveriu 82,45", P(W("82.45"))),
    ("82.4 kg.", W824),
    ("weight 82.456", NO("not_a_log")),
    ("82.4 kg today", NO("not_a_log")),
    ("34.99 kg", NO("out_of_bounds")),
    # journal: the text is kept as written, digits and all
    ("j: knee hurts", P(J("knee hurts"))),
    ("#journal felt great!", P(J("felt great!"))),
    ("Journal slept 5 hours", P(J("slept 5 hours"))),
    ("dienorastis: viskas gerai", P(J("viskas gerai"))),
    ("journal:", NO("not_a_log")),
    ("journal: bell\x07", NO("bad_text")),
    # names: English, bracket part, Lithuanian with and without letters
    ("Barbell bench press 100x5", BENCH5),
    ("hack squat (machine) 100x10", P(lift("hack-squat", kg(100, 10)))),
    ("spaudimas gulint 80x8", P(lift("bench-press", kg(80, 8)))),
    ("Štangos spaudimas gulint 80 3x8", P(lift("bench-press", kg(80, 8, 3)))),
    ("mirties trauka 150x5", P(lift("deadlift", kg(150, 5)))),
    ("prisitraukimai 3x8", P(lift("pull-up", bw(8, 3)))),
    ("Pritupimai 100x5", P(lift("back-squat", kg(100, 5)))),
    ("atsispaudimai 20", P(lift("push-up", bw(20)))),
    ("lenta 1:00", P(lift("plank", sec(60)))),
    # trailing punctuation and emoji
    ("bench 100x5 💪🔥", BENCH5),
    ("bench 100x5!!", BENCH5),
    ("bench 100x5?", NO("bad_numbers")),
    ("bench 100x5 💪 felt", NO("bad_numbers")),
    # broken shapes
    ("bench 100x5x", NO("bad_numbers")),
    ("bench x5", NO("bad_numbers")),
    ("bench 100x5,, 100x5", NO("bad_numbers")),
    ("bench 100 5", NO("bad_numbers")),
    ("100x5", NO("not_a_log")),
    # several lines; one unclear line asks with the whole message in each option
    (
        "bench press 100x5\nsquat 140 3x5\n82.4 kg\njournal: good day",
        P(
            lift("bench-press", kg(100, 5)),
            lift("back-squat", kg(140, 5, 3)),
            W("82.4"),
            J("good day"),
        ),
    ),
    ("bench 100x5\nhello", NO("not_a_log", 2)),
    (
        "bench 100x5\nrow 60x10",
        Q(
            ASK_EXERCISE,
            P(lift("bench-press", kg(100, 5)), lift("barbell-row", kg(60, 10))),
            P(lift("bench-press", kg(100, 5)), lift("chest-supported-row", kg(60, 10))),
            P(lift("bench-press", kg(100, 5)), lift("seated-cable-row", kg(60, 10))),
        ),
    ),
    ("press 60x5\nrow 50x10", NO("unclear", 2)),
    ("press 8x40", NO("unclear")),
]

# Chat that must never become a log (stays silent) ...
NEVER_LOG = [
    "hello",
    "see you at 5x5 gym",
    "gym at 6:30?",
    "who is coming at 18:00",
    "I did 3x5 today",
    "5x5 program is great",
    "my bench is 100kg",
    "bench is 100kg",
    "today bench 100x5",
    "bench 100x5 felt easy",
    "bench 100x5 @ rpe8",
    "bench 100x5 rpe 8",
    "lol 100x5",
    "run 5k",
    "walk 30 min",
    "squat at 6",
    "82.4",
    "82",
    "bench 100",
    "squat 1000x5",
    "plank 45",
    "pullups 3x8 @ 10",
    "bench 100x5\nnice one",
    "journal:",
    "🏋️ 100x5",
    "bench -100x5",
]
# ... and unclear logs that must be asked, never guessed.
ASKED = ["press 60x5", "row 60x10", "curl 20x10", "bench 5x100", "bench 8x40", "squat 10x10x10"]


def _check(got: Result, want: Result) -> None:
    if isinstance(want, Ask):
        assert isinstance(got, Ask), got
        assert got.question == want.question
        assert [o.parsed for o in got.options] == [o.parsed for o in want.options]
        assert all(validate(o.parsed.items, T) == [] for o in got.options)
    else:
        assert got == want
    if isinstance(got, Parsed):
        assert validate(got.items, T) == []


@pytest.mark.parametrize(("text", "want"), MUST + MORE, ids=[t for t, _ in MUST + MORE])
def test_examples(text: str, want: Result) -> None:
    _check(parse(text, T), want)


def test_the_table_is_big_enough() -> None:
    assert len(MORE) >= 40
    assert len({t for t, _ in MUST + MORE}) == len(MUST + MORE)


@pytest.mark.parametrize("text", NEVER_LOG)
def test_chat_is_never_a_log(text: str) -> None:
    assert isinstance(parse(text, T), NoMatch)


@pytest.mark.parametrize("text", ASKED)
def test_unclear_is_asked_never_guessed(text: str) -> None:
    got = parse(text, T)
    assert isinstance(got, Ask)
    assert 1 <= len(got.options) <= 3
    assert all(o.label for o in got.options)


def test_bounds_edges() -> None:
    ok = [
        "bench 1x5",
        "bench 500x1",
        "bench 100x50",
        "squat 100x5x10",
        "plank 5s",
        "running 60:00",
        "35 kg",
        "300 kg",
        "bench 100x5x10, 100x5x10",
    ]
    bad = [
        "bench 0.5x5",
        "bench 501x1",
        "bench 100x51",
        "squat 100x5x11",
        "plank 4s",
        "running 60:01",
        "34.9 kg",
        "300.01 kg",
        "bench 100x5x10, 100x5x10, 100x5",
    ]
    for text in ok:
        assert isinstance(parse(text, T), Parsed), text
    for text in bad:
        assert parse(text, T) == NoMatch("out_of_bounds", 1), text


def test_length_limits() -> None:
    twelve = "\n".join(["bench 100x5"] * 12)
    assert isinstance(parse(twelve, T), Parsed)
    assert parse(twelve + "\nbench 100x5", T) == NoMatch("too_many_lines")
    assert isinstance(parse("bench 100x5\n\n\n82.4 kg\n", T), Parsed)  # blank lines do not count
    line = "bench 100x5" + ", 100x5" * 13  # 102 characters, 14 sets
    assert isinstance(parse(line, T), Parsed)
    fits, over = "bench" + " " * 110 + "100x5", "bench" + " " * 111 + "100x5"
    assert (len(fits), len(over)) == (120, 121)
    assert parse(fits, T) == BENCH5
    assert parse(over, T) == NoMatch("too_long", 1)
    assert parse("journal: " + "a" * MAX_JOURNAL, T) == P(J("a" * MAX_JOURNAL))
    assert parse("journal: " + "a" * (MAX_JOURNAL + 1), T) == NoMatch("too_long", 1)
    assert parse("", T) == NoMatch("empty")
    assert parse(" \n\t\n", T) == NoMatch("empty")


def test_ambiguous_options_follow_catalog_rank_and_stop_at_three() -> None:
    got = parse("row 60x10", T)
    assert isinstance(got, Ask)
    ids = [
        o.parsed.items[0].exercise_id for o in got.options if isinstance(o.parsed.items[0], Lift)
    ]
    assert ids == ["barbell-row", "chest-supported-row", "seated-cable-row"]
    ranks = [T.exercises[i].rank for i in ids]
    assert ranks == sorted(ranks)
    assert len(T.ambiguous[normal("row")]) == 4  # dumbbell-row is the fourth, not offered


def test_an_option_that_cannot_hold_the_numbers_is_not_offered() -> None:
    # "calf" names two loaded machines and the bodyweight calf raise; a load rules that one out.
    got = parse("calf 100x12", T)
    assert isinstance(got, Ask)
    assert [o.parsed.items[0] for o in got.options] == [
        lift("machine-calf-raise", kg(100, 12)),
        lift("seated-calf-raise", kg(100, 12)),
    ]
    # Without a load all three fit, and the labels show how each one reads the numbers.
    got = parse("calf 3x15", T)
    assert isinstance(got, Ask)
    assert [o.parsed.items[0] for o in got.options] == [
        lift("machine-calf-raise", kg(3, 15)),
        lift("seated-calf-raise", kg(3, 15)),
        lift("calf-raise", bw(15, 3)),
    ]
    assert got.options[2].label == "Standing calf raise (bodyweight) · 3 × 15"


def test_member_alias_wins_over_the_table() -> None:
    got = parse("press 60x5", T)
    assert isinstance(got, Ask)
    choice = got.options[1]
    assert choice.remember == (normal("press"), "overhead-press")
    mine = dict([choice.remember])
    assert parse("press 60x5", T, mine) == P(lift("overhead-press", kg(60, 5)))
    assert parse("Press 3x5 @ 50", T, mine) == P(lift("overhead-press", kg(50, 5, 3)))
    # A member alias beats a unique table alias too, and a gone exercise is ignored.
    assert parse("bench 100x5", T, {"bench": "floor-press"}) == P(lift("floor-press", kg(100, 5)))
    assert parse("bench 100x5", T, {"bench": "no-such-exercise"}) == BENCH5


def test_number_only_questions_remember_nothing() -> None:
    got = parse("bench 5x100", T)
    assert isinstance(got, Ask)
    assert [o.remember for o in got.options] == [None]
    assert got.options[0].label == "100 kg × 5"


def test_question_labels_name_the_exercise_and_the_sets() -> None:
    got = parse("press 60x5", T)
    assert isinstance(got, Ask)
    assert [o.label for o in got.options] == [
        "Barbell bench press · 60 kg × 5",
        "Standing barbell overhead press · 60 kg × 5",
        "Leg press · 60 kg × 5",
    ]


def test_validate_rejects_what_the_grammar_never_builds() -> None:
    good = lift("bench-press", kg(100, 5))
    assert validate([good], T) == []
    cases: list[tuple[list[Item], str]] = [
        ([], "1 to 12 items"),
        ([good] * 13, "1 to 12 items"),
        ([Lift("bench-press", ())], "1 to 20 sets"),
        ([Lift("bench-press", kg(100, 5, 21))], "1 to 20 sets"),
        ([lift("bench-press", kg(9999, 5))], "weight_kg is out of bounds"),
        ([lift("bench-press", kg("82.125", 5))], "more than 2 decimals"),
        ([lift("bench-press", kg(100, 0))], "reps is out of bounds"),
        ([Lift("bench-press", (SetSpec(Decimal(100), None, None),))], "reps is not a whole"),
        ([Lift("bench-press", (SetSpec(Decimal("NaN"), 5, None),))], "not a decimal"),
        ([lift("plank", sec(4))], "seconds is out of bounds"),
        ([Lift("plank", (SetSpec(None, 5, 30),))], "only seconds"),
        ([lift("bench-press", bw(5))], "needs a weight"),
        ([lift("pull-up", kg(10, 5))], "takes no weight"),
        ([lift("plank", bw(5))], "is timed"),
        ([lift("bench-press", sec(30))], "counted in reps"),
        ([lift("no-such-exercise", kg(100, 5))], "unknown or retired"),
        ([W("9999")], "body weight is out of bounds"),
        ([W("82.456")], "more than 2 decimals"),
        ([J("")], "empty"),
        ([J(" padded ")], "padded"),
        ([J("two\nlines")], "control characters"),
        ([J("a" * (MAX_JOURNAL + 1))], "too long"),
    ]
    for items, why in cases:
        problems = validate(items, T)
        assert any(why in p for p in problems), (items, problems)
        assert not any("9999" in p or "lines" in p for p in problems)  # codes, never values
    # Without the table only the bounds are checked.
    assert validate([lift("pull-up", kg(10, 5))]) == []


# ------------------------------------------------------------------------------- properties


def _loads() -> st.SearchStrategy[Decimal]:
    return st.integers(100, 50000).map(lambda c: Decimal(c).scaleb(-2))


@st.composite
def lifts(draw: st.DrawFn) -> Lift:
    ex = draw(st.sampled_from(sorted(T.exercises)))
    info = T.exercises[ex]
    one: st.SearchStrategy[SetSpec]
    if info.measure == "seconds":
        one = st.builds(lambda s: SetSpec(None, None, s), st.integers(5, 3600))
    elif info.load != "external":
        one = st.builds(lambda r: SetSpec(None, r, None), st.integers(1, 50))
    else:
        one = st.builds(lambda w, r: SetSpec(w, r, None), _loads(), st.integers(1, 50))
    runs = draw(st.lists(st.tuples(one, st.integers(1, 5)), min_size=1, max_size=4))
    sets = tuple(s for s, n in runs for _ in range(n))
    assume(len(sets) <= 20)
    return Lift(ex, sets)


ITEMS = st.one_of(
    lifts(),
    st.integers(3500, 30000).map(lambda c: Weight(Decimal(c).scaleb(-2))),
    st.text(st.characters(blacklist_categories=["Cc", "Cs", "Zl", "Zp"]), min_size=1, max_size=200)
    .map(str.strip)
    .filter(bool)
    .map(Journal),
)


@PROPS
@given(st.lists(ITEMS, min_size=1, max_size=12))
def test_canonical_text_parses_back_to_the_items(items: list[Item]) -> None:
    text = canonical(items)
    assume(all(len(line) <= 120 for line in text.splitlines() if not line.startswith("journal")))
    assert validate(items, T) == []
    assert parse(text, T) == Parsed(tuple(items))


VOCAB = [
    "bench", "squat", "press", "row", "curl", "pullups", "plank", "dl", "ohp", "leg press",
    "journal:", "j", "weight", "svoris", "kg", "lb", "lbs", "kilos", "x", "×", "*", "\u0445", "@",
    ",", ";", "+", "s", ":", ".", "!", "\n", " ", "💪", "rpe", "today", "felt", "1:30", "0",
    "5", "8", "10", "12", "30", "45", "60", "82,5", "82.4", "100", "140", "225", "1000",
]  # fmt: skip


def _ok(got: Result) -> None:
    assert isinstance(got, Parsed | Ask | NoMatch)
    if isinstance(got, Parsed):
        assert validate(got.items, T) == []
    if isinstance(got, Ask):
        assert 1 <= len(got.options) <= 3
        for option in got.options:
            assert validate(option.parsed.items, T) == []


@PROPS
@given(st.text(max_size=300))
def test_random_text_never_raises(text: str) -> None:
    _ok(parse(text, T))


@PROPS
@given(st.lists(st.sampled_from(VOCAB), max_size=25).map("".join))
def test_log_like_text_never_raises_and_every_result_is_valid(text: str) -> None:
    _ok(parse(text, T))


NO_DIGIT = st.characters(blacklist_characters="0123456789")


@PROPS
@given(
    st.one_of(
        st.text(NO_DIGIT, max_size=200),
        st.lists(st.sampled_from([w for w in VOCAB if not any(c.isdigit() for c in w)])).map(
            " ".join
        ),
    )
)
def test_text_without_a_digit_is_never_a_lift_or_a_weight(text: str) -> None:
    got = parse(text, T)
    assert not isinstance(got, Ask)
    if isinstance(got, Parsed):
        assert all(isinstance(i, Journal) for i in got.items)


def test_a_thousand_twelve_line_messages_in_under_a_second() -> None:
    message = "\n".join(
        [
            "bench 100x5, 100x5, 95x6",
            "squat 140 3x5",
            "Romanian deadlift 3x8 @ 100kg",
            "pull-ups 8,8,6",
            "plank 3x45s",
            "82.4 kg",
            "journal: slept badly, knee hurts",
            "leg press 200 4x10",
            "ohp 50 3x8",
            "spaudimas gulint 80x8",
            "bench 225lb x 5",
            "dumbbell row 30x10, 30x10, 30x10",
        ]
    )
    assert isinstance(parse(message, T), Parsed)
    t0 = time.process_time()
    for _ in range(1000):
        parse(message, T)
    spent = time.process_time() - t0
    assert spent < 1.0, f"{spent:.2f} s CPU"
