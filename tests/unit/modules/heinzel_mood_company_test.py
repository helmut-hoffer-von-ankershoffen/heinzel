"""Company makes a Heinzel happy, and a whole day without any bores it, from the records (ADR 0221). All is made up."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import SessionWriter
from heinzel.modules.heinzel import _mood_company, _mood_journal
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._crew import Crew as Everybody
from heinzel.modules.heinzel._mood import Happened, HeinzelMood
from heinzel.modules.heinzel._mood_journal import MOOD, mood_changed, mood_in, mood_told
from heinzel.modules.heinzel._session_models import MessageRequest
from tests.unit.modules.heinzel_change_test import BRIEF
from tests.unit.modules.heinzel_message_test import crew  # noqa: F401 - a fixture

pytestmark = pytest.mark.unit
SOON = timedelta(minutes=1)


def mood(crew, name: str, after: timedelta = SOON, **more) -> HeinzelMood:  # noqa: F811
    with crew.user.local("cli"):
        return mood_in(crew.crud, crew.ids[name], datetime.now(UTC) + after, **{"asked": True, "talking": True} | more)


def facts(of: HeinzelMood) -> list[tuple[str, str]]:
    return [(each.kind, each.title) for each in of.facts]


def test_an_answered_message_makes_both_happy_and_an_unanswered_one_nobody(crew) -> None:  # noqa: F811
    crew.make("Nele")
    crew.make("Birk")
    with crew.user.local("cli"):
        asked = crew.write("Helmi", "Nele", "When do you water?", own_word=True)
        crew.write("Helmi", "Birk", "The bulbs are in.")
    assert facts(mood(crew, "Nele")) == []
    with crew.user.local("cli"):
        crew.write("Nele", "Helmi", "At six.", answers=asked.message_id)
        crew.write("Nele", "Helmi", "And at noon.", answers=asked.message_id)
    assert (mood(crew, "Nele").mood, facts(mood(crew, "Nele"))) == ("happy", [("exchanged", "Helmi")])
    assert (mood(crew, "Helmi").mood, facts(mood(crew, "Helmi"))) == ("happy", [("exchanged", "Nele")])
    assert mood(crew, "Birk").mood == "calm"
    assert mood(crew, "Nele", timedelta(hours=25)).mood == "bored"


def test_a_talk_makes_it_happy_from_the_next_question_on(crew) -> None:  # noqa: F811
    crew.minds["Helmi"] = lambda _: "Good."
    before = mood(crew, "Helmi", timedelta(days=3), talking=False)
    assert before.mood == "bored"
    crew.says("Good morning")
    assert (mood(crew, "Helmi").mood, facts(mood(crew, "Helmi"))) == ("happy", [("talked", "")])
    with crew.user.local("cli"):
        first = mood_told(crew.crud, crew.helmi)
        assert mood_changed(crew.crud, crew.helmi, []) is None  # its rules say that, so no talk pays for a line
        assert mood_changed(crew.crud, crew.helmi, ["How you are: a bit bored"]) == first
    crew.says("How are you?")
    with crew.user.local("cli"):
        assert mood_told(crew.crud, crew.helmi) == first  # the same words, so nothing new stands in the talk
    assert "a talk with the person, today" in first


@pytest.mark.parametrize("before", [[], ["How you are: a bit bored"]])
def test_a_question_goes_through_the_records_once(crew, monkeypatch, before) -> None:  # noqa: F811
    """Also where it hears how it is and how it was until this message."""
    crew.minds["Helmi"] = lambda _: "Good."
    crew.says("Good morning")
    looks, real = list[int](), _mood_journal.happened_in
    monkeypatch.setattr(_mood_journal, "happened_in", lambda *a: (looks.append(1), real(*a))[1])
    with crew.user.local("cli"):
        mood_changed(crew.crud, crew.helmi, before)
    assert looks == [1]


def writes(crew, monkeypatch, after: timedelta) -> datetime:  # noqa: F811
    """Its person writes to Helmi so much later, and it answers right now; that moment."""
    real, moment = SessionWriter.append, datetime.now(UTC) + after

    def later(writer, *args, **more):
        clock, writer.store.clock = writer.store.clock, lambda: moment
        try:
            return real(writer, *args, **more)
        finally:
            writer.store.clock = clock

    monkeypatch.setattr(SessionWriter, "append", later)
    with crew.user.local("cli"):
        crew.crud.accept(crew.helmi, MessageRequest(request_id="ask-1", text="How are you?"))
    crew.crud.clock = lambda: moment + SOON
    return moment + SOON


def heard(line: str) -> dict[str, str]:
    """What it is told of its mood."""
    return json.JSONDecoder().raw_decode(line.removeprefix(MOOD))[0]


def test_the_message_it_answers_ends_a_boredom_that_it_may_still_tell_of(crew, monkeypatch) -> None:  # noqa: F811
    writes(crew, monkeypatch, timedelta(days=3))
    with crew.user.local("cli"):
        told = mood_changed(crew.crud, crew.helmi, [])
    assert told is not None
    assert heard(told)["you_are"] == "happy: a talk with the person, today"
    assert heard(told)["until_this_message"].startswith(
        "a bit bored: nothing has happened and nobody has written since"
    )
    assert "over now" in told
    assert "one idea" in told


@pytest.mark.parametrize(
    ("after", "around", "until"),
    [(timedelta(days=3), [], "a bit bored"), (timedelta(hours=1), ["mac-busy"], "a bit restless")],
)
def test_in_one_turn_every_place_says_the_same_mood(crew, monkeypatch, after, around, until) -> None:  # noqa: F811
    """Asked how it is, Ida heard “restless” in front, while the list and heinzel_read said “happy”."""
    now = writes(crew, monkeypatch, after)
    monkeypatch.setattr(_mood_journal, "around", lambda _: [Happened(kind, now) for kind in around])
    with crew.user.local("cli"):
        front = heard(mood_told(crew.crud, crew.helmi))
        itself = Everybody(crew.journal, crew.helmi, kernel=crew.kernel)
        read = itself.whole(itself.others.one(crew.helmi)).said["mood"]
        [row] = [each for each in crew.crud.listing().sessions if each.session_id == crew.helmi]
    assert front["you_are"] == read
    assert read.split(":")[0] == row.mood.mood == "happy"
    assert front["until_this_message"].startswith(until)


def test_one_that_was_calm_until_this_message_hears_nothing_new(crew, monkeypatch) -> None:  # noqa: F811
    writes(crew, monkeypatch, timedelta(hours=1))
    with crew.user.local("cli"):
        assert mood_changed(crew.crud, crew.helmi, []) is None


def test_a_paused_one_and_a_new_one_are_not_bored(crew) -> None:  # noqa: F811
    nele = crew.make("Nele", BRIEF)
    assert mood(crew, "Nele", timedelta(hours=5)).mood == "calm"
    assert mood(crew, "Nele", timedelta(days=2)).mood == "bored"
    with crew.user.local("cli"):
        crew.journal.update(nele, BRIEF.job_id, {}, Author(), paused=True)
    assert mood(crew, "Nele", timedelta(days=2)).mood == "calm"


def test_twenty_faces_read_the_messages_once(crew, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    crew.make("Nele")
    with crew.user.local("cli"):
        crew.write("Helmi", "Nele", "Good morning", own_word=True)
    read = list[int]()
    real = _mood_company._read
    monkeypatch.setattr(_mood_company, "_read", lambda facts: read.append(1) or real(facts))
    for _ in range(20):
        mood(crew, "Nele")
    assert len(read) <= 1
    with crew.user.local("cli"):
        crew.write("Helmi", "Nele", "Are you there?", own_word=True)
    mood(crew, "Nele")
    assert len(read) >= 1
