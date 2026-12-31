"""A Heinzel answers in the language its person wrote last (ADR 0203).

Nothing beside a question named a language, while the instructions say how to speak German and hz names Europe/Berlin:
Haiku answered “What is this, and what is sitting on it?” in German, three times out of three.
"""

import json
import time

import pytest

from heinzel.modules.heinzel._answer_language import ANOTHER, OPEN, woken_in, written_in
from heinzel.modules.heinzel._answer_words import ANSWERING, DU
from heinzel.modules.heinzel._session_models import MessageRequest
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_summary_test import talk  # noqa: F401 - a fixture
from tests.unit.modules.turn_talk_test import lines

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("What is this, and what is sitting on it?", "English"),
        ("How are you?", "English"),
        ("Hello Helmi.", "English"),
        ("Hi, I was in Berlin.", "English"),
        ("What does “Der Hund ist auf dem Tisch” mean?", "English"),
        ("Call Müller tomorrow", "English"),
        ("Add Jürgen", "English"),
        ("Müller: call him", "English"),
        ("ask müller", "English"),
        ("Call (Müller)", OPEN),
        ("Müller invoice", OPEN),
        ("Erstelle Übersicht", OPEN),
        ("Neue Aufträge", OPEN),
        ("Suche Flüge", OPEN),
        ("Drucke Verträge", OPEN),
        ("Fasse Verträge zusammen", OPEN),
        ("Alle Aufträge", OPEN),
        ("Lösche Aufträge", "German"),
        ("Können Bäume weinen?", "German"),
        ("Was ist das? Müller?", "German"),
        ("Summarize the invoice of Bäcker Köhler", "English"),
        ("Was ist das?", "German"),
        ("Hallo Helmi", "German"),
        ("Für Jürgen", "German"),
        ("Straße sperren", OPEN),
        ("ruf Müller zurück", "German"),
        ("Was steht in fruits.txt?", "German"),
        ("Was liegt in Files?", "German"),
        ("What was in fruits.txt?", "English"),
        ("Wie viel muss ich zahlen, und bis wann?", "German"),
        ("Was heißt „the dog is on the table“?", "German"),
        ("Schreib Mira eine Mail auf Englisch", "German"),
        ("6:15", ""),
        ("ok", ""),
        ("Quelle est la capitale de la France ?", ANOTHER),
        ("Wat is de hoofdstad van Nederland?", ANOTHER),
        ("Что это?", ANOTHER),
        ("Translate this: Der Hund ist auf dem Tisch und die Katze auch.", ANOTHER),
    ],
)
def test_the_small_words_of_a_message_tell_its_language(text, language):
    assert written_in(text) == language


def asked(talk, number: int, text: str) -> list[str]:  # noqa: F811 - the fixture's value
    """What the AI hears with this message, line by line."""
    talk.ask(f"question-{number}", text)
    return lines(talk.sent[-1])


def test_each_message_comes_with_its_language_and_the_talk_before_it_stays_the_same(talk):  # noqa: F811
    before = []
    for number, (text, says) in enumerate(
        [
            ("What is this?", "Write your answer in English, the language of this message"),
            ("Und was sitzt auf dem Blatt?", "Write your answer in German, the language of this message"),
            ("6:15", "too short to tell, write in German"),
            ("Où est la gare, et le train ?", "Write your answer in the language of this message"),
            ("7:30", "too short to tell, write in the language they wrote in before"),
        ]
    ):
        heard = asked(talk, number, text)
        said = [json.loads(each) for each in heard]
        message, line = next(each for each in reversed(said) if each["role"] == "user"), said[-1]
        assert message["text"] == text
        assert line["role"] == "system", "the last word, also after how it looks"
        assert says in line["text"]
        assert "unless they asked for another" in line["text"]
        assert heard[: len(before)] == before
        before = heard


def test_the_first_word_of_a_talk_that_tells_none_is_answered_in_english(talk):  # noqa: F811
    assert "too short to tell, write in English" in asked(talk, 1, "ok")[-1]


def test_a_german_name_in_an_english_message_does_not_ask_for_a_german_answer(talk):  # noqa: F811
    """hz itself said “write your answer in German” beside “Call Müller tomorrow”."""
    for number, text in enumerate(["Call Müller tomorrow", "Müller: call him"]):
        assert "Write your answer in English" in asked(talk, number, text)[-1]


@pytest.mark.parametrize("text", ["Call (Müller)", "Müller invoice", "Erstelle Übersicht", "Neue Aufträge"])
def test_where_only_letters_like_ue_speak_no_language_is_named(talk, text):  # noqa: F811
    """They are in German words and in names: named, either language was wrong for half of these."""
    heard = asked(talk, 1, text)[-1]
    assert "in the language of this message" in heard
    assert "German" not in heard
    assert "English" not in heard
    assert "too short to tell, write in the language they wrote in before" in asked(talk, 2, "6:15")[-1]
    assert "the language your person last wrote to you in" in woken_in(talk.crud, talk.session)


def test_a_name_alone_goes_on_in_the_language_before_it(talk):  # noqa: F811
    asked(talk, 1, "Who is it?")
    heard = asked(talk, 2, "Müller")[-1]
    assert "too short to tell, write in the language they wrote in before" in heard
    assert "German" not in heard


def test_who_is_woken_writes_as_its_person_last_wrote_to_it(talk):  # noqa: F811
    crud, session = talk.crud, talk.session
    assert "notification too, in English, unless your person" in woken_in(crud, session)
    crud.accept(session, MessageRequest(request_id="one", text="Schau bitte jeden Morgen nach dem Garten."))
    crud.accept(session, MessageRequest(request_id="two", text="ok"))
    assert "notification too, in German, unless your person" in woken_in(crud, session)


def test_only_a_german_message_comes_with_how_to_speak_german(talk):  # noqa: F811
    """In the instructions that every turn hears, that one line drew Haiku into German."""
    assert "German" not in ANSWERING
    assert "“du”" not in asked(talk, 1, "What is this?")[-1]
    assert DU.strip() in asked(talk, 2, "Was ist das?")[-1]
    assert DU.strip() in asked(talk, 3, "What is this? Please say it in German.")[-1]


@pytest.mark.parametrize(("pasted", "language"), [("m" * 200_000, "German"), ("m" * 200_000 + "ß", "German")])
def test_a_long_pasted_word_is_looked_at_once(pasted, language):
    """From each of its letters on it took over half a minute; the limit of a test's time holds it."""
    assert written_in(f"Schau bitte nach dem Garten {pasted}") == language


@pytest.mark.parametrize("mark", ["„", "“", "«", "\n"])
def test_a_long_run_of_open_quotes_or_blank_lines_is_read_once(mark):
    start = time.process_time()
    assert written_in(f"{mark * 200_000}What is this?") == "English"
    assert time.process_time() - start < 0.5
