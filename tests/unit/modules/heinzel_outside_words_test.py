"""An outside agent says six things in a task; the seventh waits for a word of the person (ADR 0247).

Everything in here is made up.
"""

import tempfile
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._outside_journal import OutsideJournal
from heinzel.modules.heinzel._outside_runs import OutsideTasks
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.services.session._outside_crew import ask, open_line
from heinzel.services.session._outside_tasks import MOST_WORDS
from tests.unit.modules.heinzel_outside_ask_test import CLAUDE, asks, press
from tests.unit.modules.heinzel_outside_cards_test import MAY, decide, reads, wants
from tests.unit.modules.heinzel_outside_test import NELE, Outside, outside  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ENOUGH = (
    "You have said 6 things in this task without a word of its person, so this one was not taken. Do not go on in a "
    "new task: tell the person what you need. This task goes on once they answer a card of it or write to Birch in hz"
)


@pytest.fixture
def quiet(outside, monkeypatch):  # noqa: F811
    """The desk, where the tasks are written down and none begins: only the words count here."""
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    return outside


def says(desk, task, times, agent=CLAUDE):
    for number in range(times):
        desk("task_say", agent, task=task, text=f"And number {number}?")


def refused(desk, task, agent=CLAUDE, **more):
    with pytest.raises(HeinzelError) as said:
        desk("task_say", agent, task=task, **{"text": "One more?", **more})
    return str(said.value)


def full(desk, agent=CLAUDE, **words):
    """A task of six words, the task itself among them."""
    task = desk("task_give", agent, **{"task": "Count the songs", "to": "Birch", **words})["task"]
    says(desk, task, MOST_WORDS - 1, agent)
    return task


def writes(desk, way="web-session", name="Birch", request="mine"):
    """Somebody writes to this Heinzel, and hz notes the way it came."""
    with desk.crew.user.local(way):
        desk.crew.crud.accept(
            desk.crew.ids[name], MessageRequest(request_id=request, text="Go on", when_busy="follow_up")
        )


def six_more(desk, task):
    """Exactly six more words are taken."""
    says(desk, task, MOST_WORDS)
    assert refused(desk, task) == ENOUGH


def test_six_words_are_taken_and_the_seventh_begins_nothing_and_stands_nowhere(outside):  # noqa: F811
    task = outside.done(CLAUDE, task="Count the songs", to="Birch")["task"]
    for _ in range(MOST_WORDS - 1):
        says(outside, task, 1)
        outside.settle()
    assert len(outside.crew.heard) == MOST_WORDS
    before = outside("task_look", CLAUDE, task=task)["tasks"]
    assert refused(outside, task, text="And the seventh?") == ENOUGH
    outside.settle()
    assert len(outside.crew.heard) == MOST_WORDS
    assert outside("task_look", CLAUDE, task=task)["tasks"] == before
    assert "seventh" not in str(outside.chat_of("Birch"))


def test_the_same_call_again_is_still_the_word_it_was(quiet):
    task = quiet("task_give", CLAUDE, task="Count the songs", to="Birch")["task"]
    says(quiet, task, MOST_WORDS - 2)
    sixth = {"task": task, "text": "And the sixth?", "request": "r6"}
    first = quiet("task_say", CLAUDE, **sixth)
    assert quiet("task_say", CLAUDE, **sixth) == first
    assert "something else already" in refused(quiet, task, request="r6")
    assert refused(quiet, task, request="r7") == ENOUGH
    writes(quiet)
    quiet("task_say", CLAUDE, task=task, text="One more?", request="r7")
    assert quiet("task_look", CLAUDE, task=task)["tasks"][0]["talk"][-1]["text"] == "One more?"


@pytest.mark.parametrize("yes", [True, False])
def test_an_answer_to_a_change_of_the_task_opens_six_more(outside, monkeypatch, yes):  # noqa: F811
    wants(outside, MAY)
    task = outside.done(CLAUDE, task="Write about May only", to="Birch")["task"]
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    says(outside, task, MOST_WORDS - 1)
    assert refused(outside, task) == ENOUGH
    decide(outside, yes=yes)
    six_more(outside, task)


@pytest.mark.parametrize("yes", [True, False])
def test_an_answer_to_whether_the_agent_may_hear_opens_six_more(outside, monkeypatch, yes):  # noqa: F811
    reads(outside, "Birch", "mail")
    task = outside.done(CLAUDE, task="When does the choir meet?", to="Birch")["task"]
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    says(outside, task, MOST_WORDS - 1)
    assert refused(outside, task) == ENOUGH
    press(outside, asks(outside)[0], yes=yes)
    six_more(outside, task)


