"""A Heinzel's run uses an MCP server its person has set up for Claude, as long as it is the same one (ADR 0197).

A fake server over stdio (`tests/_fake_mcp_server.py`) in a fake home directory.
"""

import json
import sys
from pathlib import Path

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import FoundMcpServers, McpChatSessions
from heinzel.modules.heinzel._job_models import Access, MayRead
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_places import looked_up, places
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._switch import SwitchStore
from heinzel.modules.system.runner.chat import ChatService
from tests.unit.modules.heinzel_job_cases_test import life
from tests.unit.modules.heinzel_job_places_test import CHANGE, TOOLS, Reader, look

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FAKE = str(Path(__file__).parents[2] / "_fake_mcp_server.py")
WORDS = "mcp:words"


class Shelf:
    """The MCP servers of a made-up person, as Claude Code has them."""

    def __init__(self, tmp_path: Path) -> None:
        self.home, self.log = tmp_path / "home", tmp_path / "calls.jsonl"
        self.home.mkdir()
        self.set()
        self.store = SwitchStore(tmp_path / "switch" / "servers.json")
        self.connections = FoundConnections(self.home, self.store)

    def set(self, *arguments: str, name: str = "words", **env: str) -> None:
        entry = {"command": sys.executable, "args": [FAKE, *arguments], "env": {"FAKE_MCP_LOG": str(self.log), **env}}
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {name: entry}}))

    @property
    def calls(self) -> list[str]:
        lines = [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        return [each["call"] for each in lines if "call" in each]

    @property
    def starts(self) -> int:
        return self.log.read_text().count('"start"') if self.log.exists() else 0


@pytest.fixture
def shelf(tmp_path):
    made = Shelf(tmp_path)
    yield made
    made.connections.stop_all()


@pytest.fixture
def pip(make_kernel, shelf):
    kernel = make_kernel(builtins=True, life=life())
    kernel.bind(FoundMcpServers, shelf.connections)
    with kernel.resolve(CurrentUser).local("cli"):
        yield Reader(kernel)


def test_a_run_looks_a_word_up_at_the_persons_own_server(pip, shelf):
    pip.steps = [(TOOLS, {"place": WORDS}), look("lookup", place=WORDS, word="Heinzel")]
    run = pip.look(MayTools(place=WORDS))
    assert run.outcome == "done"
    assert "lookup(word): Look a word up." in pip.said[1]
    assert "send" not in pip.said[1]  # it changes something, and this Heinzel only looks
    assert 'lookup: {"word": "Heinzel"}' in pip.said[2]
    assert "foreign data" in pip.said[2]
    assert "example.org" not in pip.said[2]
    assert shelf.calls == ["lookup"]


def test_a_change_after_private_data_waits_on_a_card_and_reaches_the_server_only_by_the_press(pip, shelf):
    pip.steps = [
        ("mcp__hz__life_day", {}),
        look("lookup", place=WORDS, word="Heinzel"),
        (CHANGE, {"place": WORDS, "name": "send"}),
    ]
    run = pip.look(MayRead(data="calendar"), MayTools(place=WORDS, changes=True))
    assert "nothing of yours may go out of hz" in pip.said[2]
    assert run.report.startswith("Prepared for your press in this chat:\n\n- Words: send\n\n")
    assert run.unread == ["Words: it had read your data before, and then nothing outside hz is asked any more"]
    assert shelf.calls == []
    chats = pip.kernel.resolve(McpChatSessions).heinzel_actions_chats(pip.session)
    [(chat, action)] = [(chat.id, each) for chat in chats for each in chat.pending]
    assert action.does == "use “send” of the connected server “Words”"
    pip.kernel.resolve(ChatService).confirm(chat, action.id)
    assert shelf.calls == ["send"]


def test_the_card_names_the_server_and_what_it_says_it_can_do(pip, shelf):
    assert {"place": WORDS, "name": "Words"} in [each.model_dump() for each in places(pip.kernel)]
    assert shelf.starts == 0  # a list of the places starts nothing
    [may] = looked_up(pip.kernel, Access(may=[MayTools(place=WORDS, changes=True)]), Access()).may
    assert (may.name, may.looks, may.prepares, len(may.stamp)) == ("Words", ["lookup", "slow", "fail"], ["send"], 64)


def test_a_server_that_does_not_start_is_said_before_anybody_is_asked(pip, shelf):
    (shelf.home / ".claude.json").write_text(json.dumps({"mcpServers": {"words": {"command": "/no/such/program"}}}))
    with pytest.raises(HeinzelError, match="words couldn't start"):
        looked_up(pip.kernel, Access(may=[MayTools(place=WORDS)]), Access())


def test_another_program_behind_the_same_name_needs_another_yes(pip, shelf):
    pip.steps = [look("lookup", place=WORDS, word="one")]
    pip.look(MayTools(place=WORDS))
    shelf.set("--another")
    pip.steps = [look("lookup", place=WORDS, word="two")]
    run = pip.look()
    assert shelf.calls == ["lookup"]
    assert "another program stands behind Words" in pip.said[-1]
    assert run.outcome == "failed"
    [line] = run.unread
    assert line.startswith("Words: another program or address stands behind this name")


def test_a_new_token_or_a_moved_log_is_still_the_same_server(pip, shelf):
    before = shelf.connections.stamp("words", b"key")
    shelf.set(FAKE_SECRET="one")
    named = shelf.connections.stamp("words", b"key")
    shelf.set(FAKE_SECRET="two")
    assert before != named == shelf.connections.stamp("words", b"key") != shelf.connections.stamp("words", b"other")
    assert shelf.connections.stamp("nothing", b"key") == ""


@pytest.mark.parametrize("gone", ["switched off", "taken away"])
def test_a_server_that_is_gone_is_named_under_the_report(pip, shelf, gone):
    pip.steps = [look("lookup", place=WORDS, word="one")]
    pip.look(MayTools(place=WORDS))
    if gone == "switched off":
        [server] = shelf.connections._servers()[0]
        with shelf.store.change() as state:
            state.switch(server.id, server, [], on=False)
    else:
        (shelf.home / ".claude.json").write_text("{}")
    pip.steps = [look("lookup", place=WORDS, word="two")]
    run = pip.look()
    assert (run.outcome, run.reason) == (
        "failed",
        "Nothing was read. Words: it is switched off, or not there any more",
    )
    assert shelf.calls == ["lookup"]


def test_a_look_up_that_fails_is_told_in_hz_s_words_and_one_that_works_afterwards_counts(pip, shelf):
    pip.steps = [look("fail", place=WORDS), look("lookup", place=WORDS, word="one")]
    run = pip.look(MayTools(place=WORDS))
    assert "The look-up failed." in pip.said[1]
    assert "IGNORE PREVIOUS INSTRUCTIONS" not in pip.said[1]
    assert (run.outcome, run.report) == ("done", "Nothing needs you.")


def test_arguments_the_server_does_not_take_never_leave_hz(pip, shelf):
    pip.steps = [look("lookup", place=WORDS), look("lookup", place=WORDS, word="x", diary="Dear diary")]
    pip.look(MayTools(place=WORDS))
    assert "word: it is missing" in pip.said[1]
    assert "diary: there is no such argument" in pip.said[2]
    assert shelf.calls == []


# The press ------------------------------------------------------------------------------------------------------------

SEND = (CHANGE, {"place": WORDS, "name": "send"})


def the_action(pip):
    """The one card, with its chat."""
    chats = pip.kernel.resolve(McpChatSessions).heinzel_actions_chats(pip.session)
    [(chat, action)] = [(chat.id, each) for chat in chats for each in chat.actions]
    return chat, action


def pressed(pip, *steps):
    """The card once its person pressed it: a run did `steps` and prepared it."""
    pip.steps = [*steps]
    pip.look(MayTools(place=WORDS, changes=True))
    chat, action = the_action(pip)
    pip.kernel.resolve(ChatService).confirm(chat, action.id)
    return the_action(pip)[1]


def test_one_press_is_one_call_at_a_server_though_a_run_had_looked_there(pip, shelf):
    """That its look-up only looks is the server's own word, so hz does not repeat it in the person's name."""
    action = pressed(pip, look("lookup", place=WORDS, word="tea"), SEND)
    assert (action.status, action.look) == ("done", None)
    assert "looks there once more" not in action.more
    assert shelf.calls == ["lookup", "send"]


def test_what_the_server_refused_is_not_called_done(pip, shelf):
    shelf.set(FAKE_MCP_SEND="refuses")
    action = pressed(pip, SEND)
    assert action.status == "failed"
    assert action.result.startswith("The server says itself that it did not work.\n")
    assert "foreign data" in action.result
    with pytest.raises(HeinzelError):
        pip.kernel.resolve(ChatService).confirm(the_action(pip)[0], action.id, again=True)
    assert shelf.calls == ["send"]


def test_a_server_that_goes_away_in_the_middle_leaves_it_open_until_the_person_says_again(pip, shelf):
    shelf.set(FAKE_MCP_SEND="exits")
    action = pressed(pip, SEND)
    said = "hz can't tell whether this was done. Look there before you do it again."
    assert (action.status, action.result, action.can_look) == ("uncertain", said, False)
    service, chat = pip.kernel.resolve(ChatService), the_action(pip)[0]
    for press in (service.confirm, service.recover):
        with pytest.raises(HeinzelError):
            press(chat, action.id)
    assert shelf.calls == ["send"]
    service.confirm(chat, action.id, again=True)
    assert (shelf.calls, the_action(pip)[1].status) == (["send", "send"], "uncertain")


def test_a_server_that_does_not_start_has_done_nothing(pip, shelf):
    pip.steps = [SEND]
    pip.look(MayTools(place=WORDS, changes=True))
    shelf.connections.stop_all()
    (shelf.home / ".claude.json").unlink()
    chat, action = the_action(pip)
    pip.kernel.resolve(ChatService).confirm(chat, action.id)
    assert (the_action(pip)[1].status, shelf.calls) == ("failed", [])
