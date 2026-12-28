"""An MCP server that did not answer may have done it all the same; one that said no has not (ADR 0197)."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from heinzel.modules.system.claude import _client
from heinzel.modules.system.claude._client import HttpClient, McpClientError, StdioClient, call_tool
from heinzel.modules.system.claude._launch import Launch
from heinzel.spec._outcomes import SaidNo, UnknownOutcomeError, nobody_knows
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.unit

FAKE = str(Path(__file__).parents[2] / "_fake_mcp_server.py")


class Handler(BaseHTTPRequestHandler):
    """Answers a call as the tool's name says."""

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        tool = body.get("params", {}).get("name", "ok")
        if tool == "who":
            said = {"content": [{"type": "text", "text": self.headers["User-Agent"]}]}
            self.said(200, json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": said}).encode())
            return
        if tool == "cut":  # the server read it, and the line goes dead
            self.close_connection = True
            return
        if tool.isdigit():
            self.said(int(tool), b"")
        elif tool == "accepted" or "id" not in body:
            self.said(202, b"")
        elif tool == "garbage":
            self.said(200, b"<html>")
        else:
            error = {"error": {"code": -32602, "message": "no"}} if tool == "refused" else {"result": {}}
            self.said(200, json.dumps({"jsonrpc": "2.0", "id": body["id"], **error}).encode())

    def said(self, status: int, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture
def remote():
    httpd = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    client = HttpClient("shop", Launch("http", url=f"http://127.0.0.1:{httpd.server_address[1]}/mcp"))
    client.start()
    yield client, httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize("tool", ["500", "502", "cut", "garbage", "accepted"])
def test_what_broke_at_a_server_that_had_the_call_is_not_known(remote, tool):
    with pytest.raises(UnknownOutcomeError) as caught:
        call_tool(remote[0], tool, {})
    assert isinstance(caught.value, McpClientError)


@pytest.mark.parametrize("tool", ["400", "401", "404", "429", "refused"])
def test_what_a_server_refused_was_not_done(remote, tool):
    with pytest.raises(McpClientError) as caught:
        call_tool(remote[0], tool, {})
    assert not nobody_knows(caught.value)


def test_a_server_reads_the_name_of_hz_and_not_that_of_the_language_it_is_written_in(remote):
    """Many servers refuse everything that calls itself Python, before they look at the request."""
    assert call_tool(remote[0], "who", {}) == "hz/1"


@pytest.mark.parametrize(
    ("code", "words"), [("401", "it needs a sign-in"), ("403", "answers only the apps its maker knows")]
)
def test_only_a_server_that_asks_for_a_sign_in_is_said_to_want_one(remote, code, words):
    with pytest.raises(McpClientError, match=words):
        call_tool(remote[0], code, {})


def test_a_server_that_is_not_there_has_done_nothing(remote):
    client, httpd = remote
    httpd.shutdown()
    httpd.server_close()
    with pytest.raises(McpClientError, match="could not be reached") as caught:
        call_tool(client, "ok", {})
    assert not nobody_knows(caught.value)


@pytest.fixture
def local(tmp_path):
    made = []

    def start(**env: str) -> StdioClient:
        client = StdioClient("words", Launch("stdio", [sys.executable, FAKE], env=env, cwd=tmp_path))
        client.start()
        made.append(client)
        return client

    yield start
    for each in made:
        each.stop()


def test_a_program_that_does_not_answer_in_time_or_ends_is_not_known(local, monkeypatch):
    with pytest.raises(UnknownOutcomeError, match="stopped"):
        call_tool(local(FAKE_MCP_SEND="exits"), "send", {})
    monkeypatch.setattr(_client, "REQUEST_TIMEOUT", 0.5)
    with pytest.raises(UnknownOutcomeError, match="did not answer"):
        call_tool(local(), "slow", {})


def test_a_program_that_answers_an_error_has_not_done_it(local):
    with pytest.raises(McpClientError) as caught:
        call_tool(local(), "fail", {})
    assert not nobody_knows(caught.value)
    assert isinstance(call_tool(local(FAKE_MCP_SEND="refuses"), "send", {}), SaidNo)
    assert not isinstance(call_tool(local(), "send", {}), SaidNo)
