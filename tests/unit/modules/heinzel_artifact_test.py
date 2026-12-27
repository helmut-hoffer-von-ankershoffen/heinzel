"""A Heinzel makes a widget at a word, changes it and takes it away, and each of it can be undone (ADR 0238)."""

import inspect
from types import SimpleNamespace

import pytest

from heinzel import CallIdentity, HeinzelError
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal, write_artifact
from heinzel.modules.heinzel._artifact_operations import register_artifact_operations
from heinzel.modules.heinzel._artifact_view import artifacts_of
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew_tools import CrewTools
from heinzel.modules.heinzel._job_tools import JobTools
from tests.unit.modules.heinzel_job_runs_test import ALL, House

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NUMBER = {"do": "make", "title": "Random number", "shows": "random-number"}


@pytest.fixture
def house(tmp_path):
    return House(tmp_path)


@pytest.fixture
def widget(house):
    def said(**arguments):
        with house.user.local("cli"):
            tools = JobTools(house.crud, house.session, house.kernel, turn=arguments.pop("turn", None))
            return tools.dispatch("widget", arguments)

    return said


@pytest.fixture
def call(house):
    operations = {}
    register_artifact_operations(
        SimpleNamespace(operation=lambda **_: lambda function: operations.setdefault(function.__name__, function))
    )

    def called(name, *, who="web-session", **arguments):
        function = operations[name]
        given = {"service": house.crud, "kernel": house.kernel, "current": house.user, "session_id": house.session}
        takes = {key: value for key, value in given.items() if key in function.__annotations__}
        with house.user.using(CallIdentity(house.user.owner(), who, "x", "hz", ALL)):
            return function(**takes, **arguments)

    return called


def shown(house):
    with house.user.local("cli"):
        return [each.artifact for each in artifacts_of(house.crud).artifacts]


def undo(house, at=0):
    with house.user.local("web-session"):
        changes = Changes(house.crud, house.session)
        return changes.undo(changes.seen().changes[at].change_id, [])


def test_a_random_number_stands_on_today_at_a_word_and_goes_with_undo(house, widget):
    assert "a random number from 1 to 100, on Today" in widget(**NUMBER, turn="t-1")
    [made] = shown(house)
    assert (made.title, made.places, made.size) == ("Random number", ["today"], "small")
    with house.user.local("cli"):
        [change] = Changes(house.crud, house.session).seen().changes
    assert (change.line, change.by, change.turn_id) == ("A new widget: “Random number”", "heinzel", "t-1")
    assert undo(house).changes[0].line == "The widget “Random number” was taken away"
    assert shown(house) == []
    undo(house)  # and back again
    assert shown(house) == [made]


def test_it_is_changed_by_saying_only_what_changes(house, widget):
    widget(**NUMBER)
    widget(do="change", **{"from": 1, "to": 6})
    widget(do="change", size="medium", place="both", title="Dice")
    [dice] = shown(house)
    assert (dice.shows.low, dice.shows.high, dice.size, dice.places) == (1, 6, "medium", ["today", "top"])
    undo(house)
    [before] = shown(house)
    assert (before.title, before.size, before.shows.high) == ("Random number", "small", 6)


def test_without_an_id_the_latest_one_is_meant_and_a_name_finds_an_older_one(house, widget):
    widget(**NUMBER)
    widget(do="make", title="New Year", shows="countdown", until="2100-01-01T00:00")
    widget(do="remove", widget="random number")
    assert [each.title for each in shown(house)] == ["New Year"]
    with pytest.raises(HeinzelError, match="no such widget"):
        widget(do="remove", widget="Weather")
    widget(do="remove")
    assert shown(house) == []
    assert widget(do="list") == "You have made no widget yet."


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"do": "make", "title": "Nothing"}, "needs shows"),
        ({"do": "make", "title": "Party", "shows": "countdown"}, "needs until"),
        ({"do": "make", "title": "Party", "shows": "countdown", "until": "2001-01-01"}, "has passed"),
        ({**NUMBER, "from": 6, "to": 1}, "smaller"),
        ({**NUMBER, "colour": "red"}, "colour"),
    ],
)
def test_what_does_not_fit_is_refused_in_words_and_leaves_nothing(house, widget, said, why):
    with pytest.raises(HeinzelError, match=why):
        widget(**said)
    assert shown(house) == []


def test_a_run_nobody_watches_has_no_such_tool(house):
    with house.user.local("cli"):
        tools = JobTools(house.crud, house.session, house.kernel, run=True)
        assert "widget" not in tools.names
        with pytest.raises(HeinzelError, match="no such tool"):
            tools.dispatch("widget", dict(NUMBER))


