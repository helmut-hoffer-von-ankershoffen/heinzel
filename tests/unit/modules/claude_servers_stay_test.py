"""MCP servers keep running for every chat and job, and what they offer is remembered (ADR 0162)."""

import json
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.claude import ClaudeService, _client, _connections
from heinzel.modules.system.claude._connections import DAY, FoundConnections
from heinzel.modules.system.claude._known_lists import KnownLists
from heinzel.modules.system.claude._pauses import PAUSES
from heinzel.modules.system.claude._shared_line import CALL
from heinzel.modules.system.claude._switch import SwitchStore
from heinzel.services.core._browser_relay import relay
from heinzel.spec._outcomes import SaidNo
from heinzel.spec._run_changes import Seal
from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

FAKE = str(Path(__file__).parents[2] / "_fake_mcp_server.py")
SECRET = "sk-live-NEVER-LOGGED"
WORDS = "code-user:words"


class Desk:
    """One person's folder with made-up servers, and every hz process that looks at it."""

    def __init__(self, folder: Path) -> None:
        self.home, self.log = folder / "home", folder / "calls.jsonl"
        self.store = SwitchStore(folder / "state" / "claude" / "servers.json")
        self.clock, self.day = [0.0], [1_000_000.0]
        self.made: list[FoundConnections] = []

    def has(self, **servers: dict[str, str]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        env = {"FAKE_MCP_LOG": str(self.log), "FAKE_SECRET": "${FAKE_TOKEN}"}
        entries = {
            name: {"command": sys.executable, "args": [FAKE], "env": {**env, **more}} for name, more in servers.items()
        }
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": entries}))

    def process(self, *, service: bool = False) -> FoundConnections:
        found = FoundConnections(self.home, self.store, clock=lambda: self.clock[0], environ={"FAKE_TOKEN": SECRET})
        found.now = lambda: self.day[0]
        self.made.append(found)
        if service:
            found.share()
        return found

    def seen(self, what: str) -> list[dict[str, object]]:
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [each for each in map(json.loads, lines) if what in each]


@pytest.fixture
def desk(tmp_path: Path) -> Iterator[Desk]:
    desk = Desk(tmp_path)
    desk.has(words={})
    yield desk
    for each in desk.made:
        each.stop_all()


def until(true) -> bool:
    deadline = time.monotonic() + process_hang()
    while not true() and time.monotonic() < deadline:
        time.sleep(scaled(0.02))
    return bool(true())


def names(found: FoundConnections) -> list[str]:
    return [tool.name for tool in found.tools()]


def names_while_asked(found: FoundConnections, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What an answer has while the server is asked beside it and says nothing until that answer is there."""
    read, asked, answered = _connections.list_tools, threading.Event(), threading.Event()

    def held(client: _client.Client) -> list[dict[str, object]]:
        asked.set()
        assert answered.wait(process_hang()), "the answer waited for the server"
        return read(client)

    with monkeypatch.context() as patched:
        patched.setattr(_connections, "list_tools", held)
        try:
            known = names(found)
            assert asked.wait(process_hang()), "the server was not asked beside the answer"
        finally:
            answered.set()
    return known


def test_what_a_server_offers_is_known_to_the_next_process_without_a_start(desk):
    offered = names(desk.process())
    assert len(desk.seen("start")) == 1
    assert names(desk.process()) == offered
    (row,) = desk.process().diagnostics()
    assert (row.known_tool_count, row.available, row.running) == (len(offered), True, False)
    assert len(desk.seen("start")) == 1


def test_a_look_starts_no_server_and_finds_what_the_service_asked_beside(desk):
    service = desk.process(service=True)
    assert service.listed() == []
    assert desk.seen("start") == []
    service.look_beside()
    assert until(service.listed)
    assert len(desk.seen("start")) == 1


def test_a_call_starts_the_server_and_does_not_ask_again_what_it_offers(desk):
    names(desk.process())
    assert desk.process().call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")
    assert (len(desk.seen("start")), len(desk.seen("listed"))) == (2, 1)


def test_another_program_behind_the_name_has_no_list_yet(desk):
    names(desk.process())
    desk.has(words={"FAKE_MCP_AFTER": "counts"})
    (row,) = desk.process().diagnostics()
    assert row.known_tool_count is None


def test_no_key_of_an_entry_is_in_a_remembered_list(desk, tmp_path, monkeypatch):
    said = [
        {"name": "ok", "description": f"Uses {SECRET}.", "inputSchema": {"type": "object"}, "more": SECRET},
        {"name": f"has-{SECRET}", "description": ""},
        {"name": "named", "inputSchema": {"type": "object", "properties": {SECRET: {}}}},
    ]
    monkeypatch.setattr(_connections, "list_tools", lambda _client: said)
    assert names(desk.process()) == ["ok"]
    files = [path for path in (tmp_path / "state").rglob("*") if path.is_file()]
    assert files
    assert not [path for path in files if SECRET in path.read_text()]
    assert {path.stat().st_mode & 0o077 for path in files} == {0}


def test_a_damaged_or_foreign_list_is_none_and_the_server_is_asked(desk, tmp_path):
    offered = names(desk.process())
    (path,) = (tmp_path / "state" / "claude" / "lists").glob("*.json")
    for damage in ('{"taken": 1, "listing": [{}]}', "[]", "{"):
        path.write_text(damage)
        assert names(desk.process()) == offered
    path.chmod(0o644)
    assert names(desk.process()) == offered
    assert len(desk.seen("start")) == 5


def test_a_list_nobody_asked_for_in_a_month_is_removed(tmp_path):
    lists = KnownLists(tmp_path / "lists")
    lists.put("old", "entry", [{"name": "a"}], time.time())
    lists.put("new", "entry", [{"name": "b"}], time.time() + 31 * DAY)
    assert KnownLists(tmp_path / "lists").get("old") is None


def test_the_service_asks_once_a_day_beside_the_answer(desk, tmp_path, monkeypatch):
    more = tmp_path / "more"
    desk.has(words={"FAKE_MCP_MORE": str(more)})
    service = desk.process(service=True)
    before = names(service)
    more.write_text("later")
    assert names(service) == before
    desk.day[0] += DAY + 1
    assert names_while_asked(service, monkeypatch) == before, "the answer gets what is known, at once"
    assert until(lambda: names(service) == [*before, "later"])
    assert len(desk.seen("start")) == 1


def test_a_new_key_in_the_entry_has_the_server_asked_again(desk, tmp_path, monkeypatch):
    """It is the same server, but another key may open other tools."""
    more = tmp_path / "more"
    desk.has(words={"FAKE_MCP_MORE": str(more), "API_TOKEN": "first"})
    before = names(desk.process())
    more.write_text("later")
    desk.has(words={"FAKE_MCP_MORE": str(more), "API_TOKEN": "second"})
    service = desk.process(service=True)
    assert names_while_asked(service, monkeypatch) == before, "the answer gets what is known, at once"
    assert until(lambda: names(service) == [*before, "later"])
    service.stop_all()
    more.unlink()
    desk.has(words={"FAKE_MCP_MORE": str(more), "API_TOKEN": "third"})
    assert names(desk.process()) == before, "without the service the process asks by itself"


def test_a_server_that_started_again_is_asked_beside_its_first_call(desk, tmp_path):
    more = tmp_path / "more"
    desk.has(words={"FAKE_MCP_MORE": str(more)})
    before = names(desk.process())
    more.write_text("since-the-update")
    service = desk.process(service=True)
    assert service.call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")
    assert until(lambda: names(service) == [*before, "since-the-update"])
    assert len(desk.seen("start")) == 2


def test_a_server_that_says_it_offers_other_tools_is_asked_again(desk, tmp_path):
    more = tmp_path / "more"
    desk.has(words={"FAKE_MCP_MORE": str(more)})
    service = desk.process(service=True)
    before = names(service)
    more.write_text("new")
    service.call(WORDS, "lookup", {"word": "a"})
    assert until(lambda: names(service) == [*before, "new"])
    assert len(desk.seen("start")) == 1


def test_a_server_that_takes_long_costs_the_answer_nothing(desk, monkeypatch):
    monkeypatch.setattr(_connections, "FIRST", scaled(0.2))
    names(desk.process())
    desk.has(words={}, chatty={"FAKE_MCP_CHATTY": "1"})
    service = desk.process(service=True)
    tools = service.tools()
    assert {tool.namespace for tool in tools} == {"words"}
    assert "still asks" in (service.problem("chatty") or "")


def test_two_calls_are_under_way_at_once_on_one_server(desk, monkeypatch):
    found = desk.process()
    names(found)
    monkeypatch.setattr(_client, "REQUEST_TIMEOUT", process_hang())

    def waits() -> None:
        with pytest.raises(HeinzelError):
            found.call(WORDS, "slow", {})

    slow = threading.Thread(target=waits, daemon=True)
    slow.start()
    assert until(lambda: [each for each in desk.seen("call") if each["call"] == "slow"])
    assert found.call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")
    assert slow.is_alive()
    desk.clock[0] = 1e6
    assert found.reap() == 0, "a server with a call under way is not idle"
    found.stop_all()
    slow.join(process_hang())
    assert len(desk.seen("start")) == 1


def test_a_server_that_breaks_is_started_again_after_pauses_that_grow(desk):
    desk.has(words={"FAKE_MCP_SEND": "exits"})
    found = desk.process()

    def breaks() -> None:
        with pytest.raises(HeinzelError, match="stopped"):
            found.call(WORDS, "send", {})

    breaks()
    breaks()  # the first time it is started again when it is needed
    starts = len(desk.seen("start"))
    assert starts == 2
    for pause in PAUSES:
        with pytest.raises(HeinzelError, match=r"hz tries it again in"):
            found.call(WORDS, "lookup", {"word": "a"})
        assert len(desk.seen("start")) == starts
        desk.clock[0] += pause + 1
        breaks()
        starts += 1
        assert len(desk.seen("start")) == starts
    found.restart(WORDS)  # the person's own press waits for nothing
    assert found.call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")


def test_a_run_uses_the_server_the_service_holds(desk):
    service = desk.process(service=True)
    run = desk.process()
    assert "lookup" in names(run)
    assert run.call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")
    assert desk.process().call(WORDS, "lookup", {"word": "b"}).startswith("lookup:")
    assert len(desk.seen("start")) == 1
    assert [row.running for row in service.status()] == [True]
    with pytest.raises(HeinzelError, match="refused the request"):
        run.call(WORDS, "fail", {})
    assert len(desk.seen("start")) == 1


def test_a_change_never_goes_over_the_line(desk, tmp_path):
    service = desk.process(service=True)
    names(service)
    given = {"arguments": {}, "same": []}
    for tool in ("send", "erase"):
        answer = relay(tmp_path / "state" / "claude", CALL, WORDS, tool, given)
        assert answer == {"failed": "A change at an MCP server runs only where its card is pressed; nothing was called"}
    assert not desk.seen("call")
    desk.process().call(WORDS, "send", {})  # where the press arrived, with a server of its own
    assert len(desk.seen("start")) == 2


def test_the_service_calls_only_the_program_and_the_tool_the_yes_was_for(desk, tmp_path):
    service = desk.process(service=True)
    key = b"k" * 32
    [mark] = [tool.mark for tool in service.tools_for("words") if tool.name == "lookup"]
    right = Seal(key, service.stamp("words", key), mark)
    assert desk.process().call(WORDS, "lookup", {}, same=right).startswith("lookup:")
    folder = tmp_path / "state" / "claude"
    wrong = [
        [key.hex(), "0" * 64, mark],
        [key.hex(), right.stamp, "0" * 32],
        [key.hex(), right.stamp],
        ["not hex", right.stamp, mark],
        [key.hex(), "", mark],
        [key.hex(), right.stamp, None],
        None,
    ]
    for same in wrong:
        answer = relay(folder, CALL, WORDS, "lookup", {"arguments": {}, "same": same})
        assert "failed" in (answer or {}), same
    assert len(desk.seen("call")) == 1


def test_what_the_service_can_not_start_the_process_starts_itself(desk):
    names(desk.process())
    service = desk.process(service=True)
    service._environ = {}  # the service was started without the variable the entry names
    assert desk.process().call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")
    assert len(desk.seen("start")) == 2


def test_a_no_of_the_tool_stays_a_no_over_the_line(desk, monkeypatch):
    service = desk.process(service=True)
    names(service)
    monkeypatch.setattr(service, "call", lambda *_a, **_k: SaidNo("Error: no such word"))
    said = desk.process().call(WORDS, "lookup", {"word": "a"})
    assert isinstance(said, SaidNo)


def test_after_the_service_ended_a_process_has_servers_of_its_own(desk):
    service = desk.process(service=True)
    names(service)
    service.stop_all()
    assert desk.process().call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")
    assert len(desk.seen("start")) == 2


def test_a_server_switched_off_elsewhere_ends_and_its_list_goes(desk, tmp_path, monkeypatch):
    found = FoundConnections(desk.home, desk.store, idle=scaled(0.2), clock=lambda: 0.0, environ={"FAKE_TOKEN": SECRET})
    desk.made.append(found)
    found.call(WORDS, "lookup", {"word": "a"})
    ClaudeService(desk.home, desk.store).switch(WORDS, on=False)
    assert until(lambda: not list((tmp_path / "state" / "claude" / "lists").glob("*.json")))
    assert not found.status()
