"""What the messages' records say is remembered: more old messages cost no more, and nothing is ever missed."""

import time
from datetime import timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _message_journal, _message_tools, _message_wakes
from heinzel.modules.heinzel._message_journal import MessageFacts, MessageJournal
from heinzel.modules.heinzel._message_memory import MessageMemory
from heinzel.modules.heinzel._note_folder import NoteFolder
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._topics import Topics
from heinzel.testing import process_hang
from tests.unit.modules.heinzel_message_test import Crew, answers, asks, crew  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def anew(crew: Crew, monkeypatch, **more) -> MessageFacts:  # noqa: F811
    """What the records say to somebody who has never read them."""
    with monkeypatch.context() as fresh:
        fresh.setattr(_message_journal, "MEMORY", MessageMemory())
        return MessageJournal(crew.crud).facts(**more)


def said(facts: MessageFacts) -> list[object]:
    """All of it, to compare."""
    linked = {at: those.those() for at, those in facts.linked.items()}
    unread = {who: keys for who, keys in facts.unread.items() if keys}
    between = facts.leaving, facts.said_here, facts.to_bring, {who: each for who, each in facts.untold.items() if each}
    return [facts.written, facts.reached, facts.woken, facts.slept, facts.held, facts.heard_by, linked, unread, between]


@pytest.fixture
def garden(crew: Crew):  # noqa: F811
    """Nele answers whoever asks her."""
    crew.make("Nele")
    crew.minds = {"Helmi": asks(["Nele"], "How are the beds?"), "Nele": answers("The beds are watered.")}
    return crew


def test_one_question_costs_the_same_after_hundreds_of_messages(garden, monkeypatch):
    real, seen = MessageFacts.apply, list[str]()
    monkeypatch.setattr(MessageFacts, "apply", lambda self, event, at: (seen.append(at), real(self, event, at))[1])
    garden.says("Ask Nele.")
    garden.settle()
    for each in range(150):
        garden.messages.write(garden.at("Nele"), [garden.at("Helmi")], f"Bed {each} is done.")
    garden.messages.facts()
    [journal] = garden.messages.months_to_watch()[:1]
    store = _message_journal.message_store(garden.crud)
    before = len(store.read(journal).events)
    seen.clear()
    garden.says("Ask Nele again.")
    garden.settle()
    assert 0 < len(seen) == len(store.read(journal).events) - before  # each new record once, and none of the old ones


def test_what_is_remembered_is_what_the_records_say(garden, monkeypatch):
    garden.says("Ask Nele.")
    garden.settle()
    garden.messages.write(garden.at("Nele"), [garden.at("Helmi")], "In the garden.", topics=["garden"])
    garden.messages.hold(garden.ids["Nele"], "Not now", garden.crud.clock() + timedelta(hours=1))
    assert said(garden.messages.facts()) == said(anew(garden, monkeypatch))
    assert said(garden.messages.facts(everything=True)) == said(anew(garden, monkeypatch, everything=True))


def test_what_was_handed_out_stays_as_it_was(garden, monkeypatch):
    garden.write("Nele", "Helmi", "One.")
    before = garden.messages.facts()
    one, stood = said(before), said(anew(garden, monkeypatch))
    [first] = before.written
    garden.write("Nele", "Helmi", "Two.")
    garden.messages.read(garden.helmi, [first])
    assert one == said(before) == stood
    assert [each.key for each in before.news(garden.helmi)] == [first]
    assert first not in {each.key for each in garden.messages.facts().news(garden.helmi)}


def test_a_message_of_the_next_month_goes_on_with_the_last(garden, monkeypatch):
    garden.write("Nele", "Helmi", "The last of this month.")
    garden.messages.facts()
    soon = garden.crud.clock().replace(day=1) + timedelta(days=33)
    monkeypatch.setattr(garden.crud, "clock", lambda: soon)
    garden.write("Nele", "Helmi", "The first of the next.")
    assert len(garden.messages.facts().news(garden.helmi)) == 2
    assert said(garden.messages.facts()) == said(anew(garden, monkeypatch))


def test_a_damaged_journal_is_said_and_never_passed_over(garden):
    garden.write("Nele", "Helmi", "One.")
    garden.messages.facts()
    [file] = _message_journal.message_store(garden.crud).root.glob("messages-*/session.jsonl")
    file.write_text(file.read_text(encoding="utf-8").replace("Nele", "Lumi"), encoding="utf-8")
    for _ in range(2):
        with pytest.raises(HeinzelError, match="is damaged"):
            garden.messages.facts()


def test_whoever_waits_hears_the_answer_the_moment_it_is_written(garden, monkeypatch):
    monkeypatch.setattr(_message_tools, "LOOK", process_hang())
    monkeypatch.setattr(_message_tools, "WAIT", timedelta(seconds=process_hang()))
    began = time.monotonic()
    assert "The beds are watered." in garden.says("Ask Nele.")
    assert time.monotonic() - began < process_hang()


def test_a_message_wakes_at_once_and_one_right_behind_another_waits_for_more(garden, monkeypatch):
    waited = list[float]()
    monkeypatch.setattr(_message_wakes, "COLLECT", 2.0)
    monkeypatch.setattr(_message_wakes.time, "sleep", waited.append)
    garden.minds["Nele"] = lambda _: "I have read it."
    garden.write("Helmi", "Nele", "One.")
    assert not garden.wakes._comes_in_a_row(garden.ids["Nele"])
    garden.write("Helmi", "Nele", "Two.")
    assert garden.wakes._comes_in_a_row(garden.ids["Nele"])
    assert not garden.wakes._comes_in_a_row(garden.helmi)
    garden.wakes.look([garden.ids["Nele"]])
    garden.settle()
    assert waited.count(2.0) == 1
    assert [name for name, _ in garden.heard] == ["Nele"], "one turn for both"


@pytest.mark.parametrize("many", [2, 30])
def test_a_list_of_many_topics_walks_through_the_notes_no_more_often(garden, monkeypatch, many):
    garden.services[SessionCrud] = garden.crud
    for each in range(many):
        garden.messages.write(garden.at("Helmi"), [], "It is written there.", topics=[f"bed{each}"])
    for name in ("Nele", "Helmi"):
        Topics(garden.kernel).follow(garden.ids[name], "bed0", at_once=name == "Nele")
    real, walks = NoteFolder.files, list[int]()
    monkeypatch.setattr(NoteFolder, "files", lambda self: (walks.append(1), real(self))[1])
    found = {each.topic: each for each in Topics(garden.kernel).all().topics}
    assert len(walks) <= 4
    assert len(found) == many
    assert {(each.name, each.at_once) for each in found["bed0"].followers} == {("Nele", True), ("Helmi", False)}
    assert (found["bed1"].messages, found["bed1"].followers) == (1, [])
