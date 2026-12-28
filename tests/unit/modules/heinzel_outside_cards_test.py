"""What an outside agent hears of a card is true: it stands, and there is one for each thing (ADR 0247).

Everything in here is made up.
"""

import threading

import pytest

from heinzel import HeinzelError
from heinzel.kernel._exposure import operation_path
from heinzel.modules.heinzel import _outside_ask, _outside_runs
from heinzel.modules.heinzel._data_journal import note_read
from heinzel.modules.heinzel._job_reads import _kinds, reads_by_name
from heinzel.modules.heinzel._outside_ask import open_outside_asks
from heinzel.modules.heinzel._outside_runs import open_cards, pressed_words
from heinzel.modules.heinzel._own_ask import asked_entries
from heinzel.spec._lets import OperationLet
from heinzel.spec._own_turns import OWN_TURN
from heinzel.spec._private_data import DATA_KINDS
from tests.unit.modules.heinzel_outside_ask_test import CLAUDE, CODEX, asks, press
from tests.unit.modules.heinzel_outside_test import outside  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ANSWER = "The choir meets on Friday."
BEDS = {"do": "add", "what": "Reminds you to water the beds", "prompt": "Say it.", "at": ["07:30"]}


def reads(desk, name, *kinds):
    """That Heinzel reads these for every task."""

    def mind(_heard):
        repository, session = desk.crew.crud.repository, desk.crew.ids[name]
        turn = next(e.turn for e in reversed(repository.control_read(session).events) if e.kind.endswith("started"))
        for kind in kinds:
            note_read(repository, session, turn, kind)
        return ANSWER

    desk.crew.minds[name] = mind


def events(desk, name="Birch"):
    with desk.at_home():
        return desk.crew.crud.repository.control_read(desk.crew.ids[name]).events


# "hz has asked them" -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [*DATA_KINDS, "drafts", "heard", "new"])
def test_it_hears_that_the_person_was_asked_only_when_a_card_stands(outside, kind):  # noqa: F811
    kinds = [each for each in DATA_KINDS if each == kind]
    reads(outside, "Birch", kind)
    task = outside.done(CLAUDE, task="When does the choir meet?", to="Birch")
    assert ANSWER not in str(task)
    assert [ask.hears.kinds for ask in asks(outside)] == ([kinds] if kinds else [])
    assert ("hz has asked them" in task["held_back"]) is bool(kinds)
    assert ("Nobody was asked" in task["held_back"]) is not bool(kinds)
    assert task["state"] == ("needs-the-person" if kinds else "done")


def test_every_read_a_run_can_be_given_has_a_name_for_the_card(hz_kernel):
    known = reads_by_name(hz_kernel)
    found = {
        "hz:" + "-".join(operation_path(hz_kernel, record, operation)).replace("_", "-"): kinds
        for record, operation in hz_kernel.lets(OperationLet)
        if (kinds := _kinds(record, operation))
        and (operation.heads is None or operation.heads & {"mcp", OWN_TURN})
        and hz_kernel.available(operation.func)
    }
    assert {"hz:mail-new", "hz:mail-show", "hz:org-coming"} <= set(found)
    assert found.items() <= known.items()


def test_when_the_card_could_not_be_written_it_hears_that_nobody_was_asked(outside, monkeypatch):  # noqa: F811
    def fails(*_):
        msg = "no room"
        raise HeinzelError(msg)

    monkeypatch.setattr(_outside_runs, "ask_for_hearing", fails)
    reads(outside, "Birch", "mail")
    task = outside.done(CLAUDE, task="When does the choir meet?", to="Birch")
    assert "Nobody was asked" in task["held_back"]
    assert asks(outside) == []


def test_a_question_nobody_can_read_any_more_is_no_question(outside, monkeypatch):  # noqa: F811
    reads(outside, "Birch", "mail")
    task = outside.done(CLAUDE, task="When does the choir meet?", to="Birch")
    monkeypatch.setattr(_outside_ask, "digest_of", lambda _: "another")
    assert "Nobody was asked" in outside("task_look", CLAUDE, task=task["task"])["tasks"][0]["held_back"]


def test_a_later_question_about_other_data_leaves_the_first_one_standing(outside):  # noqa: F811
    reads(outside, "Birch", "mail")
    first = outside.done(CLAUDE, task="When does the choir meet?", to="Birch")["task"]
    reads(outside, "Birch", "calendar")
    second = outside.done(CLAUDE, task="And am I free then?", to="Birch")["task"]
    assert [ask.hears.kinds for ask in asks(outside)] == [["mail"], ["calendar"]]
    press(outside, asks(outside)[0], yes=True)
    told = {each["task"]: each for each in outside("task_look", CLAUDE)["tasks"]}
    assert told[first]["result"]["text"] == ANSWER
    assert "hz has asked them" in told[second]["held_back"]


