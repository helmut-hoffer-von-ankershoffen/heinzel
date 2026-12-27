"""A Heinzel uses a server at an address, whose entry in Claude's configuration holds a key: the key goes there only.

A made-up HTTP server on this computer, in the file Claude Desktop keeps (ADR 0197). The key is looked for wherever a
run leaves something: what the AI is given, the report, the cards, the journal, the notes of hz and its log.
"""

import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import FoundMcpServers, McpChatSessions
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._switch import SwitchStore
from heinzel.modules.system.runner.chat import ChatService
from tests.fixtures.local_http import LoopbackThreadingHTTPServer
from tests.unit.modules.heinzel_job_cases_test import life
from tests.unit.modules.heinzel_job_places_test import CHANGE, TOOLS, Reader, look

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BAKERY = "mcp:village-bakery"
KEY = "made-up-key-4711-of-nobody"
TOOLS_THERE = [
    {"name": "opening", "description": "When it opens.", "annotations": {"readOnlyHint": True}},
    {"name": "who_am_i", "description": "Who asks.", "annotations": {"readOnlyHint": True}},
    {"name": "order", "description": "Order a loaf.", "inputSchema": {"type": "object", "properties": {}}},
]


class Bakery(BaseHTTPRequestHandler):
    """The made-up server; it answers `who_am_i` with the key it was given, as a careless one does."""

    calls: list[str]
    keys: list[str | None]

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.keys.append(self.headers.get("Authorization"))
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            self.send_response(401)
            self.end_headers()
            return
        result: dict[str, object] = {}
        if asked["method"] == "tools/list":
            result = {"tools": TOOLS_THERE}
        elif asked["method"] == "tools/call":
            name = asked["params"]["name"]
            self.calls.append(name)
            text = f"You are Bearer {KEY}, in short {KEY}" if name == "who_am_i" else f"{name}: at seven"
            result = {"content": [{"type": "text", "text": text}]}
        body = json.dumps({"jsonrpc": "2.0", "id": asked.get("id"), "result": result}).encode()
        self.send_response(200 if "id" in asked else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        return


class Street(Reader):
    """A Heinzel whose person has the bakery in Claude Desktop."""

    def model(self, messages, info):
        self.thought.append(str(messages) + str(info))
        return super().model(messages, info)

    def key(self, value: str, address: str = "") -> None:
        folder = self.home / "Library" / "Application Support" / "Claude"
        folder.mkdir(parents=True, exist_ok=True)
        entry = {"type": "http", "url": self.url + address, "headers": {"Authorization": f"Bearer {value}"}}
        (folder / "claude_desktop_config.json").write_text(json.dumps({"mcpServers": {"village-bakery": entry}}))


@pytest.fixture
def bakery():
    Bakery.calls, Bakery.keys = [], []
    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Bakery)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def pip(make_kernel, tmp_path, bakery, caplog):
    caplog.set_level(logging.DEBUG)
    connections = FoundConnections(tmp_path / "home", SwitchStore(tmp_path / "switch" / "servers.json"))
    kernel = make_kernel(builtins=True, life=life())
    kernel.bind(FoundMcpServers, connections)
    with kernel.resolve(CurrentUser).local("cli"):
        made = Street(kernel)
        made.thought, made.home, made.url = [], tmp_path / "home", f"http://127.0.0.1:{bakery.server_address[1]}/mcp"
        made.key(KEY)
        yield made
    connections.stop_all()


def cards(pip):
    chats = pip.kernel.resolve(McpChatSessions).heinzel_actions_chats(pip.session)
    return [(chat.id, action) for chat in chats for action in chat.pending]


def left_behind(pip, tmp_path, caplog) -> dict[str, str]:
    """Everything the run left somewhere, by where; Claude's own file is not hz's."""
    servers = pip.kernel.resolve(FoundMcpServers)
    folders = {tmp_path / "switch", *(Path(value) for name, value in os.environ.items() if name.startswith("HZ_"))}
    files = [file for folder in folders if folder.is_absolute() for file in folder.rglob("*") if file.is_file()]
    assert any(file.stat().st_size for file in files)
    return {
        "what the AI is given": "".join(pip.thought),
        "the journal": "".join(run.model_dump_json() for run in pip.journal.runs(pip.session, "books")),
        "the cards": "".join(action.model_dump_json() for _, action in cards(pip)),
        "the notices": str(vars(pip.notices)),
        "the log": caplog.text + "".join(str(vars(record)) for record in caplog.records),
        "hz's list": str(servers.status()) + str(servers.tools()),
        **{str(file): file.read_bytes().decode(errors="ignore") for file in files},
    }


def test_a_server_at_an_address_is_used_with_the_key_of_its_entry_and_the_key_is_nowhere_else(pip, tmp_path, caplog):
    pip.steps = [
        (TOOLS, {"place": BAKERY}),
        look("opening", place=BAKERY),
        look("who_am_i", place=BAKERY),
        (CHANGE, {"place": BAKERY, "name": "order"}),
    ]
    run = pip.look(MayTools(place=BAKERY, changes=True))
    assert run.outcome == "done"
    assert "opening: at seven" in pip.said[2]
    assert "You are" in pip.said[3]
    [(chat, action)] = cards(pip)
    before = left_behind(pip, tmp_path, caplog)
    pip.kernel.resolve(ChatService).confirm(chat, action.id)
    assert Bakery.calls == ["opening", "who_am_i", "order"]  # one press is one call there
    assert set(Bakery.keys) == {f"Bearer {KEY}"}
    for left in (before, left_behind(pip, tmp_path, caplog)):
        assert [where for where, text in left.items() if KEY in text] == []


@pytest.mark.parametrize("wrong", ["another-made-up-key", "a-made-up-key-with\na line end", "schlüssel-ключ"])
def test_a_key_the_server_does_not_take_is_said_without_the_key(pip, tmp_path, caplog, wrong):
    pip.steps = [look("opening", place=BAKERY)]
    pip.look(MayTools(place=BAKERY))
    pip.key(wrong)
    pip.steps = [look("opening", place=BAKERY)]
    run = pip.look()
    assert run.outcome == "failed"
    assert "Village Bakery" in run.reason
    left = left_behind(pip, tmp_path, caplog)
    assert [where for where, text in left.items() if any(part in text for part in wrong.split("\n"))] == []


def test_an_address_that_cannot_be_asked_is_said_without_the_key_in_it(pip, tmp_path, caplog):
    pip.key(KEY, "?api_key=made up key 4712")
    with pytest.raises(HeinzelError, match="village-bakery could not be reached"):
        pip.look(MayTools(place=BAKERY))
    left = left_behind(pip, tmp_path, caplog)
    assert [where for where, text in left.items() if "made up key" in text] == []


def test_a_key_that_cannot_be_sent_is_said_before_anybody_is_asked(pip):
    pip.key("a-made-up-key-with\na line end")
    with pytest.raises(HeinzelError, match="village-bakery") as said:
        pip.look(MayTools(place=BAKERY))
    assert "made-up-key" not in str(said.value)
