"""An answer that repeats something of the person's goes to an outside agent only after their press (ADR 0247).

Everything in here is made up.
"""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _outside_agents, _outside_ask
from heinzel.modules.heinzel._data_journal import note_read
from heinzel.modules.heinzel._job_reads import reads_by_name
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.modules.heinzel._outside_ask import answer_outside, open_outside_asks, settle, take_away
from heinzel.modules.heinzel._outside_journal import OutsideJournal
from heinzel.modules.heinzel._outside_runs import OutsideTasks
from heinzel.modules.heinzel._outside_turn import private_kinds
from heinzel.services.session._outside_crew import here
from tests.unit.modules.heinzel_outside_test import outside  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

CLAUDE = here("Claude on larch", "claude-code")
CODEX = here("Claude on larch", "codex-mcp-client")
WORDS = "Ida writes that the choir meets on Friday."


@pytest.fixture
def desk(outside):  # noqa: F811 - the fixture
    """Birch and Larch read the mail for every task."""

    def reads(name):
        def mind(_heard):
            repository, session = outside.crew.crud.repository, outside.crew.ids[name]
            turn = next(e.turn for e in reversed(repository.control_read(session).events) if e.kind.endswith("started"))
            note_read(repository, session, turn, "mail")
            return WORDS

        return mind

    outside.crew.minds |= {name: reads(name) for name in ("Birch", "Larch")}
    return outside


def asks(desk, name="Birch"):
    with desk.at_home():
        return open_outside_asks(desk.crew.crud, desk.crew.ids[name])


def press(desk, ask, *, yes, digest=None):
    with desk.at_home():
        return answer_outside(desk.crew.crud, ask.session_id, ask.ask_id, digest or ask.digest, yes=yes)


def look(desk, task, agent=CLAUDE, **more):
    return desk("task_look", agent, task=task, **more)["tasks"]


def test_the_card_names_the_agent_its_company_the_task_and_the_answer(desk):
    task = desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    assert task["state"] == "needs-the-person"
    assert "hz has asked them" in task["held_back"]
    [ask] = asks(desk)
    assert ask.hears.model_dump() == {
        "agent": "Claude on larch",
        "company": "Anthropic",
        "token": False,
        "kinds": ["mail"],
        "task": "When does the choir meet?",
        "answer": WORDS,
        "more": 0,
    }


def test_after_the_yes_the_answer_goes_out_and_a_look_since_then_shows_it(desk):
    task = desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    before = desk("task_look", CLAUDE)["now"]
    assert look(desk, task["task"], since=before) == []
    press(desk, asks(desk)[0], yes=True)
    [now] = look(desk, task["task"], since=before)
    assert now["state"] == "done"
    assert now["result"]["text"] == WORDS
    assert asks(desk) == []


def test_one_yes_holds_for_every_heinzel_but_for_no_other_agent_or_company(desk):
    desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    other = desk.done(CLAUDE, task="And who writes that?", to="Larch")
    press(desk, asks(desk)[0], yes=True)
    assert asks(desk, "Larch") == [], "the same question is not asked in a second chat"
    assert look(desk, other["task"])[0]["result"]["text"] == WORDS
    assert "result" not in look(desk, other["task"], CODEX)[0], "the same name with another company behind it"
    assert "result" not in desk.done(here("Helmi's agent", "claude-code"), task="When?", to="Birch")


def test_after_a_no_nothing_goes_out_and_nobody_is_asked_again(desk):
    task = desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    press(desk, asks(desk)[0], yes=False)
    [now] = look(desk, task["task"])
    assert now["state"] == "declined"
    assert "you may not hear" in now["held_back"]
    assert WORDS not in str(now)
    assert WORDS not in str(desk.done(CLAUDE, task="Please, when?", to="Larch"))
    assert asks(desk, "Larch") == []


