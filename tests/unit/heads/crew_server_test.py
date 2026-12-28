"""The small server for outside agents: its tools, the line to the hz that runs, and what a token may (ADR 0247)."""

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from heinzel import HeinzelError
from heinzel.heads import _crew_server
from heinzel.services.session._outside_crew import NOT_THERE, TOOLS, OutsideCrew, ask, called, open_line

pytestmark = pytest.mark.unit


class Told(OutsideCrew):
    """A crew that says what it was asked."""

    is_on = tokens_too = True

    def __init__(self):
        self.calls = []
        self.programs = []

    def call(self, agent, tool, arguments):
        self.calls.append((agent.key, tool, arguments))
        self.programs.append(agent.client)
        if arguments.get("task") == "forbidden":
            msg = "That is refused"
            raise HeinzelError(msg)
        if arguments.get("task") == "broken":
            msg = "a secret of hz"
            raise RuntimeError(msg)
        return {"task": "task-1"}


@pytest.fixture
def folder():
    with tempfile.TemporaryDirectory() as short:  # the path of a socket may be only about 100 letters long
        yield Path(short).resolve()


def test_a_call_of_the_small_server_reaches_the_hz_that_runs(folder):
    crew = Told()
    line = open_line(folder, crew)
    try:
        given = ask(folder, " Claude  on the Pro ", "task_give", {"task": "Count"}, "claude-code")
        assert given == {"task": "task-1"}
        assert crew.programs == ["claude-code"]
        assert crew.calls == [("here:Claude on the Pro", "task_give", {"task": "Count"})]
        with pytest.raises(HeinzelError, match="That is refused"):
            ask(folder, "Claude", "task_give", {"task": "forbidden"})
        with pytest.raises(HeinzelError, match="Something in hz broke"):
            ask(folder, "Claude", "task_give", {"task": "broken"})
        with pytest.raises(HeinzelError, match="no such tool"):
            ask(folder, "Claude", "heinzel_session", {})
    finally:
        line.close()


def test_without_a_running_hz_the_agent_hears_that_nobody_is_there(folder):
    with pytest.raises(HeinzelError) as refused:
        ask(folder, "Claude", "crew_find", {})
    assert str(refused.value) == NOT_THERE


@pytest.mark.parametrize("name", ["", "  ", "\n\t", "x" * 61])
def test_an_agent_needs_a_name(name):
    with pytest.raises(HeinzelError, match="Give the agent a name"):
        called(name)


def tools_of(server):
    return {each.name: each for each in asyncio.run(server.list_tools())}


def test_the_small_server_has_these_tools_and_no_other():
    server = MCPServer(name="crew")
    _crew_server.mount(server, lambda tool, arguments: {})
    tools = tools_of(server)
    assert set(tools) == {each.name for each in TOOLS}
    assert tools["task_give"].input_schema["required"] == ["task"]
    assert set(tools["task_look"].input_schema["properties"]) == {"task", "since", "wait"}
    for tool in tools.values():
        assert all(each.get("description") for each in tool.input_schema["properties"].values()), tool.name
    assert tools["crew_find"].annotations.read_only_hint
    assert not tools["task_stop"].annotations.read_only_hint


@pytest.mark.parametrize(
    ("scopes", "tool", "may"),
    [
        (["hz:read"], "crew_find", True),
        (["hz:read"], "task_give", False),
        (["hz:read", "hz:write"], "task_give", True),
    ],
)
def test_a_token_that_only_reads_gives_no_task(monkeypatch, scopes, tool, may):
    crew, server = Told(), MCPServer(name="http")
    kernel = SimpleNamespace(provides=lambda _: True, resolve=lambda _: crew)
    access = SimpleNamespace(subject="nele", client_id="key-1", scopes=scopes)
    monkeypatch.setattr(_crew_server, "get_access_token", lambda: access)
    _crew_server.mount_for_tokens(server, kernel)
    given = {"task": "Count"} if tool == "task_give" else {}
    if may:
        asyncio.run(server.call_tool(tool, given))
        [(who, called, told)] = crew.calls
        assert (who, called) == ("token:nele", tool)
        assert given.items() <= told.items()
    else:
        with pytest.raises(ToolError, match="may only look"):
            asyncio.run(server.call_tool(tool, given))
        assert crew.calls == []


def test_without_a_token_nothing_is_done(monkeypatch):
    crew, server = Told(), MCPServer(name="http")
    monkeypatch.setattr(_crew_server, "get_access_token", lambda: None)
    _crew_server.mount_for_tokens(server, SimpleNamespace(provides=lambda _: True, resolve=lambda _: crew))
    with pytest.raises(ToolError, match="bearer token"):
        asyncio.run(server.call_tool("crew_find", {}))
    assert crew.calls == []


def test_http_does_not_show_the_tools_while_the_person_has_not_switched_them_on():
    crew, server = Told(), MCPServer(name="http")
    crew.tokens_too = False  # though programs on this Mac are let in
    kernel = SimpleNamespace(provides=lambda _: True, resolve=lambda _: crew)
    _crew_server.mount_for_tokens(server, kernel)
    assert asyncio.run(server.list_tools()) == []
