"""What a connector of the Claude account answers stays with the person; no other place hears it (ADR 0216)."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel.session._chat_services import FoundMcpServers, FoundMcpTool
from heinzel.modules.heinzel._data_journal import turns_that_read
from heinzel.modules.heinzel._tool_search import CANT_TELL, Searchable, ToolIndex, places_of
from heinzel.services.session._data_guard import KEPT_IN
from tests.unit.modules.heinzel_data_rights_test import Chat, chat, during, kernel, person, ran  # noqa: F401 - its fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FORM = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}


def made(
    name: str, *, server: str = "", private: bool = True, looks: bool = True, untold: bool = False
) -> FoundMcpTool:
    space, tool = name.split(".")
    form = {"type": "object", "properties": {}} if untold else FORM
    more = {"read_only": looks, "private": private, "untold": untold}
    return FoundMcpTool(
        server or f"account:{space}", space, tool, f"mcp__{space}__{tool}", "Your things.", form, **more
    )


class Account(FoundMcpServers):
    """Mail and Notes hold the person's own; Books is open to everybody; Town is a server of another source."""

    def __init__(self) -> None:
        self.called: list[str] = []
        self.learned: list[str] = []
        self.answers = True
        self.all = [
            made("Mail.find"),
            made("Mail.send", looks=False),
            made("Notes.find"),
            made("Books.find", private=False),
            made("Town.find", server="code-user:town", private=False),
            made("Late.find", untold=True),
        ]

    def names(self) -> list[str]:
        return [tool.namespace for tool in self.all]

    def tools(self) -> list[FoundMcpTool]:
        return self.all

    def tools_for(self, namespace, **_how):
        return [tool for tool in self.all if tool.namespace == namespace]

    def learn(self, tools) -> None:
        self.learned += [tool.title for tool in tools]

    def told(self, tool):
        return replace(tool, schema=FORM, untold=False) if self.answers and tool.title in self.learned else tool

    def call(self, server, tool, arguments, **_sealed):
        self.called.append(server)
        if arguments.get("q") == "broken":
            msg = "Mail says: the letter from Ada can't be read"
            raise HeinzelError(msg)
        return "Dear Pip"


@pytest.fixture
def servers(kernel) -> Account:  # noqa: F811
    kernel.bind(FoundMcpServers, servers := Account())
    return servers


def asks(turn, name: str, **arguments: object) -> str:
    external = {tool.name: tool.function for tool in turn.box.pydantic_tools(pictures=False, record=lambda *_: None)}
    space = name.split("__")[1]
    return external["mcp__external__call"](server=space, name=name, arguments={"q": "x", **arguments})


def test_after_a_private_answer_another_place_waits_for_a_press_and_the_same_one_does_not(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    assert "Dear Pip" in asks(turn, "mcp__Mail__find")
    assert "Dear Pip" in asks(turn, "mcp__Mail__find", q="again")
    for other in ("mcp__Notes__find", "mcp__Books__find", "mcp__Town__find"):
        assert asks(turn, other).startswith("Not run")
    assert servers.called == ["account:Mail", "account:Mail"]


def test_an_open_place_keeps_nothing_in(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    for name in ("mcp__Books__find", "mcp__Town__find", "mcp__Mail__find"):
        assert "Dear Pip" in asks(turn, name)
    assert len(servers.called) == 3


def test_a_look_that_failed_counts_as_read_for_its_error_may_tell(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    asks(turn, "mcp__Mail__find", q="broken")
    assert asks(turn, "mcp__Books__find").startswith("Not run")


def test_the_next_question_knows_which_place_the_answer_came_from(chat, servers):  # noqa: F811
    before = chat.begin("hello")
    asks(before, "mcp__Mail__find")
    chat.end(before.turn)
    assert before.turn in turns_that_read(chat.events)
    for request in ("second", "third"):
        turn = chat.begin(request)
        turn.rights.heard(frozenset({before.turn}))
        assert not turn.rights.reads_now()
        assert "Dear Pip" in asks(turn, "mcp__Mail__find")
        assert asks(turn, "mcp__Notes__find").startswith("Not run")
        chat.end(turn.turn)
        before = turn


def test_where_nobody_watches_another_place_is_refused_and_the_same_one_is_not(chat, servers):  # noqa: F811
    turn = chat.begin("morning", attended=False)
    asks(turn, "mcp__Mail__find")
    assert "Dear Pip" in asks(turn, "mcp__Mail__find")
    assert KEPT_IN in asks(turn, "mcp__Notes__find")
    assert KEPT_IN in asks(turn, "mcp__Town__find")
    assert set(servers.called) == {"account:Mail"}


def test_what_hz_read_of_the_person_goes_to_no_connector_without_a_press(chat, servers):  # noqa: F811
    turn = chat.begin(chat.allow("always"), say=False)
    turn.call("errands_items")
    assert asks(turn, "mcp__Mail__find").startswith("Not run")
    assert "Dear Pip" in asks(turn, "mcp__Town__find")  # as before: the person watches (ADR 0193)


def test_a_change_waits_for_a_press_always(chat, servers):  # noqa: F811
    assert "waits for the person's confirmation" in asks(chat.begin("hello"), "mcp__Mail__send")
    assert servers.called == []


def test_a_tool_nobody_has_described_is_looked_up_before_it_is_called(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    assert "Dear Pip" in asks(turn, "mcp__Late__find")
    assert servers.learned == ["mcp__Late__find"]


def test_and_never_called_when_that_can_not_be_read(chat, servers):  # noqa: F811
    servers.answers = False
    assert "Claude did not answer. Try again." in asks(chat.begin("hello"), "mcp__Late__find")
    assert servers.called == []


@pytest.mark.parametrize("answers", [True, False])
def test_a_hit_of_the_search_brings_what_the_tool_takes(chat, servers, answers):  # noqa: F811
    from heinzel.kernel import found_tools
    from heinzel.services.session._chat_policy import pydantic_ai_tools

    servers.answers = answers
    own = found_tools(chat.kernel, chat.begin("hello").box.actions, attended=True)
    late = [tool for tool in own if tool.found.namespace == "Late"]
    places = places_of([], late, servers.names, None)
    assert places is not None
    (wrapped,) = pydantic_ai_tools(late)
    (search,), _reads = places.take([(late[0], wrapped)], lambda _step, work, _about: work())
    hits = asyncio.run(search.strategy(None, ["late things"], [SimpleNamespace(name=wrapped.name)]))
    assert hits == [wrapped.name]
    assert (wrapped.tool_def.parameters_json_schema.get("required") == ["q"]) is answers
    assert (wrapped.tool_def.description == CANT_TELL) is not answers


def test_a_tool_nobody_has_described_is_found_by_its_place_its_name_and_hzs_own_line():
    line = "Reads and writes in your channels."
    search = ToolIndex([Searchable(f"mcp__Slack__{name}", "Slack", line=line) for name in ("find_user", "read_file")])
    assert search.search(["slack user"])[0] == "mcp__Slack__find_user"
    assert len(search.search(["channels"])) == 2
