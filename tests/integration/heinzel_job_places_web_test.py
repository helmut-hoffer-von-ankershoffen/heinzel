"""From the place's name over the card and the run to the press that changes something, over the web API (ADR 0197).

The place is a real MCP server program; what the Heinzel's model says is written down here.
"""

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heinzel import CurrentUser
from heinzel.kernel import FoundMcpServers
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._switch import SwitchStore
from heinzel.testing.transports import WebHarness
from tests.unit.modules.heinzel_job_places_test import CHANGE, LOOK, Reader

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
FAKE = str(Path(__file__).parents[1] / "_fake_mcp_server.py")
WORDS = "mcp:words"


@pytest.fixture
def calls(tmp_path) -> Path:
    return tmp_path / "calls.jsonl"


@pytest.fixture
def pip(make_kernel, tmp_path, calls):
    home = tmp_path / "home"
    home.mkdir()
    entry = {"command": sys.executable, "args": [FAKE], "env": {"FAKE_MCP_LOG": str(calls)}}
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"words": entry}}))
    kernel = make_kernel(builtins=True)
    found = FoundConnections(home, SwitchStore(tmp_path / "switch" / "servers.json"))
    kernel.bind(FoundMcpServers, found)
    with kernel.resolve(CurrentUser).local("cli"):
        yield Reader(kernel)
    found.stop_all()


@pytest.fixture
def app(pip) -> TestClient:
    return WebHarness(pip.kernel, token=TOKEN, port=8966).client()


def test_a_person_names_a_place_and_later_presses_the_change_a_run_prepared(app, pip, calls):
    def post(path, params=None, **body):
        answer = app.post(f"/api/{path}", headers=AUTH, json=body, params=params)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def get(path, **params):
        return app.get(f"/api/{path}", headers=AUTH, params=params).json()

    def called():
        lines = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
        return [each["call"] for each in lines if "call" in each]

    assert {"place": WORDS, "name": "Words"} in get("heinzel/job-places")
    wish = {"may": [{"kind": "tools", "place": WORDS, "changes": True, "name": "My bank", "looks": ["nothing"]}]}
    ask = post("heinzel/ask-access", session_id=pip.session, access=wish)
    [card] = ask["access"]["may"]
    assert (card["name"], card["looks"], card["prepares"]) == ("Words", ["lookup", "slow", "fail"], ["send"])
    post("heinzel/answer-ask", session_id=pip.session, ask_id=ask["ask_id"], digest=ask["digest"], yes=True)
    pip.steps = [
        (LOOK, {"place": WORDS, "name": "lookup", "arguments": {"word": "Heinzel"}}),
        (LOOK, {"place": "hz", "name": "system_status", "arguments": {}}),
        (CHANGE, {"place": WORDS, "name": "send", "arguments": {}}),
    ]
    run = pip.look()
    assert "your person has not let you use hz by yourself" in pip.said[2]
    assert run.report.startswith("Prepared for your press in this chat:\n\n- Words: send\n\n")
    assert called() == ["lookup"]
    [chat] = get("system/runner/chat/heinzel-actions", durable_session=pip.session)
    [action] = chat["actions"]
    assert (action["status"], action["run"].partition("/")[2]) == ("pending", run.run_id)
    after = post("system/runner/chat/confirm", params={"session": chat["id"], "action": action["id"]})
    assert after["actions"][0]["status"] == "done"
    assert called() == ["lookup", "send"]
