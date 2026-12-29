"""Company makes a Heinzel happy, and a whole day without any bores it, from the records (ADR 0221). All is made up."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.heinzel import _mood_company, _mood_journal
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._mood import HeinzelMood
from heinzel.modules.heinzel._mood_journal import mood_changed, mood_in, mood_told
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
def test_a_question_works_the_mood_out_once(crew, monkeypatch, before) -> None:  # noqa: F811
    crew.minds["Helmi"] = lambda _: "Good."
    crew.says("Good morning")
    looks, real = list[str](), _mood_journal.mood_in
    monkeypatch.setattr(_mood_journal, "mood_in", lambda *a, **how: (looks.append(a[1]), real(*a, **how))[1])
    with crew.user.local("cli"):
        mood_changed(crew.crud, crew.helmi, before)
    assert looks == [crew.helmi]


def test_the_message_it_answers_ends_a_boredom_that_it_may_still_tell_of(crew) -> None:  # noqa: F811
    with crew.user.local("cli"):
        crew.crud.accept(crew.helmi, MessageRequest(request_id="ask-1", text="How are you?"))
        told = mood_told(crew.crud, crew.helmi, datetime.now(UTC) + timedelta(days=3))
    assert "a bit bored: nothing has happened and nobody has written since" in told
    assert "it is over now" in told
    assert mood(crew, "Helmi", asked=False, talking=False).mood in {"happy", "asleep"}  # for the list at once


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
