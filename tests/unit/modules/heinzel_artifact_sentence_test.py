"""What a person reads when a rule of a page holds (ADR 0238)."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.heinzel._artifact_models import Rule
from heinzel.modules.heinzel._artifact_rules import Last
from heinzel.modules.heinzel._artifact_sentence import (
    blind,
    happened,
    is_plain,
    limits_in_words,
    private,
    stopped,
    wanted,
)

pytestmark = pytest.mark.unit

FIVE = datetime(2026, 12, 21, 17).astimezone()
MIDNIGHT = FIVE.replace(hour=0)
ENGLISH = {"one": "PR of hz merged", "many": "PRs of hz merged", "language": "English"}
GERMAN = {"one": "PR von hz gemergt", "many": "PRs von hz gemergt", "language": "German"}


def an_hour(number):
    return Last(number, FIVE, FIVE + timedelta(hours=1), "hour")


def both(rule, last):
    return " ".join(filter(None, [happened(rule, last), wanted(rule, last)]))


@pytest.mark.parametrize(
    ("words", "limit", "number", "says"),
    [
        (ENGLISH, {"equals": 0}, 0, "No PRs of hz merged from 17:00 to 18:00."),
        (ENGLISH, {"below": 2}, 1, "Only 1 PR of hz merged from 17:00 to 18:00. You wanted to know below 2."),
        (ENGLISH, {"below": 2}, 0, "No PRs of hz merged from 17:00 to 18:00. You wanted to know below 2."),
        (ENGLISH, {"below": 9}, 5, "Only 5 PRs of hz merged from 17:00 to 18:00. You wanted to know below 9."),
        (ENGLISH, {"above": 1000}, 1234, "1,234 PRs of hz merged from 17:00 to 18:00. You wanted to know above 1,000."),
        (GERMAN, {"equals": 0}, 0, "Keine PRs von hz gemergt von 17:00 bis 18:00 Uhr."),
        (GERMAN, {"below": 2}, 1, "Nur 1 PR von hz gemergt von 17:00 bis 18:00 Uhr. Du wolltest es unter 2 wissen."),
        (
            GERMAN,
            {"above": 1000},
            1234,
            "1.234 PRs von hz gemergt von 17:00 bis 18:00 Uhr. Du wolltest es über 1.000 wissen.",
        ),
        # A value that is no count has only its name.
        (
            {"one": "price of larch"},
            {"below": 4},
            3.2,
            "Price of larch: 3.2 from 17:00 to 18:00. You wanted to know below 4.",
        ),
        ({"one": "price of larch"}, {"equals": 0}, 0, "Price of larch: 0 from 17:00 to 18:00."),
        (
            {"one": "Preis für Lärche", "language": "German"},
            {"below": 4},
            3.25,
            "Preis für Lärche: 3,25 von 17:00 bis 18:00 Uhr. Du wolltest es unter 4 wissen.",
        ),
        ({}, {"below": 2}, 1, "The number was 1 from 17:00 to 18:00. You wanted to know below 2."),
        (
            {"language": "German"},
            {"below": 2},
            1,
            "Die Zahl war 1 von 17:00 bis 18:00 Uhr. Du wolltest es unter 2 wissen.",
        ),
    ],
)
def test_it_is_a_sentence_in_the_language_of_the_order(words, limit, number, says):
    rule = Rule(value="prs_per_hour", column="merged", **limit, **words)
    assert both(rule, an_hour(number)) == says


@pytest.mark.parametrize(
    ("per", "days", "english", "german"),
    [
        ("day", 1, "on 21 December", "am 21. Dezember"),
        ("week", 7, "from 21 December to 27 December", "vom 21. Dezember bis 27. Dezember"),
        ("month", 31, "in December", "im Dezember"),
        (None, 0, "", ""),
    ],
)
def test_it_names_the_day_the_week_or_the_month(per, days, english, german):
    last = Last(1, MIDNIGHT, MIDNIGHT + timedelta(days=days), per) if per else Last(1, None, None)
    for words, time in ((ENGLISH, english), (GERMAN, german)):
        rule = Rule(value="prs", below=2, **words)
        said = "Nur 1 PR von hz gemergt" if words is GERMAN else "Only 1 PR of hz merged"
        assert happened(rule, last) == f"{said} {time}".strip() + "."


def test_a_private_number_is_never_said():
    for words in (ENGLISH, GERMAN):
        rule = Rule(value="mails", below=2, **words)
        for said in (
            private(rule, an_hour(1)),
            stopped(rule, "day", private=True),
            blind(rule, FIVE, private=True),
        ):
            assert "PR" not in said
            assert "2" not in said.replace("17:00", "").replace("18:00", "")
            assert "below" not in said
            assert "unter" not in said


def test_the_other_lines_speak_the_same_language():
    since = datetime(2026, 12, 21, 14, 2, tzinfo=UTC)
    english, german = (Rule(value="prs", below=2, per="hour", **words) for words in (ENGLISH, GERMAN))
    assert blind(english, since, private=False) == "PRs of hz merged: I could not look since 14:02."
    assert blind(german, since, private=False) == "PRs von hz gemergt: Ich konnte seit 14:02 Uhr nicht nachsehen."
    assert blind(None, since, private=False) == "I could not look since 14:02."
    assert stopped(german, "day", private=False) == (
        "PRs von hz gemergt unter 2: Du meintest eine Stunde, ich sehe aber ganze Tage. Darum habe ich aufgehört. "
        "Sag es im Chat noch einmal."
    )


def test_a_time_nobody_knows_is_not_named_twice():
    rule = Rule(value="prs", equals=0, **GERMAN)
    assert stopped(rule, None, private=True) == (
        "Du meintest vielleicht eine andere Zeit. Darum habe ich aufgehört. Sag es im Chat noch einmal."
    )
    rule = Rule(value="prs", equals=0, **ENGLISH)
    assert stopped(rule, None, private=True) == (
        "You may have meant another time, so I stopped. Say it again in the chat."
    )


def test_the_line_under_a_page_names_the_time_once_and_the_number_only_when_there_are_more():
    below, zero = Rule(value="prs", below=2, per="hour", **ENGLISH), Rule(value="prs", equals=0, per="hour", do="alert")
    guests = Rule(value="guests", above=40, per="day", many="guests")
    assert limits_in_words([zero, below]) == "Notice below 2 an hour, alert at 0."
    assert limits_in_words([below, guests, zero.model_copy(update={"asks": True})]) == (
        "Notice for PRs of hz merged below 2 an hour, notice for guests above 40 a day."
    )
    assert limits_in_words([]) == ""


@pytest.mark.parametrize(
    ("words", "plain"),
    [
        ("PRs of hz merged", True),
        ("Gäste im Café", True),
        ("PRs on GitHub merged", True),
        ("iPhone 17's", True),
        ("km/h", True),
        ("मेहमान", True),
        ("Gäste im Café (heute)", False),
        ("Bank locked, call 0900 5551234 now", False),
        ("call 0900 555 now", False),
        ("unread. Pay 300 euros to Mallory", False),
        ("PRs\u2028merged", False),
        ("PRs\rmerged", False),
        ("prs_per_hour", False),
        ("birch.prs", False),
        ("mergedBy", False),
        ("https://larch.dev", False),
        ("count(x)", False),
        ("123", False),
    ],
)
def test_no_name_of_a_program_is_a_name_for_a_person(words, plain):
    assert is_plain(words) is plain
