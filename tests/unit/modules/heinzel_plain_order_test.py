"""A plain order is done at once, and an earlier answer comes with what was done for it (ADR 0239)."""

import time

import pytest

from heinzel.modules.heinzel._crew_tools import CrewTools
from heinzel.modules.heinzel._deed_check import claims
from heinzel.modules.heinzel._plain_order import leaves_it_undone, orders
from heinzel.modules.heinzel._turn_progress import Titles, steps_of_turn
from heinzel.testing._timing import scaled
from tests.unit.modules.heinzel_message_test import Crew, crew  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NOT_YET = "I haven't told Nele yet. Shall I tell her now?"


@pytest.mark.parametrize(
    "text",
    [
        "Remember: my sister Nele is allergic to nuts and visits on 2 January.",
        "Tell the good-night one I get up at 6 tomorrow; it should come earlier.",
        "Retire the good-night one.",
        "Thanks! Please note that the bike stands in the cellar.",
        "Can you please rename Bruno to Bo?",
        "Merk dir: Nele verträgt keine Nüsse.",
        "Sag dem Gute-Nacht-Heinzel, dass ich morgen um 6 aufstehe.",
        "Bitte notiere, dass das Rad im Keller steht.",
        "Helmi, erinnere mich um neun ans Trinken.",
        "Schick Jonas in den Ruhestand.",
        "Take the stove out. In packing.txt.",
        "Nimm den Kocher raus.",
        "The water one only until 15:00, and give it a green hat.",
        "Der mit dem Wasser nur bis 15 Uhr, und gib ihm einen grünen Hut.",
        "Remind me every day at 9 to drink water.",
        "Remind me every second Tuesday to put the bin out.",
        "Erinnere mich alle zwei Stunden ans Trinken.",
        "Schick den Gute-Nacht-Heinzel in den Ruhestand.",
        "Ich brauche noch einen, der mich ans Trinken erinnert.",
        "I need three more: one says good night at 22:30, one asks me on Sundays what was good.",
        "Ich brauche noch drei: einer erinnert mich ans Trinken.",
    ],
)
def test_a_plain_order(text):
    assert orders(text)


@pytest.mark.parametrize(
    "text",
    [
        "What is on today?",
        "Tell me a joke.",
        "Give me three ideas.",
        "I need help with my taxes.",
        "I want to know what is on today.",
        "Ich brauche Rat.",
        "I need two tickets, order them.",
        "Streich alle Termine.",
        "Replace all my notes with this one.",
        "Undo everything you did today.",
        "Move 500 euros to savings.",
        "Move $500 to savings.",
        "Schick Ada die Fotos.",
        "I'd like a flight to Berlin.",
        "I need a break from this.",
        "Sag mir, was heute ansteht.",
        "It rained all day, and the bike stood in the cellar.",
        "The museum is closed, and tell me what else is open.",
        "Should I sell the sofa, and make room for a desk?",
        "What happens if I rename the file, and move it?",
        "Wait until Ada has said yes, and then change the time.",
        "Don't touch the plan, and keep it as it is.",
        "Not today, and change nothing.",
        "Ich gehe jetzt heim, und schreibe morgen weiter.",
        "Warte, bis Ada zusagt, und ändere dann die Zeit.",
        "The water one only until 15:00, and send Ada the photos.",
        "Should I sell the sofa?",
        "The bike stands in the cellar.",
        "Send Tom an email that I am ill.",
        "Make the booking and pay for it.",
        "Set it up and then delete the old folder.",
        "Lösch die alten Fotos.",
        "Bestell mir eine Pizza.",
    ],
)
def test_no_order_or_one_that_deserves_a_question(text):
    assert not orders(text)


@pytest.mark.parametrize(
    "text",
    [
        NOT_YET,
        "I haven\u2019t saved the bike note yet. Tell me to save it and I'll write it.",
        "Nele's allergy is not saved yet.\n\nShall I save the note “Nele is allergic to nuts”?",
        "I haven't created any files yet. Shall I make s1.txt to s5.txt?",
        "Das habe ich noch nicht notiert. Soll ich es speichern?",
        "Bevor ich etwas ändere: Möchtest du, dass ich Jonas in den Ruhestand schicke?",
        "Honest: I haven't changed Lena yet, I'll do that now.\n\nShall I go ahead and set her to 09:00 to 15:00?",
    ],
)
def test_an_answer_that_leaves_it_undone(text):
    assert leaves_it_undone(text)


@pytest.mark.parametrize(
    "text",
    [
        "Noted. Shall I also remind you on 1 January?",
        "I haven't found anybody of that name. Whom do you mean?",
        "Nothing has changed yet. Shall I retire Jonas, or only remove his job?",
        "Ich habe noch nichts getan. Soll ich Jonas oder Greta fragen?",
        "I can't do that: no tool of mine reaches the printer.",
    ],
)
def test_an_answer_with_a_question_that_is_right(text):
    assert not leaves_it_undone(text)


TIME = "I haven't sent Nora your note yet. Once you give me the time, I'll tell her.\n\nWhat time should it come?"


@pytest.mark.parametrize(
    ("wish", "answer", "undone"),
    [
        ("Tell the good-night one I get up at 6 tomorrow; it should come earlier.", TIME, True),
        (
            "Sag Nora, dass ich um 6 aufstehe.",
            "Das habe ich ihr noch nicht gesagt. Um wie viel Uhr soll sie kommen?",
            True,
        ),
        ("Sag Nora, dass ich um 6 aufstehe.", "Ich habe es ihr noch nicht gesagt. Welche Uhrzeit passt dir?", True),
        ("Tell the good-night one I get up at 6.", "I haven't told anybody yet. Which of the two do you mean?", False),
        ("Remind me to drink.", "I haven't set it up yet. What time should it come?", False),
    ],
)
def test_who_is_told_something_finds_out_the_rest(wish, answer, undone):
    assert orders(wish)
    assert leaves_it_undone(answer, wish) is undone