def test_a_press_on_another_text_or_on_a_closed_question_does_not_count(desk):
    task = desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    [ask] = asks(desk)
    with pytest.raises(HeinzelError, match="not the text you saw"):
        press(desk, ask, yes=True, digest="0" * 64)
    desk.done(CLAUDE, task="And where?", to="Birch")
    with pytest.raises(HeinzelError, match="not open any more"):
        press(desk, ask, yes=True)
    assert "result" not in look(desk, task["task"])[0]
    [newer] = asks(desk)
    assert press(desk, newer, yes=True)
    assert press(desk, newer, yes=True), "the same press after a lost reply"


def test_what_hz_cannot_name_stays_here_without_a_card(desk, monkeypatch):
    monkeypatch.setattr("heinzel.modules.heinzel._outside_turn._PUBLIC", frozenset())
    desk.crew.minds["Helmi"] = lambda heard: ("crew_list", {}) if heard.request == 0 else "In the morning."
    task = desk.done(CLAUDE, task="What do you do?", to="Helmi")
    assert "they can read it in hz" in task["held_back"]
    assert asks(desk, "Helmi") == []


@pytest.mark.parametrize("beside", ["drafts", "heard"])
def test_what_has_no_name_beside_a_kind_keeps_the_answer_here_also_after_a_yes(desk, beside):
    desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    press(desk, asks(desk)[0], yes=True)
    mail = desk.crew.minds["Larch"]

    def both(heard):
        repository, session = desk.crew.crud.repository, desk.crew.ids["Larch"]
        turn = next(e.turn for e in reversed(repository.control_read(session).events) if e.kind.endswith("started"))
        note_read(repository, session, turn, beside)
        return mail(heard)

    desk.crew.minds["Larch"] = both
    task = desk.done(CLAUDE, task="When does the choir meet?", to="Larch")
    assert WORDS not in str(task)
    assert "they can read it in hz" in task["held_back"]
    assert asks(desk, "Larch") == []


@pytest.mark.parametrize(
    ("tools", "kinds"),
    [
        (["hz:org-coming"], ["calendar"]),
        (["hz:org-coming", "web:search"], ["calendar"]),
        (["hz:place-look", "hz:org-coming"], ["data", "calendar"]),
        (["hz:org-coming", "mcp:birch-list"], ["calendar", "data"]),
    ],
)
def test_only_a_tool_known_to_read_a_kind_is_told_by_that_kind(tools, kinds):
    events = [SimpleNamespace(kind="interactive.tool", turn="t", data={"tool": tool}) for tool in tools]
    events.append(SimpleNamespace(kind="data.read", turn="t", data={"kind": "calendar"}))
    assert private_kinds(events, "t", reads={"hz:org-coming": {"calendar"}}) == kinds


def test_of_hz_itself_only_what_reads_named_kinds_counts_as_such(hz_kernel):
    known = reads_by_name(hz_kernel)
    assert known["hz:org-coming"] == {"calendar"}
    assert not {"hz:place-look", "hz:system-doctor", "hz:heinzel-jobs"} & set(known)
    assert all(known.values())


def test_only_the_person_reads_the_task_and_the_answer_on_the_card(desk):
    desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    with desk.crew.user.local("mcp-stdio"):
        [ask] = open_outside_asks(desk.crew.crud, desk.crew.ids["Birch"])
    assert (ask.hears.task, ask.hears.answer) == ("", "")
    assert asks(desk)[0].hears.answer == WORDS


def test_the_card_says_how_many_more_answers_a_yes_lets_out(desk):
    desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    desk.done(CLAUDE, task="And where?", to="Birch")
    desk.done(CLAUDE, task="And who comes?", to="Larch")
    assert [asks(desk, name)[0].hears.more for name in ("Birch", "Larch")] == [2, 2]


