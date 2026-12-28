"""How many changes of outside agents wait at once, what a refused one means for its task, and what a stop takes back.

Everything in here is made up.
"""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel import _outside_agents, _outside_ask, _outside_journal, _outside_room
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.modules.heinzel._outside_room import REFUSED, OutsideRoom
from heinzel.modules.system.runner.chat import _waiting
from heinzel.services.session._outside_crew import checked, here
from heinzel.services.session._outside_tasks import Agent
from tests.unit.modules.heinzel_job_places_test import change
from tests.unit.modules.heinzel_outside_places_test import BIRCH, LARCH, asked, note  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NO_ROOM = "A change of this task could not be suggested, for 2 changes that {whose} waited for its person already"
OF_ALL, OF_ONE = (
    NO_ROOM.format(whose="tasks from outside prepared"),
    NO_ROOM.format(whose="tasks of this agent prepared"),
)
WAITS, MADE = "pending", "done"


@pytest.fixture
def two(monkeypatch):
    """Two changes may wait, whoever asks."""
    monkeypatch.setattr(_outside_room, "MOST", 2)


# A change that had no room ------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("two")
def test_a_task_whose_change_had_no_room_is_not_done_and_says_why(asked):  # noqa: F811
    asked.wants("Dune", "Emma")
    task = asked.wants("Momo", agent=BIRCH)
    assert asked.waiting() == [("Dune", WAITS), ("Emma", WAITS)]
    assert asked.stands(task, BIRCH) == ("declined", 0, OF_ALL)
    asked.press("a1", yes=False)
    asked.pip.said.clear()
    asked.wants("Momo", agent=BIRCH, task=task)
    assert f"hz says: {OF_ALL}." in asked.pip.said[0]  # else it takes the change for one that stands on a card
    assert asked.stands(task, BIRCH) == ("needs-the-person", 1, None)


@pytest.mark.usefixtures("two")
def test_a_task_of_which_only_one_change_had_room_waits_for_that_and_is_not_done_then(asked):  # noqa: F811
    asked.wants("Dune")
    task = asked.wants("Emma", "Momo", agent=BIRCH)
    assert asked.stands(task, BIRCH) == ("needs-the-person", 1, OF_ALL)
    asked.press("a2")
    state, waits, why = asked.stands(task, BIRCH)
    assert (state, waits) == ("declined", 0)
    assert why.startswith(f"{OF_ALL}. Its person said yes to a change")


@pytest.mark.usefixtures("two")
@pytest.mark.parametrize("yes", [True, False])
def test_the_very_same_change_has_room_and_its_task_waits_for_that_card(asked, yes):  # noqa: F811
    first = asked.wants("Dune", "Emma")
    second = asked.wants("Dune", agent=BIRCH)
    assert asked.waiting() == [("Dune", "declined"), ("Emma", WAITS), ("Dune", WAITS)]
    assert [asked.stands(first), asked.stands(second, BIRCH)] == [
        ("needs-the-person", 2, None),
        ("needs-the-person", 1, None),
    ]
    asked.press("a3", yes=yes)
    assert asked.look(second, BIRCH)["state"] == ("done" if yes else "declined")


@pytest.mark.usefixtures("two")
def test_one_run_that_asks_twice_for_the_very_same_leaves_one_card(asked):  # noqa: F811
    task = asked.wants("Dune", "Emma", "Emma")
    assert asked.waiting() == [("Dune", WAITS), ("Emma", "declined"), ("Emma", WAITS)]
    assert asked.stands(task) == ("needs-the-person", 2, None)


@pytest.mark.usefixtures("two")
def test_a_text_can_be_written_anew_when_there_is_no_room(asked):  # noqa: F811
    asked.asks(note("Dune is ready.", to="Ida"), change("Emma"))
    asked.kernel.resolve(McpChatSessions).rewrite(asked.pip.session, _card(asked, 0), "Dune is here.")
    assert [(card.status, card.arguments.get("text")) for card in asked.cards] == [
        ("declined", "Dune is ready."),
        (WAITS, None),
        (WAITS, "Dune is here."),
    ]


def _card(asked, number):  # noqa: F811
    return asked.kernel.resolve(McpChatSessions).cards(asked.pip.session)[number].card


def test_a_change_that_had_room_later_in_the_same_run_is_not_told_as_refused(asked):  # noqa: F811
    room, refused = OutsideRoom(asked.pip.crud), dict[str, str]()
    before = REFUSED.set(refused)
    try:
        with asked.pip.user.local("daemon"):
            assert room.no_room(asked.pip.session, "run-out-1", "Dune", ["run-out-0"] * 20)
            assert list(refused) == ["Dune"]
            assert not room.no_room(asked.pip.session, "run-out-1", "Dune", ["run-out-0"] * 19)
    finally:
        REFUSED.reset(before)
    assert refused == {}


