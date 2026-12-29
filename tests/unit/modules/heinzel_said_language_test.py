"""A short German wish has a German line of hz above its answer, also as the first word to a Heinzel."""

from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel import _said_language
from heinzel.modules.heinzel._answered_in import answer_language
from heinzel.modules.heinzel._said_language import _wished_in
from heinzel.modules.heinzel._session_models import MessageRequest
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.mark.parametrize(
    "wish",
    [
        "Rasier dich.",
        "Zieh rote Stiefel an.",
        "Haare schwarz färben",
        "Hut ab!",
        "Grüne Hose",
        "Brille ab",
        "Bart ab",
        "Setz einen blauen Hut auf",
    ],
)
def test_a_short_german_wish_is_german(wish):
    assert _wished_in(wish) == "German"


@pytest.mark.parametrize(
    "wish", ["Shave.", "Red boots", "Hat off!", "Take off your hat", "Dye your hair black", "Braids"]
)
def test_a_short_english_wish_is_english(wish):
    assert _wished_in(wish) == "English"


@pytest.mark.parametrize("words", ["6:15", "hello", "Hello Helmi", "Hell yes", "alto", "langley", "rotor"])
def test_what_names_no_language_leaves_it_to_the_message_before(words):
    """“hello” was once a light colour in German, so hz spoke German in English talks."""
    assert _wished_in(words) != "German"


@pytest.mark.parametrize(
    "wish",
    [
        "Strohhut!",
        "Sei schlank.",
        "Stiefel in Lila",
        "Sei alt.",
        "Vollbart",
        "Karos",
        "Sei rund.",
        "Kariert",
        "Gestreift!",
        "Glatze",
        "Werd erwachsen",
        "Rothaarig",
        "Wie vorher",
        "Lange Zöpfe",
        "Karierte Hemden",
    ],
)
def test_the_words_of_a_look_tell_german(wish):
    assert _wished_in(wish) == "German"


@pytest.mark.parametrize("wish", ["Be round.", "Be a baby", "Checks!", "Straw hat", "Slim", "Peaked cap", "Stripes"])
def test_the_words_of_a_look_tell_english(wish):
    assert _wished_in(wish) == "English"


@pytest.mark.parametrize("wish", ["Baby!", "Orange", "Super!", "ok", "rotate", "Helga", "Anton"])
def test_a_word_of_both_languages_or_none_tells_nothing(wish):
    assert not _wished_in(wish)


def wrote(crew, text):  # noqa: F811
    with crew.helga.user.local("cli"):
        crew.helga.crud.accept(crew.helga.session, MessageRequest(request_id=f"said-{len(text)}", text=text))
    return crew.tools(text)


def test_an_english_wish_after_a_german_one_has_an_english_line(crew):  # noqa: F811
    wrote(crew, "Setz bitte eine blaue Mütze auf.")("heinzel_change", look={"hat": "blue"})
    tools = wrote(crew, "Be round.")
    tools("heinzel_change", look={"build": "round"})
    assert tools.answers() == "Helga looks different now: round."


def test_a_wish_that_tells_no_language_goes_by_the_message_before(crew):  # noqa: F811
    wrote(crew, "Setz bitte eine blaue Mütze auf.")
    tools = wrote(crew, "Baby!")
    tools("heinzel_change", look={"age": "baby"})
    assert "Helga sieht jetzt anders aus: ein Baby, ohne Hut, blondes Haar." in tools.answers("OK.")


def test_and_when_nobody_has_said_a_word_by_the_answer_of_the_ai(crew, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_said_language, "_wrote", lambda *_: iter(()))
    monkeypatch.setattr(
        _said_language, "JobJournal", lambda _: SimpleNamespace(standing=lambda _: SimpleNamespace(role=""))
    )
    tools = crew.tools("Baby!")
    tools("heinzel_change", look={"age": "baby"})
    assert tools.answers("Jetzt bin ich ein Baby.") == (
        "Helga sieht jetzt anders aus: ein Baby, ohne Hut, blondes Haar.\n\nJetzt bin ich ein Baby."
    )
    assert (
        tools.answers("Now I am a baby.")
        == "Helga looks different now: a baby, no hat on, blond hair.\n\nNow I am a baby."
    )
    assert tools.answers("OK.").startswith("Helga looks different now: a baby, no hat on, blond hair.")


@pytest.fixture
def first_words(monkeypatch):
    """Nobody has said a word to her yet, and nothing says what she is there for."""
    monkeypatch.setattr(_said_language, "_wrote", lambda *_: iter(()))
    nothing = SimpleNamespace(standing=lambda _: SimpleNamespace(role=""))
    monkeypatch.setattr(_said_language, "JobJournal", lambda _: nothing)


