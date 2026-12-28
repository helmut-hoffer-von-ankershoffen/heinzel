"""The small server for outside agents: its tools, the line to the hz that runs, and what a token may (ADR 0247)."""

import asyncio
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from heinzel import HeinzelError
from heinzel.heads import _crew_server
from heinzel.services.session import _outside_crew
from heinzel.services.session._outside_crew import (
    NO_ANSWER,
    NOT_THERE,
    TOOLS,
    WAITING,
    NoAnswerError,
    OutsideCrew,
    ask,
    called,
    open_line,
)
from heinzel.testing import scaled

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


def test_a_look_since_the_last_one_goes_all_the_way_to_hz(folder):
    crew, server = Told(), MCPServer(name="crew")
    _crew_server.mount(server, lambda tool, arguments, client: ask(folder, "Claude", tool.name, arguments, client))
    line = open_line(folder, crew)
    try:
        asyncio.run(server.call_tool("task_look", {"since": "2026-12-28T12:00:00Z", "wait": 0}))
    finally:
        line.close()
    assert crew.calls == [("here:Claude", "task_look", {"since": "2026-12-28T12:00:00Z", "wait": 0})]


def test_what_a_tool_does_not_take_is_refused_and_not_dropped():
    given, server = [], MCPServer(name="crew")
    _crew_server.mount(server, lambda _tool, arguments, _client: given.append(arguments) or {})
    with pytest.raises(ToolError, match="heinzel"):
        asyncio.run(server.call_tool("task_give", {"task": "Count", "heinzel": "Birch"}))
    assert given == []
    assert all(tool.input_schema["additionalProperties"] is False for tool in tools_of(server).values())


def test_looks_that_wait_leave_places_for_whoever_has_work(folder):
    go_on, begun = threading.Event(), threading.Semaphore(0)

    class Waits(Told):
        def call(self, agent, tool, arguments):
            if arguments.get("wait"):
                begun.release()
                go_on.wait(scaled(20))
            return super().call(agent, tool, arguments)

    crew = Waits()
    line = open_line(folder, crew)
    looks = [threading.Thread(target=ask, args=(folder, "Claude", "task_look", {"wait": 50})) for _ in range(WAITING)]
    try:
        for each in looks:
            each.start()
        assert all(begun.acquire(timeout=scaled(20)) for _ in looks)
        assert ask(folder, "Claude", "task_look", {"wait": 50}) == {"task": "task-1"}
        assert crew.calls == [("here:Claude", "task_look", {"wait": 0})], "one more is answered at once"
        assert ask(folder, "Claude", "task_give", {"task": "Count"}) == {"task": "task-1"}
    finally:
        go_on.set()
        for each in looks:
            each.join(scaled(20))
        line.close()


def test_without_an_answer_the_agent_hears_how_not_to_make_a_second_task(folder, monkeypatch):
    monkeypatch.setattr(_outside_crew, "relay", lambda *_: {"error": "The browser call got no answer from hz"})
    with pytest.raises(NoAnswerError) as refused:
        ask(folder, "Claude", "task_give", {"task": "Count"})
    assert str(refused.value) == NO_ANSWER
    with pytest.raises(HeinzelError, match="too long"):
        ask(folder, "Claude", "task_give", {"task": "\U0001f600" * 8000})


def test_another_hz_that_came_and_went_does_not_take_the_line_away(folder):
    line = open_line(folder, Told())
    try:
        open_line(folder, Told()).close()
        line._look()  # as every few seconds
        assert ask(folder, "Claude", "crew_find", {}) == {"task": "task-1"}
    finally:
        line.close()
    assert not line.path.exists()
    line._look()
    with pytest.raises(NoAnswerError, match="No Heinzel is there"):
        ask(folder, "Claude", "crew_find", {})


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


def test_it_keeps_its_compiled_code_out_of_the_tool_before_it_serves(monkeypatch, tmp_path):
    """Claude or Codex keeps it running for days, while hz is updated under it."""
    prefix = tmp_path / "tools/heinzel"
    prefix.mkdir(parents=True)
    (prefix / "uv-receipt.toml").touch()
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(sys, "pycache_prefix", None)
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", "")
    monkeypatch.setenv("HZ_CACHE_DIR", str(tmp_path / "cache"))
    seen = []
    monkeypatch.setattr(_crew_server.MCPServer, "run", lambda _self, _how: seen.append(sys.pycache_prefix))
    _crew_server.serve("Claude Code")
    assert seen == [str(tmp_path / "cache/pycache")]