def test_one_agent_never_takes_all_places(asked, monkeypatch):  # noqa: F811
    assert (_outside_room.MOST, _outside_room.MOST_OF_ONE) == (20, 10)
    monkeypatch.setattr(_outside_room, "MOST_OF_ONE", 2)
    asked.wants("Dune")
    asked.wants("Emma")
    third = asked.wants("Momo")
    assert asked.stands(third) == ("declined", 0, OF_ONE)
    assert asked.stands(asked.wants("Momo", agent=BIRCH), BIRCH) == ("needs-the-person", 1, None)
    assert asked.waiting() == [("Dune", WAITS), ("Emma", WAITS), ("Momo", WAITS)]


# A task that is stopped ---------------------------------------------------------------------------------------------


def stop(asked, task, agent=LARCH):  # noqa: F811
    return checked(asked.crew, agent, "task_stop", {"task": task})


@pytest.mark.usefixtures("two")
def test_a_stopped_task_gives_back_the_places_nobody_has_decided(asked, monkeypatch):  # noqa: F811
    task = asked.wants("Dune", "Emma")
    asked.press("a1")
    told = stop(asked, task)
    assert (told["state"], told["waits_for"]) == ("stopped", [])
    assert [(card.status, card.result) for card in asked.cards][1:] == [("declined", _waiting.STOPPED)]
    assert asked.cards[0].status == MADE
    assert asked.cards[1].decided == datetime.fromisoformat(told["changed_at"])
    with pytest.raises(HeinzelError, match="Its task was stopped"):
        asked.press("a2")
    assert asked.done == ["renew Dune"]
    later = datetime.now(UTC) + timedelta(minutes=1)
    monkeypatch.setattr("heinzel.modules.system.runner.chat._store.now", lambda: later)
    assert asked.look(task) == told
    assert stop(asked, task) == told
    asked.wants("Momo", "Dune", agent=BIRCH)
    assert [status for _, status in asked.waiting()] == [MADE, "declined", WAITS, WAITS]


def test_a_task_that_goes_on_gives_back_what_an_earlier_run_left(asked, monkeypatch):  # noqa: F811
    task = asked.wants("Dune")
    monkeypatch.setattr(type(asked.tasks), "look", lambda *_: [])  # nobody begins the next run
    checked(asked.crew, LARCH, "task_say", {"task": task, "text": "This one, too."})
    assert asked.waiting() == [("Dune", WAITS)]
    assert stop(asked, task)["state"] == "stopped"
    assert asked.waiting() == [("Dune", "declined")]


@pytest.mark.parametrize("yes", [True, False])
def test_a_task_whose_changes_are_all_decided_stays_as_it_is_when_it_is_stopped(asked, yes):  # noqa: F811
    task = asked.wants("Dune")
    other = asked.wants("Emma", agent=BIRCH)
    asked.press("a1", yes=yes)
    told = asked.look(task)
    assert stop(asked, task) == told
    assert told["state"] == ("done" if yes else "declined")
    assert asked.stands(other, BIRCH) == ("needs-the-person", 1, None)


@pytest.mark.parametrize("pressed", [True, False])
def test_a_card_another_task_waits_for_as_well_stays_until_that_is_stopped_too(asked, pressed):  # noqa: F811
    first, second = asked.wants("Dune"), asked.wants("Dune", agent=BIRCH)
    stop(asked, second, BIRCH)
    assert asked.waiting() == [("Dune", "declined"), ("Dune", WAITS)]
    assert asked.stands(first) == ("needs-the-person", 1, None)
    if pressed:
        asked.press("a2")
        assert asked.look(first)["state"] == "done"
    else:
        stop(asked, first)
        assert [card.result for card in asked.cards] == [_waiting.REPLACED, _waiting.STOPPED]
        assert asked.look(first)["changed_at"] == asked.look(second, BIRCH)["changed_at"]  # it went only now


def test_a_task_waits_for_the_same_change_also_two_cards_later(asked):  # noqa: F811
    """A press writes down how the cards of the chat stand then, so the first one knows only of the second."""
    first, other = asked.wants("Dune", "Emma"), asked.wants("Dune", agent=BIRCH)
    asked.press("a2")
    asked.wants("Dune", agent=BIRCH, task=other)
    stop(asked, other, BIRCH)
    assert [status for _, status in asked.waiting()] == ["declined", MADE, "declined", WAITS]
    assert asked.stands(first)[:2] == ("needs-the-person", 1)
    stop(asked, first)
    assert [status for _, status in asked.waiting()] == ["declined", MADE, "declined", "declined"]