def test_a_task_given_in_the_moment_its_agent_is_sent_away_is_not_done(desk, monkeypatch):
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    task = desk("task_give", CLAUDE, task="When does the choir meet?", to="Birch")["task"]
    monkeypatch.undo()
    monkeypatch.setenv("HZ_HEINZEL__OUTSIDE_AGENTS", "true")
    with desk.at_home():
        OutsideAgents(OutsideJournal(desk.crew.crud)).send_away(CLAUDE.key, CLAUDE.name)
        desk.tasks.look([desk.crew.ids["Birch"]])
    desk.settle()
    with desk.at_home():
        assert OutsideJournal(desk.crew.crud).all()[task].state == "stopped"
    assert desk.crew.heard == []


def test_a_question_nobody_can_read_any_more_closes_without_a_yes(desk, monkeypatch):
    desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    monkeypatch.setattr(_outside_ask, "_asked", lambda *_: None)
    with desk.at_home():
        OutsideAgents(OutsideJournal(desk.crew.crud)).decide(CLAUDE, ["calendar"], yes=True)
        settle(desk.crew.crud, CLAUDE.key)
        events = desk.crew.crud.repository.control_read(desk.crew.ids["Birch"]).events
    assert [e.data["yes"] for e in events if e.kind == ANSWERED] == [False]


def test_an_agent_that_was_sent_away_does_nothing_until_it_is_let_in_again(desk):
    task = desk.done(CLAUDE, task="When does the choir meet?", to="Birch")["task"]
    press(desk, asks(desk)[0], yes=True)
    agents = OutsideAgents(OutsideJournal(desk.crew.crud))
    with desk.at_home():
        agents.send_away(CLAUDE.key, CLAUDE.name)
    for tool, given in (("crew_find", {}), ("task_give", {"task": "Count"}), ("task_look", {"task": task})):
        with pytest.raises(HeinzelError, match="taken away your access"):
            desk(tool, CLAUDE, **given)
    with desk.at_home():
        assert [(each.name, each.away) for each in agents.all()] == [("Claude on larch", True)]
        agents.let_in(CLAUDE.key, CLAUDE.name)
    assert "result" not in look(desk, task)[0], "what it may hear is asked anew"


def test_sending_an_agent_away_closes_its_questions_and_stops_its_tasks(desk, monkeypatch):
    desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    waits = desk("task_give", CLAUDE, task="Count the songs", to="Larch")["task"]
    kept = desk("task_give", here("Helmi's agent"), task="Count the trees", to="Larch")["task"]
    with desk.at_home():
        journal = OutsideJournal(desk.crew.crud)
        [gone] = [each for each in OutsideAgents(journal).all() if each.agent == CLAUDE.key]
        take_away(desk.crew.crud, gone)
        states = {key: each.state for key, each in journal.all().items()}
    assert asks(desk) == []
    assert (states[waits], states[kept]) == ("stopped", "waiting")


def test_the_list_says_who_was_here_and_what_each_may_hear(desk, monkeypatch):
    monkeypatch.setattr(_outside_agents, "_AGAIN", timedelta(0))
    desk("crew_find", here("Nele's agent"))
    desk.done(CLAUDE, task="When does the choir meet?", to="Birch")
    press(desk, asks(desk)[0], yes=True)
    with desk.at_home():
        listed = {each.name: each for each in OutsideAgents(OutsideJournal(desk.crew.crud)).all()}
    assert listed["Claude on larch"].model_dump(include={"company", "tasks", "open", "hears", "away"}) == {
        "company": "Anthropic",
        "tasks": 1,
        "open": 0,
        "hears": ["mail"],
        "away": False,
    }
    assert listed["Nele's agent"].company is None
    assert listed["Nele's agent"].last_used is not None


def test_only_so_many_agents_are_remembered_with_their_last_call(desk, monkeypatch):
    monkeypatch.setattr(_outside_agents, "_MOST", 2)
    agents = OutsideAgents(OutsideJournal(desk.crew.crud))
    with desk.at_home():
        now = desk.crew.crud.clock()
        for minute, name in enumerate(["Ada", "Nele", "Helmi"]):
            agents.note(here(name), now + timedelta(minutes=minute))
        assert {each.name for each in agents.seen().values()} == {"Nele", "Helmi"}
