"""What a person reads of an answer: all that is written for them, once, and in the same order while it is written."""

import json
from itertools import pairwise, permutations

import pytest
from pydantic_core import from_json

from heinzel.modules.heinzel._answer_said import answer_of, growing
from heinzel.modules.heinzel._claude_pieces import words
from heinzel.modules.heinzel._engine import Outcome
from heinzel.modules.heinzel._reply_stream import reply_text

pytestmark = pytest.mark.unit

GARDEN = (
    "I can't set this up to run by itself: my scheduled runs, and those of another Heinzel, can't read websites. "
    "I looked at www.gardenworld.example just now: there are new roses, and the shop is closed until Friday."
)
GARDEN_ASKS = "Would you like that Monday reminder, and at what time?"
PIZZA = "Ganz von allein jeden Freitag bestellen kann ich nicht: Eine Bestellung braucht immer dein Ja."
PIZZA_ASKS = "Um wie viel Uhr soll die Erinnerung freitags kommen, zum Beispiel um 18 Uhr?"
CARD = "Helga's card is just below. Press its button and she starts."
LONG = "Today is quiet. At **10:00** there is a call, and at 15:00 somebody comes about the heating."


@pytest.mark.parametrize(
    ("fields", "read"),
    [
        ({"report": GARDEN, "question": GARDEN_ASKS}, f"{GARDEN}\n\n{GARDEN_ASKS}"),
        ({"report": PIZZA, "question": PIZZA_ASKS}, f"{PIZZA}\n\n{PIZZA_ASKS}"),
        ({"report": CARD, "summary": "Helga is ready."}, f"Helga is ready.\n\n{CARD}"),
        ({"report": CARD, "summary": LONG, "question": "Shall I?"}, f"{LONG}\n\n{CARD}\n\nShall I?"),
        # Nothing twice.
        ({"report": f"{PIZZA} {PIZZA_ASKS}", "question": PIZZA_ASKS}, f"{PIZZA} {PIZZA_ASKS}"),
        ({"report": "When?", "question": "When shall I remind you?"}, "When shall I remind you?"),
        ({"report": PIZZA_ASKS, "question": PIZZA_ASKS}, PIZZA_ASKS),
        ({"report": "Today is quiet.", "summary": LONG}, LONG),  # as hz asks it of a job
        ({"report": "Today is quiet. At 10:00 there is a c…", "summary": LONG}, LONG),  # one shortened by hz
        ({"report": LONG, "summary": "Today is quiet."}, LONG),
        ({"report": "Answered", "summary": "Good morning!"}, "Good morning!"),
        ({"report": "No.", "question": "Shall I try it tomorrow?"}, "No.\n\nShall I try it tomorrow?"),
        # One field, as Claude Code fills it, and every field, as the models of ChatGPT do.
        ({"report": CARD}, CARD),
        ({"report": "Done"}, "Done"),
        ({"report": "👍"}, "👍"),
        ({"report": CARD, "summary": None, "question": None, "reason": None, "lessons": []}, CARD),
        # None of the others is for people.
        ({"report": CARD, "nothing_to_do": True, "reason": "Nothing came in"}, CARD),
    ],
)
def test_all_that_is_written_for_the_person_is_read_once(fields, read):
    assert answer_of(fields) == read
    assert answer_of(dict(Outcome.model_validate(fields))) == read


def shown(form, read):
    """What stands on the screen after each sign of `form`, each once."""
    screens = [""]
    for at in range(1, len(form) + 1):
        now = read(form[:at]) or screens[-1]
        if now != screens[-1]:
            screens.append(now)
    return screens


def jumps(screens):
    return [new for old, new in pairwise(screens) if not new.startswith(old)]


ANSWERS = [
    {"report": GARDEN, "question": GARDEN_ASKS},
    {"report": f"{PIZZA} {PIZZA_ASKS}", "question": PIZZA_ASKS},
    {"report": "Today is quiet.", "summary": LONG},
    {"report": CARD},
    {"report": CARD, "summary": None, "question": None},
]


@pytest.mark.parametrize("fields", ANSWERS)
def test_the_words_only_grow_and_end_as_the_answer(fields):
    screens = shown(json.dumps(fields), reply_text)
    assert screens[-1] == answer_of(fields)
    assert len(screens) > 20
    assert jumps(screens) == []
    call = json.dumps({"kind": "tool", "name": "final_result", "arguments": fields})
    assert shown(call, lambda form: words(form, frozenset({"final_result"}))) == screens  # Claude Code's way


@pytest.mark.parametrize("order", list(permutations(("summary", "report", "question"))))
def test_what_belongs_in_front_comes_once_and_whole_whatever_order_they_are_written_in(order):
    fields = {"summary": LONG, "report": CARD, "question": "Shall I?"}
    screens = shown(json.dumps({name: fields[name] for name in order}), reply_text)
    assert screens[-1] == f"{LONG}\n\n{CARD}\n\nShall I?"
    late = [name for at, name in enumerate(order) if any(order.index(name) > order.index(x) for x in after(name))]
    assert len(jumps(screens)) == len(late)


def after(name):
    order = ("summary", "report", "question")
    return order[order.index(name) + 1 :]


def test_a_field_still_being_written_never_takes_away_what_stands_there():
    form = json.dumps({"question": "When?", "report": CARD})
    for at in range(form.index("report"), len(form) - 2):
        written = from_json(form[:at], allow_partial="trailing-strings")
        assert growing(written, from_json(form[:at], allow_partial=True)) == "When?"
