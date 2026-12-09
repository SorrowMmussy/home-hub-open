"""How-to regressions, each a test that failed before its fix.

Synthetic people and the fake Telegram, as in ``test_howto.py``.
"""

from homehub_fitness.bot import search
from homehub_fitness.bot.aliases import default_aliases
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.models import BotOutbox
from tests.bot.fake import BOT_NAME, GROUP, GROUP_ID, Harness
from tests.bot.test_howto import data, did, methods, press, say, slots_of, words, world
from tests.bot.test_swaps import ANN

C = default_catalog()
INDEX = search.index_for(C, default_aliases())


# --- H1: a gap of exactly the margin was a pick or not, by the floats' last bit -------------


def test_a_gap_of_exactly_the_margin_is_a_tie() -> None:
    """0.80 against 0.75 was taken by itself (0.8 - 0.75 = 0.05000000000000004), 0.85 against
    0.80 was not (0.04999999999999993). "preas" opened the crunch (Lithuanian "pilvo presas")
    while three presses stood exactly the margin behind. Now both are ties: offered."""
    for typed, best, second in (
        ("preas", "crunch", "bench-press"),
        ("db dl", "dumbbell-rdl", "trap-bar-deadlift"),
        ("kulls", "skull-crusher", "pull-up"),
        ("rowr", "rowing-machine", "barbell-row"),
    ):
        ranked = search.scores(INDEX, typed)
        assert [x for _, x in ranked[:2]] == [best, second], (typed, ranked[:3])
        assert abs(ranked[0][0] - ranked[1][0] - search.MARGIN) < 1e-9  # exactly the margin
        found = search.search(INDEX, typed)
        assert found.pick is None and found.options[:2] == (best, second), (typed, found)
    assert 0.8 - 0.75 > search.MARGIN > 0.85 - 0.8  # why: the same gap, two verdicts


def test_a_pick_is_always_more_than_the_margin_clear() -> None:
    """Every near miss taken by itself, over every one-letter slip of a sample of names: the
    next exercise is more than the margin behind (not "about")."""
    names = sorted({n.text for n in INDEX.names if len(n.joined) >= 4})[::7]
    for name in names:
        for i in range(len(name)):
            typed = name[:i] + name[i + 1 :]
            found = search.search(INDEX, typed)
            if found.pick is None or found.exact:
                continue
            ranked = search.scores(INDEX, typed)
            if len(ranked) > 1:
                assert ranked[0][0] - ranked[1][0] > search.MARGIN + search.TIE, (typed, ranked)


# --- H2: the message sent in place of an edit waited in the outbox --------------------------


def test_a_message_sent_in_place_of_another_never_waits_in_the_outbox(h: Harness) -> None:
    """Back from a card (a picture cannot become a text): the picker is sent, then the card
    deleted. When the network drops the send, the picker went to the outbox, came minutes
    later and without the delete: two how-to messages. Now it is lost, as an edit is."""
    _, p = world(h)
    h.tg.fail("sendMessage", 0)
    press(h, ANN, "hw:r", message_id=900, photo=True)
    assert h.count(BotOutbox) == 0
    h.step(2)
    assert methods(h) == ["sendMessage"]  # tried once; nothing later, no delete
    h.tg.clear()
    h.tg.fail("editMessageMedia", 400, description="Bad Request: message can't be edited")
    h.tg.fail("sendPhoto", 0)  # Telegram refused the change, then the new card is lost too
    press(h, ANN, f"hw:o:{slots_of(p['days'][0])[0][0]}", message_id=901)
    assert h.count(BotOutbox) == 0
    h.step(2)
    assert methods(h) == ["editMessageMedia", "sendPhoto"]  # the picker stays as it was


def test_a_plans_card_may_still_wait_in_the_outbox(h: Harness) -> None:
    """Only the replacement is never kept: a card asked for under a plan is a new message
    and waits like any answer (the plan stays, nothing is to be deleted)."""
    _, p = world(h)
    slot = slots_of(p["days"][0])[0][0]
    h.tg.fail("sendPhoto", 0)
    press(h, ANN, f"hw:x:{slot}", message_id=902)
    assert h.count(BotOutbox) == 1


# --- H3: "how" and then a new line ---------------------------------------------------------


def test_how_then_a_new_line_is_a_how_question(h: Harness) -> None:
    world(h)
    say(h, ANN, "how\nsquat")  # was: "I did not understand that"
    (card,) = did(h)
    assert card.method == "sendPhoto" and "Barbell back squat" in words(card)
    h.tg.clear()
    say(h, ANN, "How\t\tbench")
    assert "bench press" in words(did(h)[0]).lower()
    h.tg.clear()
    say(h, ANN, f"@{BOT_NAME}\nhow plank", GROUP)  # the group: the link, never the card
    (line,) = did(h)
    assert int(line.body["chat_id"]) == GROUP_ID and data(line.body) == [
        f"https://t.me/{BOT_NAME}?start=how_plank"
    ]
    h.tg.clear()
    say(h, ANN, f"@{BOT_NAME}", GROUP)  # a mention and nothing else: not ours, never a failure
    say(h, ANN, f"@{BOT_NAME} ,;: ", GROUP)
    assert all("did not work" not in words(c) for c in did(h))


# --- H4: common Lithuanian gym words that found nothing -------------------------------------


def test_common_lithuanian_gym_words_find_their_exercises() -> None:
    """ "Išpuoliai" (lunges, as common as "įtūpstai"), "hiperekstenzija" (the back extension
    machine's name in Lithuanian gyms) and "dviračio treniruoklis" (the exercise bike) opened
    the picker with "I don't know that exercise". Now they are names, like the catalog's own."""
    lunges = ("walking-lunge", "reverse-lunge", "split-squat")
    for typed in ("išpuoliai", "ispuoliai", "išpuolis"):
        found = search.search(INDEX, typed)
        assert found.exact and set(found.options) == set(lunges), (typed, found)
    found = search.search(INDEX, "kaip daryti išpuolius")  # another ending: near, offered
    assert found.pick is None and set(lunges) <= set(found.options), found
    for typed in ("hiperekstenzija", "hiperekstenzijos", "hiperekstenzia"):
        assert search.search(INDEX, typed).pick == "back-extension", typed
    for typed in ("dviračio treniruoklis", "dviracio treniruoklis"):  # the exercise bike
        assert search.search(INDEX, typed).pick == "cycling", typed
