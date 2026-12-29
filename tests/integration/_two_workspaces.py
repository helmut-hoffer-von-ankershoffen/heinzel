"""Two real servers on this computer, each a workspace with a home of its own, and a wire between them that can be cut.

The model is scripted and runs only at birch, where the Heinzel lives; so does the only tracker. The person is at larch.
"""

import json
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn

from heinzel import Config, Kernel, Module
from heinzel.modules.ai import dummy
from heinzel.modules.heinzel._this_workspace import name_workspace
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness
from tests.e2e._question import question_in
from tests.integration.tracker_test import AcmeTracker
from tests.integration.web_between_test import HERE, TOKEN, Hz, connect, until


class Wire:
    """The network in front of one server: every byte goes through here, until it is cut."""

    def __init__(self) -> None:
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        self.to = 0
        self.up = True
        self.loses_answers = False
        self._open = list[socket.socket]()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        with suppress(OSError):
            while True:
                near, _ = self._listener.accept()
                threading.Thread(target=self._join, args=(near,), daemon=True).start()

    def _join(self, near: socket.socket) -> None:
        with near, suppress(OSError):
            if not self.up:
                return
            with socket.create_connection(("127.0.0.1", self.to)) as far:
                self._open += [near, far]
                back = threading.Thread(target=self._carry, args=(far, near), daemon=True)
                back.start()
                self._carry(near, far)
                back.join()

    def _carry(self, one: socket.socket, other: socket.socket) -> None:
        with suppress(OSError):
            while data := one.recv(65536):
                if self.loses_answers and one.getpeername()[1] == self.to:
                    continue  # the work behind it is done, only nobody hears of it
                other.sendall(data)
        for each in (one, other):
            with suppress(OSError):
                each.shutdown(socket.SHUT_RDWR)

    def cut(self) -> None:
        self.up = False
        opened, self._open = self._open, []
        for each in opened:
            with suppress(OSError):
                each.shutdown(socket.SHUT_RDWR)

    def mend(self) -> None:
        self.up = True

    def close(self) -> None:
        self.cut()
        self._listener.close()


class Script:
    """What the made-up model says, and when."""

    def __init__(self) -> None:
        self.on = threading.Event()
        self.on.set()
        self.asked = list[str]()
        self.does = list[tuple[str, dict]]()
        """What it calls first, one after the other."""

    async def stream(self, messages, info):
        import asyncio

        from pydantic_ai.messages import ModelRequest, UserPromptPart
        from pydantic_ai.models.function import DeltaToolCall

        asked = question_in(messages)
        parts = [part for each in messages if isinstance(each, ModelRequest) for part in each.parts]
        told = " ".join(str(getattr(part, "content", "")) for part in parts if not isinstance(part, UserPromptPart))
        if self.does:
            name, wants = self.does.pop(0)
            yield {0: DeltaToolCall(name=name, json_args=json.dumps(wants))}
            return
        if "bug" in asked and "Not r" not in told:
            call = {"title": "Export stops", "text": "It stops at row 40.", "kind": "bug"}
            yield {0: DeltaToolCall(name="mcp__hz__tracker_file", json_args=json.dumps(call))}
            return
        self.asked.append(asked)
        answer = json.dumps({"report": "Answered", "summary": f"You said {asked}. " + "And so on. " * 20})
        half = len(answer) // 2
        yield {0: DeltaToolCall(name=info.output_tools[0].name, json_args=answer[:half])}
        while not self.on.is_set():  # noqa: ASYNC110 - it is set in the thread of the test
            await asyncio.sleep(0.02)
        yield {0: DeltaToolCall(json_args=answer[half:])}

    async def whole(self, messages, info):
        """The same without a stream: how a turn that waited for another one is answered."""
        from pydantic_ai.messages import ModelResponse, ToolCallPart

        calls = [call async for part in self.stream(messages, info) for call in part.values()]
        name = next(call.name for call in calls if call.name)
        return ModelResponse([ToolCallPart(name, "".join(call.json_args or "" for call in calls))])


