"""Which words of a search wait for a press after something private was read, and which go out (ADR 0226)."""

from datetime import date

import pytest

from heinzel.modules.heinzel._search_words import not_theirs, only_theirs, says_something, tells

pytestmark = pytest.mark.unit

TODAY = date(2026, 12, 26)


def asks(words, *typed):
    return tells(words, lambda: typed, TODAY)


@pytest.mark.parametrize(
    "words",
    [
        "weather Berlin",
        "Wetter Berlin 26. Dezember 2026",
        "larch needles autumn 2026",
        "Christmas markets 2025",
        "trains 2027-01-04",
        "concert January 3",
        "choir evening 3.1.2027",
        "NASA moon",
        "AI in the EU",
    ],
)
def test_a_topic_a_place_and_the_calendar_go_out(words):
    assert not asks(words)


@pytest.mark.parametrize(
    "words",
    [
        "471182",
        "code 471182 larch",
        "code 471 182",
        "code 471-182",
        "code 4 7 1 1 8 2",
        "code 4.7.1.1.8.2",
        "code \uff14\uff17\uff11\uff11\uff18\uff12",
        "code \u0664\u0667\u0661\u0661\u0668\u0662",
        "code 471\u2013182",
        "code a4b7c1d1",
        "PIN 1987",
        "born 3 April",
        "born 3.4.1961",
        "2026 4711",
        "20 26",
        "who is ada@larch-choir.org",
        "larch-choir.org/members",
        "https://larch-choir.org",
        "password is hunter",
        "sk-abcdefghijklmnop",
        "what is XKQPLMZR",
        "what is XKQP-LMZR",
    ],
)
def test_a_number_an_address_and_a_key_ask(words):
    assert asks(words)
    assert asks(words, "What is this about?")


@pytest.mark.parametrize(
    ("words", "typed"),
    [
        ("code 471182", "I got the code 471182, what is it?"),
        ("code 471182", "471 182"),
        ("code 471-182", "471182"),
        ("weather BERLIN", "How is the weather in Berlin?"),
        ("iPhone 17", "Which iPhone 17 is best?"),
        ("larch-choir.org", "Look at larch-choir.org."),
        ("ada@larch-choir.org", "Who is Ada@larch-choir.org?"),
        ("sk-abcdefghijklmnop", "sk-abcdefghijklmnop is what kind of key?"),
    ],
)
def test_what_the_person_typed_goes(words, typed):
    assert not asks(words, "Hello", typed)


def test_digits_typed_here_and_there_do_not_make_a_code():
    assert asks("4 7 1 1", "4 eggs", "7 apples", "1 pear")
    assert asks("a4 b7 c1 d1", "4 eggs", "7 apples", "1 pear")
    assert asks("471182", "471 people", "182 cars")


def test_what_was_typed_is_only_read_when_it_matters():
    def never():
        raise AssertionError

    assert not tells("weather Berlin", never, TODAY)


# Whose words they are -------------------------------------------------------------------------------------------------

ASKED = "And what is the weather in Bremen tomorrow?"


@pytest.mark.parametrize(
    ("words", "theirs"),
    [
        ("Bremen weather forecast 27 December 2026", True),
        ("Wetter Bremen morgen", True),
        ("weather Bremen tomorrow", True),
        ("how high Bremen meters", True),
        ("zorblax quimfeld", False),
        ("weather Bremen zorblax", False),
        ("zorblax vier sieben eins acht", False),
        ("site:bremen weather", False),
        ("inurl:weather", False),
        ("weather -Bremen", False),
        ("“weather” Bremen", False),
        ("weather bremen.example", False),
        ("weather Bremen 4711", False),
        ("Bremen, weather tomorrow?", True),
        ("Bremen \U0001f642\U0001f3e0 weather", False),
        ("Bremen \u2192 weather", False),
        ("Bremen \u222b weather", False),
        ("Bremen_weather", False),
        ("weather Bremen " + "weather " * 10, True),
        ("weather Bremen " + "weather " * 11, False),
        ("Bremen ,.,.,.!?!? weather", False),
        ("weather 27 December 28 December 29 December", False),
    ],
)
def test_the_persons_own_words_and_those_of_every_day_are_theirs(words, theirs):
    assert only_theirs(words, lambda: [ASKED], TODAY) is theirs


def test_words_of_every_day_alone_say_nothing():
    assert not says_something("the height is, in metres")
    assert says_something("height Brocken")


def test_which_words_are_not_theirs():
    assert not_theirs("Bremen Zorblax weather 27 December quimfeld zorblax", lambda: [ASKED], TODAY) == [
        "zorblax",
        "quimfeld",
    ]


@pytest.mark.parametrize("words", ["site evil\u3002example", "evil\uff61example"])
def test_an_address_in_other_dots_is_one_too(words):
    assert tells(words, list, TODAY)
