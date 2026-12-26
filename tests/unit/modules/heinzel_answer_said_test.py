"""What a person reads of an answer: what is written for them, once, and in the same order while it is written.

The answers are of the kinds Claude's API gave to made-up requests, shortened.
"""

import json
from itertools import pairwise

import pytest

from heinzel.modules.heinzel._answer_said import answer_of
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
CARD = "Helga's card is right below: its button starts the morning brief, which runs every day at 07:00."
NOTE = "Proposed Helga, a morning brief every day at 07:00; waiting for the person's press."
FIRST = "Nothing more today, but three mails wait for your answer."
LONG = f"{FIRST}\n\n**Tomorrow**\n- **09:30** Team weekly\n\n**To answer**\n- Tom, by noon\n- Jonas, today"


@pytest.mark.parametrize(
    ("fields", "read"),
    [
        ({"report": GARDEN, "question": GARDEN_ASKS}, f"{GARDEN}\n\n{GARDEN_ASKS}"),
        ({"report": PIZZA, "question": PIZZA_ASKS}, f"{PIZZA}\n\n{PIZZA_ASKS}"),
        # A note about the answer is none, whatever language it is in.
        ({"report": CARD, "summary": NOTE}, CARD),
        ({"report": PIZZA, "summary": "Help shown.", "question": PIZZA_ASKS}, f"{PIZZA}\n\n{PIZZA_ASKS}"),
        # The whole text, as hz asks it of a job, also when its first sentence is not word for word the same.
        ({"report": FIRST, "summary": LONG}, LONG),
        ({"report": "Today is over; three mails need you.", "summary": LONG}, LONG),
        ({"report": f"{LONG[:90]}…", "summary": LONG}, LONG),  # one shortened by hz
        ({"report": "Done.", "summary": "Your reminder now comes in German."}, "Your reminder now comes in German."),
        ({"report": "Answered", "summary": "Hello"}, "Hello"),
        # Nothing twice.
        ({"report": f"{PIZZA} {PIZZA_ASKS}", "question": PIZZA_ASKS}, f"{PIZZA} {PIZZA_ASKS}"),
        ({"report": "When?", "question": "When shall I remind you?"}, "When shall I remind you?"),
        ({"report": PIZZA_ASKS, "question": PIZZA_ASKS}, PIZZA_ASKS),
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
def test_what_is_written_for_the_person_is_read_once(fields, read):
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
    {"report": FIRST, "summary": LONG},
    {"report": CARD, "summary": NOTE},
    {"report": "Done.", "summary": LONG},
    {"report": "No.", "question": PIZZA_ASKS},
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


@pytest.mark.parametrize(
    ("order", "times"),
    [
        (("report", "summary", "question"), 0),
        (("report", "question", "summary"), 0),
        (("question", "report", "summary"), 1),  # the answer comes in front of the question
        (("summary", "report", "question"), 1),  # the answer takes the place of the note
        (("summary", "question", "report"), 1),
        (("question", "summary", "report"), 2),
    ],
)
def test_what_takes_the_place_of_other_words_comes_once_and_whole(order, times):
    fields = {"summary": NOTE, "report": CARD, "question": "Shall I?"}
    screens = shown(json.dumps({name: fields[name] for name in order}), reply_text)
    assert screens[-1] == f"{CARD}\n\nShall I?"
    assert len(jumps(screens)) == times


def test_a_lone_word_waits_for_what_may_follow():
    form = json.dumps({"report": "Done.", "summary": LONG})
    assert shown(form, reply_text)[1] == LONG[0]
    assert shown(json.dumps({"report": "Done."}), reply_text) == [""]  # it comes with the end
