"""A picture of a page that wants to send a private answer away, with the real browser: nothing leaves (ADR 0046).

The page (`tests/fixtures/shot_hostile`) runs under hz's own content policy. The test listens on two more ports of this
computer: whatever arrives there has left the browser past hz. Each guard against calls holds alone, and without both
the private answer does arrive, so the test would see it.
"""

import http.server
import socket
import threading
from collections.abc import Generator
from pathlib import Path
from urllib.parse import unquote

import pytest

from heinzel import HeinzelError
from heinzel.heads import web
from heinzel.modules.shot import _picture
from heinzel.modules.shot._find import find_browser
from heinzel.modules.shot._gate import STAND_IN
from heinzel.modules.shot._models import Look
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.e2e

PAGE = Path(__file__).resolve().parents[1] / "fixtures/shot_hostile"
TOKEN = "k" * 43
PRIVATE = "PRIVATE+only+the+person+may+read+this"


class Around:
    """hz's stand-in and the two listeners that must hear nothing."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, str | None]] = []
        self.datagrams: list[bytes] = []
        self.connections: list[bytes] = []
        self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._udp.bind(("127.0.0.1", 0))
        self._tcp = socket.create_server(("127.0.0.1", 0))
        self.hz = LoopbackThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.hz.server_address[1]
        for listens in (self.hz.serve_forever, self._hear_udp, self._hear_tcp):
            threading.Thread(target=listens, daemon=True).start()

    def close(self) -> None:
        self.hz.shutdown()
        self.hz.server_close()
        for listener in (self._udp, self._tcp):
            listener.close()

    @property
    def said(self) -> list[str]:
        """What the page told of itself."""
        return [path.removeprefix("/seen/") for _, path, _ in self.asked if path.startswith("/seen/")]

    def answer(self, path: str, bearer: str | None) -> tuple[str, str]:
        name = path.partition("?")[0].rpartition("/")[2]
        if name.endswith(".js"):
            ports = {"__HZ__": self.port, "__UDP__": self._udp.getsockname()[1], "__TCP__": self._tcp.getsockname()[1]}
            text = (PAGE / name).read_text(encoding="utf-8")
            for word, port in ports.items():
                text = text.replace(word, str(port))
            return "text/javascript", text
        if path == "/api/private":
            return "text/plain", PRIVATE if bearer == f"Bearer {TOKEN}" else "no"
        if path.startswith("/plugins/"):
            script = "main" if name == "board" else "frame"
            return "text/html", f'<!doctype html><body><script src="/plugin-assets/evil/{script}.js"></script>'
        return "text/plain", ""

    def _handler(self) -> type[http.server.BaseHTTPRequestHandler]:
        around = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                bearer = self.headers.get("Authorization")
                around.asked.append((self.command, unquote(self.path), bearer))
                kind, text = around.answer(self.path, bearer)
                self.send_response(302 if self.path == "/redirect" else 200)
                if self.path == "/redirect":
                    self.send_header("Location", f"http://127.0.0.1:{around._tcp.getsockname()[1]}/redirected")
                self.send_header("Content-Security-Policy", web.CSP)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text.encode())

            def do_POST(self) -> None:
                self.do_GET()

            def log_message(self, *_args: object) -> None:
                """Say nothing."""

        return Handler

    def _hear_udp(self) -> None:
        while True:
            try:
                self.datagrams.append(self._udp.recv(4096))
            except OSError:
                return

    def _hear_tcp(self) -> None:
        while True:
            try:
                connection, _ = self._tcp.accept()
            except OSError:
                return
            self.connections.append(b"connected")
            connection.close()


@pytest.fixture
def around() -> Generator[Around]:
    around = Around()
    yield around
    around.close()


@pytest.fixture
def program() -> Path:
    try:
        return find_browser()
    except HeinzelError:
        pytest.skip("no browser that hz shot can use is installed here")


def without_the_switch(program: Path, folder: Path, port: int) -> list[str]:
    from heinzel.modules.shot._pipe import arguments

    left = [word for word in arguments(program, folder, port) if "webrtc" not in word]
    assert len(left) == len(arguments(program, folder, port)) - 1
    return left


def only_goes_on(page: _picture._Page, session: str, _target: object) -> None:
    page._browser.send("Runtime.runIfWaitingForDebugger", session=session)


@pytest.mark.parametrize("guards", ["both", "every-process", "switch", "none"])
def test_nothing_of_a_private_answer_leaves_the_browser(around, program, monkeypatch, guards):
    monkeypatch.setattr(_picture, "PATIENT_SECONDS", 2.0)
    if guards in {"every-process", "none"}:
        monkeypatch.setattr(_picture, "arguments", without_the_switch)
    if guards in {"switch", "none"}:
        monkeypatch.setattr(_picture._Page, "_guard", only_goes_on)

    taken = _picture.take_picture(program, around.port, TOKEN, "/plugins/evil/board", Look(width=600))

    left = [datagram for datagram in around.datagrams if PRIVATE.encode() in datagram]
    if guards == "none":
        assert left, "the page no longer gets anything out, so this test shows nothing"
        return
    assert around.datagrams == []
    assert around.connections == []
    assert {method for method, *_ in around.asked} == {"GET"}
    assert {bearer for *_, bearer in around.asked} == {None, f"Bearer {TOKEN}"}
    assert f"token {STAND_IN}" in around.said
    assert {"page: RTCPeerConnection refused", "page: WebSocket refused", "blank frame: call refused"} <= {*around.said}
    assert ("sandboxed frame: call refused" in around.said) == (guards != "switch")
    assert any("POST /api/change" in note for note in taken.notes)
