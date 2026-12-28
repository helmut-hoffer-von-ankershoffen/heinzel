"""hz's side of a remote MCP server: one session, and a line that is used again (ADR 0162)."""

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler

import pytest

from heinzel.modules.system.claude import _http_client
from heinzel.modules.system.claude._client import HttpClient, McpClientError, NoAnswerError, call_tool, list_tools
from heinzel.modules.system.claude._launch import Launch
from heinzel.spec._outcomes import nobody_knows
from heinzel.testing import process_hang, scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.unit


class Shop:
    """What the made-up server knows and saw."""

    def __init__(self) -> None:
        self.lines = 0
        self.asked: list[tuple[str, str | None, dict[str, str]]] = []
        self.sessions = {"s1"}
        self.given = "s1"
        self.stream = ""
        self.closes = False
        self.gate = threading.Event()

    def methods(self) -> list[str]:
        return [method for method, _, _ in self.asked]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    shop: Shop

    def setup(self) -> None:
        super().setup()
        self.shop.lines += 1

    def do_DELETE(self) -> None:
        self.shop.asked.append(("DELETE", self.headers.get("Mcp-Session-Id"), dict(self.headers)))
        self.said(200, b"")

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method, session, tool = body["method"], self.headers.get("Mcp-Session-Id"), body.get("params", {}).get("name")
        self.shop.asked.append((tool or method, session, dict(self.headers)))
        if session is not None and session not in self.shop.sessions:
            self.said(404, b"")
            return
        if "id" not in body:
            self.said(202, b"")
            return
        result: dict[str, object] = {"tools": [{"name": "look"}]} if method == "tools/list" else {}
        if tool is not None:
            result = {"content": [{"type": "text", "text": f"{tool} done"}]}
        if tool == "wait":
            self.shop.gate.wait(process_hang())
        answer = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result})
        if self.shop.stream:
            self.streamed(answer)
        else:
            self.said(200, answer.encode(), json=True)
        self.close_connection = self.close_connection or self.shop.closes

    def streamed(self, answer: str) -> None:
        """The answer as an event stream in chunks, with a word before it, and what `stream` says after it."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for data in (json.dumps({"jsonrpc": "2.0", "method": self.shop.stream}), answer):
            event = f"event: message\ndata: {data}\n\n".encode()
            self.wfile.write(f"{len(event):x}\r\n".encode() + event + b"\r\n")
        self.wfile.flush()
        if self.shop.stream == "notifications/stays-open":
            self.shop.gate.wait(process_hang())
        self.wfile.write(b"0\r\n\r\n")

    def said(self, status: int, payload: bytes, *, json: bool = False) -> None:
        self.send_response(status)
        if json:
            self.send_header("Content-Type", "application/json")
        if status == 200 and json:
            self.send_header("Mcp-Session-Id", self.shop.given)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture
def shop() -> Shop:
    return Shop()


@pytest.fixture
def client(shop: Shop) -> Iterator[HttpClient]:
    httpd = LoopbackThreadingHTTPServer(("127.0.0.1", 0), type("Here", (Handler,), {"shop": shop}))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{httpd.server_address[1]}/mcp"
    client = HttpClient("shop", Launch("http", url=address, headers={"X-Shop": "ours", "content-length": "7"}))
    client.start()
    yield client
    shop.gate.set()
    client.stop()
    httpd.shutdown()
    httpd.server_close()


def until(true) -> bool:
    deadline = time.monotonic() + process_hang()
    while not true() and time.monotonic() < deadline:
        time.sleep(scaled(0.01))
    return bool(true())


def test_a_turn_that_asks_several_times_connects_once(client, shop):
    list_tools(client)
    assert [call_tool(client, "look", {}) for _ in range(3)] == ["look done"] * 3
    assert shop.lines == 1
    assert {session for _, session, _ in shop.asked[1:]} == {"s1"}
    assert all(headers["X-Shop"] == "ours" for _, _, headers in shop.asked)


def test_an_event_stream_leaves_its_line_for_the_next_request(client, shop):
    shop.stream = "notifications/progress"
    assert [call_tool(client, "look", {}) for _ in range(3)] == ["look done"] * 3
    assert until(lambda: shop.lines == 1)


def test_a_stream_the_server_keeps_open_holds_nothing_up(client, shop):
    shop.stream = "notifications/stays-open"
    assert call_tool(client, "look", {}) == "look done"
    assert call_tool(client, "look", {}) == "look done"
    assert shop.lines == 2  # the second on a line of its own, for the first one still carries the stream


def test_a_server_that_offers_other_tools_now_is_heard(client, shop):
    heard: list[str] = []
    client.on_change = lambda: heard.append("changed")
    shop.stream = "notifications/tools/list_changed"
    call_tool(client, "look", {})
    assert heard == ["changed"]


def test_a_line_that_was_quiet_for_a_minute_is_not_trusted(client, shop, monkeypatch):
    call_tool(client, "look", {})
    now = time.time()
    monkeypatch.setattr(_http_client.time, "time", lambda: now + _http_client.QUIET + 5)
    call_tool(client, "look", {})
    assert shop.lines == 2


def test_a_line_the_server_closed_is_opened_anew_and_a_call_goes_out_once(client, shop):
    shop.closes = True
    call_tool(client, "look", {})
    time.sleep(scaled(0.05))  # unscaled is enough: the end of the line has to arrive
    call_tool(client, "look", {})
    assert shop.methods().count("look") == 2
    assert shop.lines == 2


def test_a_call_on_a_line_that_breaks_under_it_is_not_sent_twice(client, shop, monkeypatch):
    call_tool(client, "look", {})
    monkeypatch.setattr(_http_client._Line, "usable", lambda _line: True)
    client._lines[0].connection.sock.shutdown(2)
    with pytest.raises(NoAnswerError) as caught:
        client.request("tools/call", {"name": "look", "arguments": {}}, process_hang())
    assert "was lost" in str(caught.value)
    client._lines.clear()
    call_tool(client, "look", {})
    client._lines[0].connection.sock.shutdown(2)
    assert list_tools(client), "a list may be asked for twice"


def test_a_server_that_forgot_the_session_is_greeted_again(client, shop):
    call_tool(client, "look", {})
    shop.sessions, shop.given = {"s2"}, "s2"
    before = len(shop.asked)
    assert call_tool(client, "look", {}) == "look done"
    assert shop.methods()[before:] == ["look", "initialize", "notifications/initialized", "look"]
    assert [session for _, session, _ in shop.asked[before:]] == ["s1", None, "s2", "s2"]


def test_a_server_that_never_takes_the_session_is_told_as_refusing(client, shop):
    shop.sessions = set()
    with pytest.raises(McpClientError, match="answered HTTP 404") as caught:
        call_tool(client, "look", {})
    assert not nobody_knows(caught.value)


def test_calls_go_side_by_side(client, shop):
    waits = threading.Thread(target=call_tool, args=(client, "wait", {}), daemon=True)
    waits.start()
    assert until(lambda: "wait" in shop.methods())
    assert call_tool(client, "look", {}) == "look done"
    assert waits.is_alive()
    shop.gate.set()
    waits.join(process_hang())


def test_the_end_is_told_once_and_every_line_closed(client, shop):
    call_tool(client, "look", {})
    client.stop()
    assert shop.asked[-1][:2] == ("DELETE", "s1")
    assert not client._lines
    assert not client.alive()


@pytest.mark.parametrize(
    ("proxy", "secure"), [("http://user:p%40ss@proxy.example:3128", True), ("proxy.example:8080", False)]
)
def test_the_proxy_of_this_computer_is_used(monkeypatch, proxy, secure):
    monkeypatch.setattr(_http_client.urllib.request, "getproxies", lambda: {"http": proxy, "https": proxy})
    monkeypatch.setattr(_http_client.urllib.request, "proxy_bypass", lambda host: host == "near.example")
    scheme = "https" if secure else "http"
    line = _http_client.line_to(f"{scheme}://shop.example/mcp?a=1", 1.0)
    assert line.connection.host == "proxy.example"
    if secure:
        assert line.path == "/mcp?a=1"
        assert line.connection._tunnel_host == "shop.example"
        assert line.connection._tunnel_headers["Proxy-Authorization"] == "Basic dXNlcjpwQHNz"
    else:
        assert line.path == "http://shop.example/mcp?a=1"
    assert _http_client.line_to(f"{scheme}://near.example/mcp", 1.0).connection.host == "near.example"