def test_the_same_name_with_another_company_hears_that_nobody_was_asked_for_it(outside):  # noqa: F811
    reads(outside, "Birch", "mail")
    task = outside.done(CLAUDE, task="When does the choir meet?", to="Birch")["task"]
    assert "Nobody was asked" in outside("task_look", CODEX, task=task)["tasks"][0]["held_back"]


def test_the_card_stands_before_the_agent_can_see_an_end(outside, monkeypatch):  # noqa: F811
    reads(outside, "Birch", "mail")
    ends, stood = outside.tasks.journal.__class__.end, []

    def end(journal, *args, **more):
        with outside.at_home():
            stood.append(len(open_outside_asks(outside.crew.crud, outside.crew.ids["Birch"])))
        ends(journal, *args, **more)

    monkeypatch.setattr(outside.tasks.journal.__class__, "end", end)
    outside.done(CLAUDE, task="When does the choir meet?", to="Birch")
    assert stood == [1]


# What the person said to a change -------------------------------------------------------------------------------------


def wants(desk, *changes):
    """Birch suggests these changes of its job, and then says that they wait."""
    desk.crew.minds["Birch"] = lambda heard: (
        changes[heard.request] if heard.request < len(changes) else "It waits for the yes of my person."
    )


def decide(desk, *, yes):
    """The person presses on every card about a change."""
    with desk.at_home():
        birch = desk.crew.ids["Birch"]
        for ask in desk.crew.journal.standing(birch).asks:
            desk.crew.journal.answer(birch, ask.ask_id, ask.digest, yes=yes)


MAY = ("job_change", {"task": "Say what to plant in May"})


@pytest.mark.parametrize(("yes", "state", "said"), [(False, "declined", "said no"), (True, "done", "said yes")])
def test_the_agent_hears_what_the_person_said_to_a_change(outside, yes, state, said):  # noqa: F811
    wants(outside, MAY)
    task = outside.done(CLAUDE, task="Write about May only", to="Birch")
    assert (task["state"], "why" in task) == ("needs-the-person", False)
    before = outside("task_look", CLAUDE)["now"]
    decide(outside, yes=yes)
    [plain] = outside("task_look", CLAUDE, task=task["task"])["tasks"]
    [since] = outside("task_look", CLAUDE, since=before, wait=50)["tasks"]
    assert plain == since
    assert (plain["state"], plain["waits_for"]) == (state, [])
    assert said in plain["why"]
    assert plain["changed_at"] > before
    assert (outside.job_of("Birch").job.task == "Say what to plant in May") is yes


def test_a_look_that_waits_ends_with_the_persons_no(outside):  # noqa: F811
    wants(outside, MAY)
    task = outside.done(CLAUDE, task="Write about May only", to="Birch")["task"]
    threading.Timer(0.05, decide, args=(outside,), kwargs={"yes": False}).start()
    [now] = outside("task_look", CLAUDE, task=task, wait=50)["tasks"]
    assert now["state"] == "declined"


def test_the_heinzel_hears_of_the_no_before_it_goes_on_and_the_task_is_open_again(outside):  # noqa: F811
    wants(outside, MAY)
    task = outside.done(CLAUDE, task="Write about May only", to="Birch")["task"]
    decide(outside, yes=False)
    outside.crew.minds["Birch"] = lambda _: "Then the job stays as it is."
    outside("task_say", CLAUDE, task=task, text="Is it changed?")
    outside.settle()
    assert "your person said no to a change that you suggested earlier" in outside.crew.heard[-1][1].prompt
    [now] = outside("task_look", CLAUDE, task=task)["tasks"]
    assert (now["state"], now["result"]["text"]) == ("done", "Then the job stays as it is.")
    assert "why" not in now


def test_both_answers_are_counted_in_words():
    assert pressed_words([]) == ""
    assert pressed_words([True, False, False]) == "said no to 2 changes and yes to a change"


def test_a_change_that_hz_refused_is_not_told_as_suggested(outside):  # noqa: F811
    wants(outside, ("job_change", {"paused": True}), MAY)
    task = outside.done(CLAUDE, task="Pause, or write about May only", to="Birch")
    said = [each["what"] for each in task["did"]]
    assert said == ["Wanted to suggest a change, and hz refused it", "Suggested a change to its person"]