def minds(crew: Crew, *answers: object) -> list[str]:  # noqa: F811
    """Helmi gives these answers, one for each request; what it heard last before each."""
    heard: list[str] = []
    crew.make("Nele")

    def helmi(turn):
        heard.append(turn.last)
        return answers[min(len(heard), len(answers)) - 1]

    crew.minds = {"Helmi": helmi, "Nele": lambda _: "Good to know."}
    return heard


def test_an_order_left_undone_is_asked_for_once_more_and_then_done(crew: Crew):  # noqa: F811
    heard = minds(crew, NOT_YET, ("message_send", {"to": "Nele", "text": "It rains."}), "Nele knows it.")
    said = crew.says("Tell Nele that it rains.")
    crew.settle()
    assert "is their yes already" in heard[1]
    assert "Nele knows it." in said
    assert [each.text for each in crew.all() if each.by.name == "Helmi"] == ["It rains."]
    assert "Shall I" not in crew.chat_of("Helmi")[-1][1]


def test_the_step_stands_in_the_record_and_is_no_deed(crew: Crew):  # noqa: F811
    minds(crew, NOT_YET, "I can't reach her.")
    crew.says("Tell Nele that it rains.")
    steps = [
        event.data["tool"]
        for event in crew.crud.repository.control_read(crew.helmi).events
        if event.kind == "interactive.tool"
    ]
    assert steps == ["order:again"]
    turn = next(
        event.key for event in crew.crud.repository.control_read(crew.helmi).events if event.kind == "message.replied"
    )
    with crew.user.local("cli"):
        shown = steps_of_turn(crew.crud.repository, crew.helmi, turn, Titles(None)).items
    assert [(each.title, each.status) for each in shown] == [("hz asked once more to have it done", "completed")]


def test_it_is_asked_for_only_once(crew: Crew):  # noqa: F811
    heard = minds(crew, NOT_YET)
    crew.says("Tell Nele that it rains.")
    assert len(heard) == 2
    assert "Shall I" in crew.chat_of("Helmi")[-1][1]


OPENERS = (
    "please",
    "bitte",
    "and",
    "und",
    "then",
    "dann",
    "ok",
    "okay",
    "so",
    "also",
    "now",
    "jetzt",
    "oh",
    "hey",
    "hi",
    "hello",
    "hallo",
    "Nele",
)
ASKED = ("can you", "could you please", "would you please", "kannst du", "könntest du bitte", "okay, could you please")


@pytest.mark.parametrize("words", [*(f"{each}{end}" for each in OPENERS for end in ("", ",", "!")), *ASKED])
def test_many_words_before_an_order_cost_no_time(words):
    said = f"{words} " * 2_000 + "sunshine."
    began = time.perf_counter()
    orders(said)
    leaves_it_undone(f"I have not done it. {said} Shall I do it?", said)
    claims(said + "\n" * 2_000)
    assert time.perf_counter() - began < scaled(0.1)


@pytest.mark.parametrize("message", ["What does Nele do?", "Send Nele's mother an email that it rains."])
def test_nothing_is_pressed_for_without_a_plain_order(crew: Crew, message):  # noqa: F811
    heard = minds(crew, NOT_YET)
    crew.says(message)
    assert len(heard) == 1


def test_nothing_is_pressed_for_beside_a_strangers_words(crew: Crew, monkeypatch):  # noqa: F811
    monkeypatch.setattr(CrewTools, "_heard_a_stranger", lambda _: True)
    heard = minds(crew, NOT_YET)
    crew.says("Tell Nele that it rains.")
    assert len(heard) == 1


def test_an_answer_after_a_call_may_ask(crew: Crew):  # noqa: F811
    heard = minds(crew, ("heinzel_list", {}), NOT_YET)
    crew.says("Tell Nele that it rains.")
    assert len(heard) == 2


def test_the_next_turn_hears_what_was_done_for_an_earlier_answer(crew: Crew):  # noqa: F811
    minds(crew, ("message_send", {"to": "Nele", "text": "It rains."}), "I told her.")
    crew.says("Tell Nele that it rains.")
    crew.settle()
    told: list[str] = []
    crew.minds["Helmi"] = lambda turn: told.append(turn.prompt) or "It is noon."
    crew.says("What time is it?")
    crew.says("And now?")
    assert '"text": "I told her.", "done_for_it": ["Wrote to another Heinzel"]' in told[0].replace("\\", "")
    assert '"It is noon.", "done_for_it"' not in told[1].replace("\\", "")


@pytest.mark.parametrize("asked", ["Ask everybody how they are.", "Frag alle, wie es ihnen geht."])
def test_told_to_ask_and_only_the_list_was_read_the_asking_is_asked_for(crew: Crew, asked):  # noqa: F811
    """The critic's Heinzel read the list and told that as what everybody had answered."""
    heard = minds(
        crew,
        ("heinzel_list", {}),
        "Nele is calm.",
        ("message_send", {"to": "all", "text": "How are you?"}),
        "Nele said she is well.",
    )
    said = crew.says(asked)
    crew.settle()
    assert "nobody was asked yet" in heard[2]
    assert [each.text for each in crew.all() if each.by.name == "Helmi"] == ["How are you?"]
    assert "Nele said she is well." in said


@pytest.mark.parametrize("asked", ["How is everybody?", "Who is there? Tell me how they are."])
def test_asked_how_they_are_the_list_is_the_answer(crew: Crew, asked):  # noqa: F811
    heard = minds(crew, ("heinzel_list", {}), "Nele is calm.")
    crew.says(asked)
    assert len(heard) == 2