@pytest.mark.usefixtures("first_words")
@pytest.mark.parametrize(
    "wish",
    [
        "Rasieren!",
        "Glatt rasiert",
        "Bartlos",
        "Umziehen!",
        "Verkleiden!",
        "Neues Aussehen",
        "Andere Klamotten",
        "Anderes Outfit",
        "Schicker!",
        "Abnehmen!",
        "Getupft",
        "Kleinkind",
        "Lederhose",
        "Halstuch",
        "Cool!",
        "Montags",
        "Sprich in Reimen",
    ],
)
@pytest.mark.parametrize("answer", ["Erledigt.", "Fertig!", "Gern.", "So gefällt es mir."])
def test_a_wish_that_no_list_has_goes_by_the_answer(crew, wish, answer):  # noqa: F811
    tools = crew.tools(wish)
    tools("heinzel_change", look={"hat": "blue"})
    assert tools.answers(answer).startswith("Helga sieht jetzt anders aus: ")


@pytest.mark.usefixtures("first_words")
@pytest.mark.parametrize(
    ("wish", "answer", "arguments", "line"),
    [
        ("Rosa", "I am called Rosanna now.", {"new_name": "Rosanna"}, "is called Rosanna now"),
        ("Name: Rosa Zwei", "Ich heiße jetzt Rosa Zwei.", {"new_name": "Rosa Zwei"}, "heißt jetzt Rosa Zwei"),
        ("Tag garden", "Done.", {"tags": ["garden"]}, "goes by these tags now: garden"),
        ("Stichworte: Garten", "Erledigt.", {"tags": ["garten"]}, "hat jetzt diese Stichworte: garten"),
        (
            "Sprich in Reimen",
            "Das mach ich gern, ich reime von nah und fern.",
            {"role": "Reimt."},
            "ist jetzt für anderes da",
        ),
        (
            "Garten!",
            "Ich kümmere mich ab jetzt um den Garten.",
            {"role": "Pflegt den Garten."},
            "ist jetzt für anderes da",
        ),
        ("Tierfreund", "Alles klar.", {"role": "Liebt Tiere."}, "ist jetzt für anderes da"),
        ("Rhyme time", "From now on I rhyme.", {"role": "Speaks in rhymes."}, "is there for something else now"),
    ],
)
def test_every_line_of_hz_goes_by_the_answer(crew, wish, answer, arguments, line):  # noqa: F811
    tools = crew.tools(wish)
    tools("heinzel_change", **arguments)
    said = tools.answers(answer)
    assert line in said
    assert said.count(line) == 1


LOOKS_OF_BOTH = ["Ändere deinen Look", "Neuer Look", "Look ändern", "Cooler Look!", "Baby Look", "Oma-Look"]


@pytest.mark.usefixtures("first_words")
@pytest.mark.parametrize("wish", LOOKS_OF_BOTH)
def test_the_word_look_is_german_as_well(crew, wish):  # noqa: F811
    tools = crew.tools(wish)
    tools("heinzel_change", look={"hat": "blue"})
    assert tools.answers("Erledigt.").startswith("Helga sieht jetzt anders aus: ")


@pytest.mark.parametrize("wish", LOOKS_OF_BOTH)
def test_also_after_a_german_message(crew, wish):  # noqa: F811
    wrote(crew, "Setz bitte eine blaue Mütze auf.")
    tools = wrote(crew, wish)
    tools("heinzel_change", look={"hat": "red"})
    assert tools.answers("Erledigt.").startswith("Helga sieht jetzt anders aus: ")


@pytest.mark.usefixtures("first_words")
def test_the_line_of_a_job_goes_by_the_answer_too(crew):  # noqa: F811
    tools = crew.tools("Garten!")
    tools("heinzel_change", task="Gieß die Blumen.")
    said = tools.answers("Ich kümmere mich ab jetzt um den Garten.")
    assert said.startswith("Helga macht jetzt etwas anderes: „Gieß die Blumen.“")


@pytest.mark.usefixtures("first_words")
@pytest.mark.parametrize(
    ("answer", "line"),
    [
        ("Erledigt.", "Rückgängig gemacht: Helga hat wieder keine Stichworte."),
        ("Done.", "Undone: Helga has no tags again."),
    ],
)
def test_so_does_the_line_of_an_undo(crew, answer, line):  # noqa: F811
    crew.tools("Tag garden")("heinzel_change", tags=["garden"])
    tools = crew.tools("Undo")
    tools("heinzel_change", undo="last")
    assert line in tools.answers(answer)


def test_a_talk_goes_on_in_its_language_after_many_words_that_tell_none(crew):  # noqa: F811
    wrote(crew, "Setz bitte eine blaue Mütze auf.")
    for word in ("Yo", "Mia", "Baby", "Blond", "Winter", "Cool Mia"):
        wrote(crew, word)
    tools = crew.tools("Baby!")
    tools("heinzel_change", look={"age": "baby"})
    assert tools.answers("OK.").startswith("Helga sieht jetzt anders aus: ")


@pytest.mark.parametrize(
    ("answer", "language"),
    [
        ("Erledigt.", "German"),
        ("Done!", "English"),
        ("OK.", ""),
        ("\N{THUMBS UP SIGN}", ""),
        ("Voilà, c'est fait.", ""),
        ("Now I am a baby.", "English"),
    ],
)
def test_what_an_answer_tells(answer, language):
    assert answer_language(answer) == language