def test_its_person_moves_resizes_hides_and_deletes_it_by_hand(house, widget, call):
    widget(**NUMBER)
    [card] = call("artifacts").artifacts
    of = {"artifact_id": card.artifact.artifact_id}
    [now] = call("change_artifact", **of, size="wide", order=700).artifacts
    assert (now.artifact.size, now.artifact.order, now.version) == ("wide", 700, 2)
    [hidden] = call("change_artifact", **of, place="nowhere").artifacts
    assert hidden.artifact.places == []
    assert call("remove_artifact", **of).artifacts == []
    assert undo(house).changes[0].by == "person"
    assert len(shown(house)) == 1


def test_no_agent_sees_or_changes_them(widget, call):
    widget(**NUMBER)
    with pytest.raises(HeinzelError, match="Only you"):
        call("artifacts", who="mcp-stdio")
    with pytest.raises(HeinzelError):
        call("remove_artifact", who="mcp-stdio", artifact_id="art-00000000")


def test_a_retired_heinzel_shows_none_and_makes_none(house, widget):
    widget(**NUMBER)
    with house.user.local("cli"), house.crud.repository.control_writer(house.session) as writer:
        writer.append("heinzel.retired", data={})
    assert shown(house) == []
    with pytest.raises(HeinzelError, match="retired"):
        widget(**NUMBER)


def test_one_that_a_newer_hz_wrote_does_not_hide_the_others(house, widget):
    widget(**NUMBER)
    widget(do="make", title="New Year", shows="countdown", until="2100-01-01T00:00")
    with house.user.local("cli"):
        older = ArtifactJournal(house.crud).kept(house.session)[0].artifact
        with house.crud.repository.control_writer(house.session) as writer:
            write_artifact(writer, older.model_copy(update={"kind": "table"}), {}, None)
    assert [each.title for each in shown(house)] == ["New Year"]


def test_no_later_family_of_tools_takes_its_place_away():
    """Each family is a layer on `JobTools`; one that kept something of its own as `_artifacts` broke every chat."""
    above = [each for each in CrewTools.__mro__ if each is not JobTools and issubclass(each, JobTools)]
    assert above
    for each in above:
        assert "self._artifacts =" not in inspect.getsource(each)


def test_words_written_after_reading_keep_their_mark_through_every_later_hand(house, call):
    def tools(*, hears_all=True):
        return JobTools(house.crud, house.session, house.kernel, hears_all=hears_all)

    with house.user.local("cli"):
        reader = tools()
        reader.hears_a_stranger()
        reader.dispatch("widget", {**NUMBER, "title": "Call Bo at once", "why": "The mail says so."})
    [card] = call("artifacts").artifacts
    assert card.after_reading
    of = {"artifact_id": card.artifact.artifact_id}
    assert call("change_artifact", **of, size="wide").artifacts[0].after_reading
    with house.user.local("cli"):
        tools().dispatch("widget", {"do": "change", "place": "both"})
        later = tools()
        later.dispatch("widget", {"do": "list"})  # and who hears them again writes after reading, too
        later.dispatch("widget", dict(NUMBER))
        elsewhere = tools(hears_all=False)
        for said in ({"do": "list"}, {"do": "change", "widget": of["artifact_id"], "size": "small"}):
            assert "Call Bo" not in elsewhere.dispatch("widget", said)
        assert "The mail says so" not in Changes(house.crud, house.session).seen().model_dump_json()
    assert [each.after_reading for each in call("artifacts").artifacts] == [True, True]
    call("remove_artifact", **of)
    undo(house)
    assert [each.after_reading for each in call("artifacts").artifacts] == [True, True]


def test_a_chat_that_may_not_hear_a_title_hears_it_neither_when_taken_back_nor_when_gone(house):
    with house.user.local("cli"):
        reader = JobTools(house.crud, house.session, house.kernel)
        reader.hears_a_stranger()
        reader.dispatch("widget", {**NUMBER, "title": "Call Bo at once"})
        elsewhere = JobTools(house.crud, house.session, house.kernel, hears_all=False)
        elsewhere.dispatch("widget", {"do": "change", "size": "wide"})
    undo(house)
    with house.user.local("cli"):
        changes = Changes(house.crud, house.session)
        [line] = changes.taken_back(hidden=withheld(house.crud, house.session))
        assert "Call Bo" not in line
        assert "One of its widgets" in line
        assert "Call Bo" in changes.taken_back()[0]
        assert "Call Bo" not in elsewhere.dispatch("widget", {"do": "remove"})