def test_an_answer_to_a_card_of_another_task_opens_nothing_here(outside, monkeypatch):  # noqa: F811
    wants(outside, MAY)
    outside.done(NELE, task="Write about May only", to="Birch")
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    task = full(outside)
    decide(outside, yes=True)
    assert refused(outside, task) == ENOUGH


def test_whether_another_agent_may_hear_opens_nothing_here(outside, monkeypatch):  # noqa: F811
    reads(outside, "Birch", "mail")
    outside.done(NELE, task="When does the choir meet?", to="Birch")
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    task = full(outside)
    press(outside, asks(outside)[0], yes=True)
    assert refused(outside, task) == ENOUGH


@pytest.mark.parametrize("way", ["web-session", "web-device"])
def test_a_message_from_the_app_or_the_phone_opens_six_more(quiet, way):
    task = full(quiet)
    writes(quiet, way)
    six_more(quiet, task)


@pytest.mark.parametrize(
    ("way", "request_id"),
    [
        ("web-session", "link-1"),
        ("web-device", "share-1"),
        ("web-session", "data-answer-1"),
        ("web-session", "search-answer-1"),
        ("cli", "mine"),
        ("api-bearer", "mine"),
        ("self-chat", "mine"),
        ("daemon", "run-out-1"),
    ],
)
def test_what_the_person_did_not_write_in_the_app_themselves_opens_nothing(quiet, way, request_id):
    task = full(quiet)
    writes(quiet, way, request=request_id)
    assert refused(quiet, task) == ENOUGH


@pytest.mark.parametrize("kind", ["heinzel", "local-agent", "token"])
def test_what_an_agent_sent_in_the_persons_place_opens_nothing(quiet, kind):
    task = full(quiet)
    with calling(Caller(kind, "somebody")):
        writes(quiet)
    assert refused(quiet, task) == ENOUGH


def test_a_message_to_another_heinzel_opens_nothing_here(quiet):
    task = full(quiet)
    writes(quiet, name="Larch")
    assert refused(quiet, task) == ENOUGH


def test_what_the_person_wrote_before_the_task_adds_nothing(quiet):
    writes(quiet)
    assert refused(quiet, full(quiet)) == ENOUGH


def test_each_task_counts_for_itself(quiet):
    first = full(quiet)
    second = full(quiet, task="Count the trees")
    theirs = full(quiet, agent=NELE)
    assert {refused(quiet, first), refused(quiet, second), refused(quiet, theirs, NELE)} == {ENOUGH}


def test_a_full_task_can_be_looked_at_and_stopped(quiet):
    task = full(quiet)
    assert refused(quiet, task) == ENOUGH
    assert quiet("task_look", CLAUDE, task=task)["tasks"][0]["state"] == "waiting"
    assert quiet("task_stop", CLAUDE, task=task)["state"] == "stopped"
    assert "is stopped" in refused(quiet, task)


def test_it_still_counts_after_hz_started_again(quiet, tmp_path):
    task = full(quiet)
    again = Outside(tmp_path)
    again.crew.ids = quiet.crew.ids
    assert refused(again, task) == ENOUGH
    writes(again)
    six_more(again, task)


def test_a_word_with_no_time_of_the_person_counts_from_the_task_on(quiet):
    """An hz that was updated in place may still call without it: then it counts all, and never none."""
    task = full(quiet)
    writes(quiet)
    with quiet.at_home(), pytest.raises(HeinzelError, match="6 things"):
        OutsideJournal(quiet.crew.crud).say(CLAUDE, task, "One more?", None)


def test_an_agent_with_only_a_shell_reads_the_same(quiet):
    with tempfile.TemporaryDirectory() as short:  # the path of a socket may be only about 100 letters long
        folder = Path(short).resolve()
        line = open_line(folder, quiet.agents)
        try:
            task = ask(folder, "Claude on larch", "task_give", {"task": "Count", "to": "Birch"})["task"]
            for number in range(MOST_WORDS - 1):
                ask(folder, "Claude on larch", "task_say", {"task": task, "text": f"And {number}?"})
            with pytest.raises(HeinzelError) as said:
                ask(folder, "Claude on larch", "task_say", {"task": task, "text": "And the seventh?"})
        finally:
            line.close()
    assert str(said.value) == ENOUGH
