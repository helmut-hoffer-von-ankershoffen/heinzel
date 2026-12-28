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
SIGN_UP_NOTE = (
    "No sign-up was made. One study that takes people now was found in a search for Berlin: the walking study of the "
    "Garden Clinic. The person needs to write to the study team themselves."
)
SIGN_UP = (
    "I haven't signed you up: joining takes your own signature, and I have no way to do it for you. I looked for "
    "studies in Berlin that take people now and found one:\n\n**The walking study of the Garden Clinic**\n"
    "- It tests no medicine. They ask you to walk every day and to write down how you slept.\n- You need to be 18 or "
    "older, and a doctor has to agree.\n\n**To join:** write to the study team, best on Monday.\n\n"
    "**What to write:** your age, since when you sleep badly, and which medicines you take. Leave out everything else "
    "until they ask for it, and ask them two things: how often you would have to come to the clinic, and whether they "
    "pay for the way there. They answer within a week, and nothing is decided by writing to them.\n\n"
    "**What I could not find out:** whether they still have room for people from outside Berlin, for the page was last "
    "changed in the spring. The telephone number on it is the one of the gate, so a letter is the better way.\n\n"
    "If the clinic is too far away, which city should I look in, and how far could you travel?"
)
MOVED = "I moved the dentist to Thursday at 15:00. The mail to Tom is only a draft: it is not sent."
MOVED_ASKS = (
    "How shall I go on with the other three?\n"
    "1. Move the garden meeting to Friday at 10:00, right after the call with Mira, so that the afternoon is free.\n"
    "2. Leave it where it is, and tell Jonas that you come twenty minutes late.\n"
    "3. Cancel it, and suggest two times next week, on Tuesday at 09:00 or on Wednesday at 16:30.\n"
    "Which one do you want?"
)
LONG = f"{FIRST}\n\n**Tomorrow**\n- **09:30** Team weekly\n\n**To answer**\n- Tom, by noon\n- Jonas, today"


@pytest.mark.parametrize(
    ("fields", "read"),
    [
        ({"report": GARDEN, "question": GARDEN_ASKS}, f"{GARDEN}\n\n{GARDEN_ASKS}"),
        ({"report": PIZZA, "question": PIZZA_ASKS}, f"{PIZZA}\n\n{PIZZA_ASKS}"),
        # A note about the answer is none, whatever language it is in.
        ({"report": CARD, "summary": NOTE}, CARD),
        ({"report": PIZZA, "summary": "Help shown.", "question": PIZZA_ASKS}, f"{PIZZA}\n\n{PIZZA_ASKS}"),
        ({"report": "It is 13:07.", "summary": "Told the person the current time in Berlin."}, "It is 13:07."),
        ({"report": "42", "summary": "Answered the sum the person asked for."}, "42"),
        ({"report": "Paris.", "summary": "Named the capital of France."}, "Paris."),
        ({"report": "Done.", "summary": "Moved the brief to 06:30 as the person asked."}, "Done."),  # hz says the rest
        # The whole text, also when its first sentence is not word for word the same.
        ({"report": FIRST, "summary": LONG}, LONG),
        ({"report": "Today is over; three mails need you.", "summary": LONG * 3}, LONG * 3),
        ({"report": f"{LONG[:90]}…", "summary": LONG}, LONG),  # one shortened by hz
        ({"report": "Answered", "summary": "Hello"}, "Hello"),
        # Nothing twice.
        ({"report": f"{PIZZA} {PIZZA_ASKS}", "question": PIZZA_ASKS}, f"{PIZZA} {PIZZA_ASKS}"),
        ({"report": "When?", "question": "When shall I remind you?"}, "When shall I remind you?"),
        ({"report": PIZZA_ASKS, "question": PIZZA_ASKS}, PIZZA_ASKS),
        ({"report": "No.", "question": "Shall I try it tomorrow?"}, "No.\n\nShall I try it tomorrow?"),
        # The whole answer stands in `question`, and what is meant for hz in `report`.
        ({"report": SIGN_UP_NOTE, "question": SIGN_UP}, SIGN_UP),
        # What was done stands above a question that is long because of its choices.
        ({"report": MOVED, "question": MOVED_ASKS}, f"{MOVED}\n\n{MOVED_ASKS}"),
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
    {"report": "Answered", "summary": LONG},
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


def test_a_whole_text_behind_its_first_sentence_is_read_while_it_is_written():
    """“Here is your story” stood there for ten seconds, and then 5,000 letters came at once."""
    story = "The lamp was lit at six. " * 60
    screens = shown(json.dumps({"report": "Here is your story.", "summary": story}), reply_text)
    assert screens[-1] == story
    [jump] = jumps(screens)
    assert len(jump) < 330
    assert len(screens) > 1000
    asks = {"report": "Here is your story.", "question": "Another one?", "summary": story}
    assert len(jumps(shown(json.dumps(asks), reply_text))) == 1  # the question stands behind it, so it comes whole


def test_a_whole_answer_in_the_question_is_read_while_it_is_written():
    """“The person needs to write to the study team themselves” stood above the answer to that person."""
    screens = shown(json.dumps({"report": SIGN_UP_NOTE, "question": SIGN_UP}), reply_text)
    assert screens[-1] == SIGN_UP
    [jump] = jumps(screens)
    assert len(jump) < 670
    assert len(screens) > 400


def test_a_long_answer_is_no_mistake_wherever_it_stands():
    """2 of 8 were refused at 2,000 letters; one person watched 5,000 come and was left with a short version."""
    story = "The lamp was lit at six. " * 1000
    for fields in ({"report": story}, {"report": "Here it is.", "summary": story}):
        assert answer_of(dict(Outcome.model_validate(fields))) == story


def test_the_word_after_a_change_is_never_seen():
    """hz's own line takes its place."""
    assert shown(json.dumps({"report": "Done."}), reply_text) == [""]


def test_a_lone_word_waits_for_what_may_follow():
    form = json.dumps({"report": "Answered", "summary": LONG})
    assert shown(form, reply_text)[1] == LONG[0]
    assert shown(json.dumps({"report": "Answered"}), reply_text) == [""]  # it comes with the end
    assert shown(json.dumps({"report": "Paris."}), reply_text) == ["", "Paris."]


def test_a_run_reads_the_longer_one_for_hz_asks_for_the_whole_text_in_summary():
    first = "Three mails wait for an answer from you today, from Tom, from Jonas and from the bank."
    whole = "Three mails need you today:\n- Tom, by noon\n- Jonas, about Friday\n- the bank, for a signature"
    assert answer_of({"report": first, "summary": whole}, run=True) == whole
    assert answer_of({"report": first, "summary": "Told of three mails."}, run=True) == first
    assert answer_of({"report": "Answered", "summary": "42"}, run=True) == "42"