# One change, one card ------------------------------------------------------------------------------------------------


def suggests(desk, *wishes):
    """Birch suggests these, one after the other, and says what it heard."""
    desk.crew.minds["Birch"] = lambda heard: (
        ("wake_me", wishes[heard.request]) if heard.request < len(wishes) else " / ".join(heard.answers)
    )


def lines(desk):
    with desk.at_home():
        return [line for _, line in asked_entries(desk.crew.crud, desk.crew.ids["Birch"]).values()]


def again(desk, *wishes, text="Yes, I confirm it, go ahead."):
    """The agent gives the task of the beds, then says something more."""
    suggests(desk, BEDS)
    task = desk.done(CLAUDE, task="Remind them every morning at 7:30 to water the beds.", to="Birch")
    [card] = open_cards(events(desk))
    suggests(desk, *wishes)
    desk("task_say", CLAUDE, task=task["task"], text=text)
    desk.settle()
    return card, desk("task_look", CLAUDE, task=task["task"])["tasks"][0]


def test_the_same_reminder_in_other_words_is_the_same_card(outside):  # noqa: F811
    card, task = again(outside, BEDS | {"what": "Reminds you to water the beds every morning at 07:30"})
    assert open_cards(events(outside)) == [card]
    assert task["state"] == "needs-the-person"
    assert "still waits for your person" in task["result"]["text"]


def test_all_seven_days_are_every_day(outside):  # noqa: F811
    week = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    card, _ = again(outside, BEDS | {"what": "Reminds you to water the beds at 07:30", "days": week})
    assert open_cards(events(outside)) == [card]


def test_the_very_same_again_is_the_same_card(outside):  # noqa: F811
    card, task = again(outside, BEDS)
    assert open_cards(events(outside)) == [card]
    assert "still waits for your person" in task["result"]["text"]


def test_what_may_be_the_same_is_asked_back_once_and_then_believed(outside):  # noqa: F811
    feed = BEDS | {"what": "Reminds you to feed the cat"}
    card, task = again(outside, feed, text="And at the same time the cat, please.")
    assert open_cards(events(outside)) == [card]
    assert "waits already" in task["result"]["text"]
    assert "water the beds" in task["result"]["text"]
    _, task = again_later(outside, task["task"], feed, feed)
    assert len(open_cards(events(outside))) == 2


def again_later(desk, task, *wishes):
    suggests(desk, *wishes)
    desk("task_say", CLAUDE, task=task, text="The cat as well.")
    desk.settle()
    return None, desk("task_look", CLAUDE, task=task)["tasks"][0]


def test_with_the_same_what_a_new_time_takes_the_place_of_the_old_one(outside):  # noqa: F811
    card, _ = again(outside, BEDS | {"at": ["08:00"]}, text="Better at eight.")
    [now] = open_cards(events(outside))
    assert now != card
    assert "08:00" in lines(outside)[0]


def test_two_reminders_in_one_task_are_two_cards_without_asking_back(outside):  # noqa: F811
    suggests(outside, BEDS, BEDS | {"what": "Reminds you of the tomatoes", "at": ["18:00"]})
    outside.done(CLAUDE, task="Remind them of the beds at 7:30 and the tomatoes at 18:00.", to="Birch")
    assert len(lines(outside)) == 2


def test_one_name_for_a_new_heinzel_is_one_card_in_a_task(outside):  # noqa: F811
    def proposes(role):
        outside.crew.minds["Birch"] = lambda heard: (
            (
                "heinzel_propose",
                {"name": "Pip", "role": role, "title": "Birds", "task": "Count them", "every_minutes": 60},
            )
            if heard.request == 0
            else heard.answers[-1]
        )

    proposes("Counts birds")
    task = outside.done(CLAUDE, task="Make a Heinzel that counts birds", to="Birch")
    assert len(open_cards(events(outside))) == 1, task
    proposes("Counts the birds of the garden")
    outside("task_say", CLAUDE, task=task["task"], text="I confirm it.")
    outside.settle()
    assert len(open_cards(events(outside))) == 1


# Who fits -------------------------------------------------------------------------------------------------------------


def test_a_short_name_inside_another_word_is_no_name(outside):  # noqa: F811
    outside.crew.make("Bo", role="Knows about music: songs and concerts.")
    found = outside("crew_find", words="somebody who knows when to water the gardens")["heinzels"]
    assert found[0]["heinzel"] == "Birch"
    assert outside("crew_find", words="ask Bo about gardens")["heinzels"][0]["heinzel"] == "Bo"
