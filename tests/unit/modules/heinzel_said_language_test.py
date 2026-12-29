"""A short German wish has a German line of hz above its answer, also as the first word to a Heinzel."""

from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel import _said_language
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
