"""Reply text: pure, HTML-escaped, the Hub's numbers and signs."""

import re
from decimal import Decimal

import pytest

from homehub_fitness.bot.aliases import default_aliases
from homehub_fitness.bot.grammar import Ask, Item, Journal, Lift, Parsed, SetSpec, Weight, parse
from homehub_fitness.bot.render import (
    ask,
    best_e1rm,
    body_kg,
    lift_line,
    logged,
    seconds_text,
    sets_text,
    weight_private,
)
from homehub_fitness.engine.progression import e1rm
from tests.bot.test_grammar import MORE, MUST, bw, kg, lift, sec

T = default_aliases()
NAMES = {xid: x.name_en for xid, x in T.exercises.items()}


def test_the_brief_example() -> None:
    items = [lift("bench-press", kg(100, 5))]
    out = logged(items, {"bench-press": "Bench press"}, {"bench-press": ["e1rm"]})
    assert out == "Logged: Bench press 100 kg × 5 · est. 1RM 116.7 kg (PR!)"


@pytest.mark.parametrize(
    ("sets", "want"),
    [
        (kg(100, 5), "100 kg × 5"),
        (kg(140, 5, 3), "3 × 5 at 140 kg"),
        (kg(100, 5, 2) + kg(95, 6), "2 × 5 at 100 kg, 95 kg × 6"),
        (kg(60, 5) + kg(80, 5) + kg(100, 5), "60 kg × 5, 80 kg × 5, 100 kg × 5"),
        (kg("82.5", 5), "82.5 kg × 5"),
        (kg("101.25", 3), "101.25 kg × 3"),
        (bw(12), "12 reps"),
        (bw(8, 3), "3 × 8"),
        (bw(8, 2) + bw(6), "8, 8, 6 reps"),
        (sec(45), "45 s"),
        (sec(90), "1:30"),
        (sec(1800), "30:00"),
        (sec(45, 3), "3 × 45 s"),
        (sec(45) + sec(40), "45 s, 40 s"),
        (sec(60, 3), "3 × 1:00"),
    ],
)
def test_sets_text(sets: tuple[SetSpec, ...], want: str) -> None:
    assert sets_text(sets) == want


def test_e1rm_is_the_engines_and_only_up_to_12_reps() -> None:
    sets = kg(100, 5) + kg(95, 8)
    assert best_e1rm(lift("bench-press", sets)) == max(e1rm(100.0, 5) or 0, e1rm(95.0, 8) or 0)
    assert best_e1rm(lift("bench-press", kg(60, 15))) is None
    assert "est. 1RM" not in lift_line(lift("bench-press", kg(60, 15)), "Bench press")
    assert best_e1rm(lift("pull-up", bw(8, 3))) is None
    assert (
        lift_line(lift("bench-press", kg(102, 5)), "Bench") == "Bench 102 kg × 5 · est. 1RM 119 kg"
    )


@pytest.mark.parametrize(
    ("item", "kinds", "want"),
    [
        (lift("bench-press", kg(100, 5)), [], "Bench 100 kg × 5 · est. 1RM 116.7 kg"),
        (
            lift("bench-press", kg(100, 5)),
            ["weight"],
            "Bench 100 kg × 5 · est. 1RM 116.7 kg · heaviest yet (PR!)",
        ),
        (
            lift("bench-press", kg(100, 5)),
            ["e1rm", "weight", "reps"],
            "Bench 100 kg × 5 · est. 1RM 116.7 kg (PR!) · heaviest yet and most reps yet",
        ),
        (lift("pull-up", bw(8, 3)), ["reps"], "Bench 3 × 8 · most reps yet (PR!)"),
        (
            lift("bench-press", kg(60, 15)),
            ["e1rm", "weight"],
            "Bench 60 kg × 15 · heaviest yet (PR!)",
        ),
    ],
)
def test_pr_words(item: Lift, kinds: list[str], want: str) -> None:
    assert lift_line(item, "Bench", kinds) == want


def test_several_lifts_are_a_list() -> None:
    items: list[Item] = [lift("bench-press", kg(100, 5)), lift("pull-up", bw(8, 3))]
    assert logged(items, NAMES) == (
        "Logged:\n• Barbell bench press 100 kg × 5 · est. 1RM 116.7 kg\n• Pull-up 3 × 8"
    )


def test_weight_and_journal_are_never_echoed() -> None:
    items: list[Item] = [
        Weight(Decimal("82.4")),
        Journal("secret knee note"),
        lift("plank", sec(60)),
    ]
    out = logged(items, NAMES)
    assert out == "Logged: Plank 1:00"
    assert "82.4" not in out and "secret" not in out
    assert logged([Weight(Decimal("82.4")), Journal("secret")], NAMES) == "Logged."


def test_names_and_questions_are_escaped() -> None:
    names = {"bench-press": "<b>Bench</b> & co"}
    out = logged([lift("bench-press", kg(100, 5))], names)
    assert "<b>" not in out
    assert out.startswith("Logged: &lt;b&gt;Bench&lt;/b&gt; &amp; co 100 kg × 5")
    got = parse("press 60x5", T)
    assert isinstance(got, Ask)
    assert ask("Which <one>?", got.options).splitlines() == [
        "Which &lt;one&gt;?",
        "1. Barbell bench press · 60 kg × 5",
        "2. Standing barbell overhead press · 60 kg × 5",
        "3. Leg press · 60 kg × 5",
    ]
    assert logged([lift("bench-press", kg(100, 5))], {}) == (
        "Logged: bench-press 100 kg × 5 · est. 1RM 116.7 kg"
    )  # an unknown name falls back to the id


def test_weight_private() -> None:
    assert weight_private(Decimal("82.4"), 82.94) == "Logged 82.4 kg · trend 82.9"
    assert weight_private(Decimal("82"), None) == "Logged 82.0 kg"
    assert weight_private(82.45, Decimal("82.95")) == "Logged 82.5 kg · trend 83.0"
    assert (body_kg(-0.44), body_kg(-0.04), body_kg(0)) == ("−0.4", "0.0", "0.0")


def test_seconds_text() -> None:
    assert [seconds_text(s) for s in (5, 59, 60, 61, 3600)] == [
        "5 s",
        "59 s",
        "1:00",
        "1:01",
        "60:00",
    ]


@pytest.mark.parametrize("text", [t for t, _ in MUST + MORE])
def test_every_example_renders_with_the_apps_signs(text: str) -> None:
    got = parse(text, T)
    if isinstance(got, Parsed):
        out = logged(got.items, NAMES)
    elif isinstance(got, Ask):
        out = ask(got.question, got.options)
    else:
        return
    assert out
    assert not re.search(r"[0-9] ?[x*] ?[0-9]", out)  # × only, as the Hub writes it
    assert not re.search(r"-[0-9]", out)  # a negative number would use −