@dataclass
class Two:
    larch: Hz
    birch: Hz
    wire: Wire
    script: Script
    connection: str
    heinzel: str
    home: Kernel
    """Birch itself, for what no person does by a press: a question or a card of its Heinzel."""

    def there(self, path: str) -> str:
        head, _, rest = path.partition("stream/")
        return f"/api/there/{self.connection}/{self.heinzel}/{'stream/' + rest if rest else head}"

    def get(self, path: str, **query):
        return self.larch.http.get(self.there(path), headers=HERE, params={"session_id": self.heinzel, **query})

    def post(self, path: str, **body):
        return self.larch.http.post(self.there(path), headers=HERE, json={"session_id": self.heinzel, **body})

    def say(self, request: str, message: str):
        return self.post("heinzel/chat", request_id=request, message=message)

    def answered(self, request: str) -> str:
        """Have it answered and read the whole stream."""
        with self.stream(request) as came:
            return "".join(came.iter_text())

    def stream(self, request: str):
        body = {"session_id": self.heinzel, "request_id": request}
        return self.larch.http.stream(
            "POST", self.there("stream/heinzel/answer-chat"), headers=HERE, json=body, timeout=scaled(30)
        )

    def talk(self) -> list[tuple[str, str]]:
        """What stands at birch, where the chat is."""
        at = self.birch.http.get("/api/heinzel/session", headers=HERE, params={"session_id": self.heinzel})
        assert at.status_code == 200, at.text
        return [(each["role"], each["text"]) for each in at.json()["messages"]]

    def card(self) -> dict:
        [one] = self.larch.get("workspaces")["connections"]
        return one

    def let(self, *, on: bool) -> None:
        [one] = self.birch.get("workspaces")["connections"]
        self.birch.press("workspace-chats-let", connection=self.connection, on=on, shown=one["shown"])


@contextmanager
def _served(kernel, name: str, wire: Wire | None = None, static: Path | None = None) -> Iterator[Hz]:
    from heinzel.heads.web._between import visiting

    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    if wire is not None:
        wire.to, port = port, wire.port
    server = uvicorn.Server(
        uvicorn.Config(
            WebHarness(kernel, token=TOKEN, port=port, static=static).app, log_level="warning", lifespan="on"
        )
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    until(lambda: server.started)
    try:
        with visiting(kernel, lambda: bool(server.started)):
            hz = Hz(name, port)
            if wire is not None:  # its own person sits in front of it, with no wire between
                hz.http.close()
                own = {"Host": f"127.0.0.1:{port}"}
                hz.http = httpx.Client(base_url=f"http://127.0.0.1:{wire.to}", headers=own, timeout=scaled(20))
            with hz.http:
                yield hz
    finally:
        server.should_exit = True
        thread.join(scaled(20))
        listener.close()


@contextmanager
def workspaces_apart(make_kernel, settings, tmp_path, monkeypatch, static: Path | None = None) -> Iterator[Two]:
    """Two connected workspaces; nobody has pressed for chats yet. `static`: the built app, for a browser.

    Yields:
        Both of them, the wire in front of birch and what its made-up model says.
    """
    from pydantic_ai.models.function import FunctionModel

    monkeypatch.setenv("HZ_BETWEEN_KEYS", "folder")
    script = Script()
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    monkeypatch.setenv("HZ_CAPABILITIES__TRACKER", "acme")
    monkeypatch.setenv("HZ_TRACKER__PROJECTS", '["App"]')
    monkeypatch.setattr(
        dummy.DummyModels,
        "model",
        lambda _self, model_id: FunctionModel(script.whole, stream_function=script.stream, model_name=model_id),
    )
    AcmeTracker.reset()
    module = Module("acme", "Test-only tracker adapter.")
    module.provides("tracker", modes={"read", "write"}, hosts=["acme.invalid"])(AcmeTracker)
    (tmp_path / "home").mkdir()

    def kernel(name: str, **modules):
        own = settings.model_copy(update={"state_dir": tmp_path / name / "state", "data_dir": tmp_path / name / "data"})
        monkeypatch.setenv("HZ_STATE_DIR", str(own.state_dir))  # a kernel takes the person and their chats from there
        name_workspace(own.state_dir, name)
        (own.data_dir / "Heinzel" / "Notes" / name).mkdir(parents=True, exist_ok=True)
        return make_kernel(builtins=True, settings_=own, config=Config.load(tmp_path / "home"), **modules)

    wire = Wire()
    try:
        with (
            _served(kernel("larch"), "larch", static=static) as larch,
            _served(home := kernel("birch", acme=module), "birch", wire, static) as birch,
        ):
            heinzel = birch.press("new-chat", request_id="new")["session_id"]
            connection = connect(larch, birch)
            two = Two(larch, birch, wire, script, connection, heinzel, home)
            until(lambda: larch.get("neighbours")["heinzels"])
            assert not larch.get("sessions")["sessions"], "the Heinzel lives at birch only"
            yield two
            script.on.set()
    finally:
        wire.close()


__all__ = ["HERE", "TOKEN", "AcmeTracker", "Hz", "Script", "Two", "Wire", "until", "workspaces_apart"]