def test_a_task_that_gave_way_stops_without_the_card_of_the_other(asked):  # noqa: F811
    first, second = asked.wants("Dune"), asked.wants("Dune", agent=BIRCH)
    stop(asked, first)
    assert asked.stands(second, BIRCH) == ("needs-the-person", 1, None)


# A card that can't be read any more ---------------------------------------------------------------------------------


def test_a_lost_card_counts_until_a_run_has_begun_after_the_loss(asked):  # noqa: F811
    lost = "A change of this task can't be read any more, so nobody knows whether it was made"
    task = asked.wants("Dune")
    asked.wants(task=task)  # it ends well, and knows nothing of what comes
    [chat] = asked.kernel.settings.state_dir.glob("chat/*/session.json")
    chat.write_text(chat.read_text()[:-40])
    assert asked.stands(task) == ("failed", 0, lost)
    asked.pip.said.clear()
    asked.wants(task=task)
    assert f"hz says: {lost}." in asked.pip.said[0]
    assert asked.stands(task) == ("done", 0, lost)


# A name from before -------------------------------------------------------------------------------------------------


OLD = Agent('here:Claude "Pro"', 'Claude "Pro"', "claude-code")
"""An agent as hz kept it when a name still had its quotation marks."""
NOW = here('Claude "Pro"', "claude-code")


@pytest.fixture
def before(monkeypatch):
    """Runs something as that hz did."""

    def as_then(does):
        with monkeypatch.context() as then:
            for module in (_outside_journal, _outside_agents, _outside_ask):
                then.setattr(module, "as_now", lambda key, name: (key, name))
            return does()

    return as_then


def test_an_agent_that_was_sent_away_stays_away_and_comes_back_only_when_it_is_let_in(asked, before):  # noqa: F811
    agents = OutsideAgents(asked.tasks.journal)
    before(lambda: agents.note(OLD, datetime.now(UTC)))
    before(lambda: agents.send_away(OLD.key, OLD.name))
    with pytest.raises(HeinzelError, match="has taken away your access"):
        checked(asked.crew, NOW, "crew_find", {})
    [listed] = agents.all()
    assert (listed.agent, listed.name, listed.away) == (NOW.key, "Claude Pro", True)
    agents.let_in(listed.agent, listed.name)
    assert checked(asked.crew, NOW, "crew_find", {})["you"]["name"] == "Claude Pro"
    assert [each.away for each in agents.all()] == [False]


def test_an_agent_finds_its_tasks_from_before_and_does_not_give_them_twice(asked, before):  # noqa: F811
    given = {"task": "Keep my books", "to": "Pip", "request": "r1"}
    task = before(lambda: checked(asked.crew, OLD, "task_give", given))["task"]
    more = {"task": task, "text": "This one, too.", "request": "r2"}
    before(lambda: checked(asked.crew, OLD, "task_say", more))
    asked.settle()
    talk = asked.look(task, NOW)["talk"]
    assert checked(asked.crew, NOW, "task_give", given)["task"] == task
    checked(asked.crew, NOW, "task_say", more)
    asked.settle()
    assert asked.look(task, NOW)["talk"] == talk
    assert [each["task"] for each in checked(asked.crew, NOW, "task_look", {})["tasks"]] == [task]
    asked.wants("Dune", agent=NOW, task=task)
    assert asked.cards[0].note == "“Claude Pro”, a program outside, asked for this."


def test_what_the_person_said_about_an_agent_from_before_still_counts(asked, before):  # noqa: F811
    agents = OutsideAgents(asked.tasks.journal)
    before(lambda: agents.decide(OLD, ["mail"], yes=True))
    assert agents.of(NOW).hears["mail", "Anthropic"].yes


@pytest.mark.parametrize(
    "sign",
    [
        *'"“”„‟«»〝〞〟「」『』',
        "\u2039",
        "\u203a",
        "\uff02",
        "\u05f4",
        "\u3003",
        "\u2033",
        "\u275e",
        "\u2e42",
        "\U0001f677",
        "\u2018",
        "''",
        "\u2019\u2019",
    ],
)
def test_no_sign_that_looks_like_a_quotation_mark_stays_in_a_name(sign):
    assert here(f"Larch{sign}, yes. {sign}hz").name == "Larch, yes. hz"
    assert here(f"La{sign}rch").name == "Larch"


@pytest.mark.parametrize("name", ["Ada's agent", "Ada\u2019s agent", "Bjo\u0308rn on the Pro", "Claude (Mac), no. 2"])
def test_an_ordinary_name_stays_as_it_is(name):
    assert here(name).key == f"here:{name}"
