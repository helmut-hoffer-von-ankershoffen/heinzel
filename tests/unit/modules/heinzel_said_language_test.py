"""A short German wish has a German line of hz above its answer, also as the first word to a Heinzel."""

import pytest

from heinzel.modules.heinzel._said_language import _wished_in

pytestmark = pytest.mark.unit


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
