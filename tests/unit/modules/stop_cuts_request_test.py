"""A Stop cuts the request to the AI itself: a stand-in for Claude's API on a real line notices when it is closed."""

import json
import select
import socket
import threading
import time
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx2
import pytest
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from heinzel.testing._timing import scaled
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401 - fixtures
from tests.unit.modules.stop_now_test import AT_ONCE, answers, run  # noqa: F401 - fixtures
from tests.unit.modules.user_chat_plugin_test import Models, Offers

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


class Api(ThreadingHTTPServer):
    """Answers for ever: it thinks without a word, or writes one more piece every few milliseconds."""

    daemon_threads = True

    def __init__(self, *, writes: bool) -> None:
        super().__init__(("127.0.0.1", 0), Endless)
        self.writes = writes
        self.asked: list[dict[str, object]] = []
        self.at_it, self.closed = threading.Event(), threading.Event()
        self.closed_at = 0.0
        self.pieces = 0


class Endless(BaseHTTPRequestHandler):
    server: Api
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - as there
        """Quiet."""

    def _event(self, event: dict[str, object]) -> None:
        said = f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()
        self.wfile.write(f"{len(said):x}\r\n".encode() + said + b"\r\n")
        self.wfile.flush()

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.asked.append(body)
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()
        usage = {"input_tokens": 9, "output_tokens": 1}
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": []}
        self._event({"type": "message_start", "message": message | {"usage": usage}})
        if self.server.writes:
            self._event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
            self._say('{"report": "')
        else:
            self.server.at_it.set()
        try:
            while not self._hung_up():
                if self.server.writes:
                    self._say("on and on ")
                    self.server.pieces += 1
                    if self.server.pieces == 5:
                        self.server.at_it.set()
        except OSError:
            pass
        self.server.closed_at = time.monotonic()
        self.server.closed.set()
        self.close_connection = True

    def _say(self, words: str) -> None:
        self._event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": words}})

    def _hung_up(self) -> bool:
        ready, _, _ = select.select([self.connection], [], [], 0.005)  # unscaled: the pause between two pieces
        return bool(ready) and self.connection.recv(1, socket.MSG_PEEK) == b""


@pytest.fixture(params=["thinks", "writes"])
def api(request) -> Generator[Api]:
    with Api(writes=request.param == "writes") as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def test_the_line_to_the_ai_is_closed_at_once_and_nothing_more_is_asked(desk, run, api, monkeypatch):  # noqa: F811
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)  # it goes to this computer only
    heard: list[str] = []
    desk.chat._emitter = lambda: lambda kind, data: heard.append(str(data.get("text", ""))) if kind == "text" else None

    def model(name: str) -> AnthropicModel:
        address = f"http://127.0.0.1:{api.server_port}"
        provider = AnthropicProvider(api_key="unused", base_url=address, http_client=httpx2.AsyncClient())
        return AnthropicModel(name, provider=provider)

    desk.chat._models = Models(Offers(model_factory=model))
    reply = run("long")
    assert api.at_it.wait(scaled(5))
    pressed = time.monotonic()
    said = desk.chat.stop(desk.session, "long")
    back = time.monotonic()
    assert api.closed.wait(scaled(1))
    assert api.closed_at - pressed < scaled(AT_ONCE)
    assert back - pressed < scaled(AT_ONCE)
    assert said.answer == reply.result(scaled(5))
    assert said.answer.ending == "stopped"
    if api.writes:
        assert said.answer.text.startswith("on and on on and on")
        assert said.answer.text == "".join(heard)  # what the person had read, and nothing beside it
    assert len(api.asked) == 1
    answers(desk, "Going on.")
    assert run("next", "Go on").result(scaled(5)).text == "Going on."
