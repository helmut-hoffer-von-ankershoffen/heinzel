"""A person talks at one computer with a Heinzel that lives on another one of theirs (ADR 0243).

Two real servers, each with a home of its own, and a wire between them that can be cut. The model is scripted and runs
only at birch, where the Heinzel lives; so does the only tracker. The person sits at larch.
"""

import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass

import httpx
import pytest
import uvicorn

from heinzel import Config, Module
from heinzel.modules.ai import dummy
from heinzel.modules.heinzel._this_workspace import name_workspace
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness
from tests.e2e._question import question_in
from tests.integration.tracker_test import AcmeTracker
from tests.integration.web_between_test import HERE, TOKEN, Hz, connect, until

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _keys_in_the_folder(monkeypatch):
    monkeypatch.setenv("HZ_BETWEEN_KEYS", "folder")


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
                    break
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

    async def stream(self, messages, info):
        import asyncio

        from pydantic_ai.messages import ModelRequest, UserPromptPart
        from pydantic_ai.models.function import DeltaToolCall

        asked = question_in(messages)
        parts = [part for each in messages if isinstance(each, ModelRequest) for part in each.parts]
        told = " ".join(str(getattr(part, "content", "")) for part in parts if not isinstance(part, UserPromptPart))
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
def _served(kernel, name: str, wire: Wire | None = None) -> Iterator[Hz]:
    from heinzel.heads.web._between import visiting

    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    if wire is not None:
        wire.to, port = port, wire.port
    server = uvicorn.Server(
        uvicorn.Config(WebHarness(kernel, token=TOKEN, port=port).app, log_level="warning", lifespan="on")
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


@pytest.fixture
def apart(make_kernel, settings, tmp_path, monkeypatch) -> Iterator[Two]:
    """Two connected workspaces; nobody has pressed for chats yet."""
    from pydantic_ai.models.function import FunctionModel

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
        name_workspace(own.state_dir, name)
        (own.data_dir / "Heinzel" / "Notes" / name).mkdir(parents=True, exist_ok=True)
        return make_kernel(builtins=True, settings_=own, config=Config.load(tmp_path / "home"), **modules)

    wire = Wire()
    try:
        with _served(kernel("larch"), "larch") as larch, _served(kernel("birch", acme=module), "birch", wire) as birch:
            heinzel = birch.press("new-chat", request_id="new")["session_id"]
            connection = connect(larch, birch)
            two = Two(larch, birch, wire, script, connection, heinzel)
            until(lambda: larch.get("neighbours")["heinzels"])
            yield two
            script.on.set()
    finally:
        wire.close()


@pytest.fixture
def two(apart) -> Two:
    """The person has pressed at birch, once."""
    apart.let(on=True)
    until(lambda: apart.card()["chats"] == "open")
    return apart


def test_without_the_press_no_chat_opens_and_there_is_no_door(apart):
    [neighbour] = apart.larch.get("neighbours")["heinzels"]
    assert neighbour["chats"] is False
    assert apart.get("heinzel/session").json()["code"] == "chats-closed"
    assert apart.birch.http.post("/api/_web/between/chat", content=b"{}").status_code == 404


def test_the_chat_streams_here_and_stands_there(two):
    [neighbour] = two.larch.get("neighbours")["heinzels"]
    assert neighbour["chats"] is True
    assert two.get("heinzel/session").json()["session_id"] == two.heinzel
    assert two.say("one", "Hello from larch").status_code == 200
    two.script.on.clear()
    with two.stream("one") as came:
        assert came.headers["content-type"].startswith("text/event-stream")
        seen = ""
        for text in came.iter_text():
            seen += text
            if "event: text" in seen:
                two.script.on.set()  # it came here while the answer was still being written
    assert "event: result" in seen
    [(asker, asked), (_, answer)] = two.talk()
    assert (asker, asked) == ("user", "Hello from larch")
    assert answer.startswith("You said Hello from larch.")
    assert two.larch.http.get("/api/heinzel/sessions", headers=HERE).text.count("Hello from larch") == 0


def test_stop_here_stops_it_there(two):
    two.say("one", "Tell me something long")
    two.script.on.clear()
    with two.stream("one") as came:
        for text in came.iter_text():
            if "event: text" in text:
                break
        assert two.post("heinzel/stop-chat-turn", request_id="one").status_code == 200
    until(lambda: two.get("heinzel/chat-turn-state", request_id="one").json().get("status") not in {"running", None})
    two.script.on.set()
    assert "And so on. " * 20 not in str(two.talk())


def test_a_card_is_pressed_here_and_done_there_once(two):
    two.say("one", "There is a bug in the export")
    two.answered("one")
    actions = two.there("system/runner/chat/heinzel-actions")
    [chat] = two.larch.http.get(actions, headers=HERE, params={"durable_session": two.heinzel}).json()
    [card] = chat["actions"]
    assert card["status"] == "pending"
    assert AcmeTracker.events == []
    confirm = two.there("system/runner/chat/confirm")
    press = {"session": chat["id"], "action": card["id"]}
    unseen = two.larch.http.post(confirm, headers=HERE, params=press)
    assert unseen.json()["code"] == "only-there", "a yes from here always says what was shown"
    other = two.larch.http.post(confirm, headers=HERE, params={**press, "seen": "0" * 32})
    assert other.status_code != 200
    assert AcmeTracker.events == []
    done = two.larch.http.post(confirm, headers=HERE, params={**press, "seen": card["shown"]})
    assert done.status_code == 200, done.text
    assert done.json()["actions"][0]["status"] == "done"
    two.larch.http.post(confirm, headers=HERE, params={**press, "seen": card["shown"]})
    assert [event for *_, event in AcmeTracker.events] == [AcmeTracker.events[0][2]], "once"


def test_what_is_written_while_it_is_away_goes_once_and_in_order(two):
    two.wire.cut()
    for number in ("one", "two"):
        kept = two.say(number, f"Message {number}")
        assert (kept.status_code, kept.json()["code"]) == (424, "kept")
    assert two.say("one", "Message one").json()["code"] == "kept", "pressed again, still one"
    query = {"connection": two.connection, "lives": two.heinzel}
    waits = two.larch.http.get("/api/heinzel/kept-messages", headers=HERE, params=query).json()["messages"]
    assert [each["text"] for each in waits] == ["Message one", "Message two"]
    assert two.get("heinzel/session").json()["code"] == "away"
    assert two.talk() == []
    two.wire.mend()
    until(lambda: two.get("heinzel/session").status_code == 200)
    until(lambda: two.card()["kept"] == 0)
    until(lambda: len(two.talk()) == 4)
    assert [text for role, text in two.talk() if role == "user"] == ["Message one", "Message two"]
    assert sorted(two.script.asked) == ["Message one", "Message two"], "each was answered once, with nobody looking"


def test_a_message_whose_answer_got_lost_counts_once(two):
    two.wire.loses_answers = True
    assert two.say("one", "Only once").json()["code"] == "kept"
    assert [text for _, text in two.talk()] == ["Only once"], "it was there all the time"
    two.wire.loses_answers = False
    until(lambda: two.get("heinzel/session").status_code == 200)
    until(lambda: two.card()["kept"] == 0)
    until(lambda: len(two.talk()) == 2)
    assert two.script.asked == ["Only once"]


def test_a_network_cut_in_the_middle_loses_nothing_and_does_nothing_twice(two):
    two.say("one", "Tell me something long")
    two.script.on.clear()
    seen = ""
    with two.stream("one") as came:
        for text in came.iter_text():
            seen += text
            if "event: text" in seen and two.wire.up:
                two.wire.cut()
    assert "event: result" not in seen
    two.script.on.set()  # birch works on by itself
    until(lambda: len(two.talk()) == 2)
    two.wire.mend()
    until(lambda: two.get("heinzel/session").status_code == 200)
    shown = two.get("heinzel/session").json()["messages"]
    assert [each["role"] for each in shown] == ["user", "assistant"]
    assert "event: result" in two.answered("one"), "asked again it gives the same answer"
    assert two.script.asked == ["Tell me something long"], "the model was asked once"


def test_switching_off_there_ends_what_is_open_at_once(two):
    two.say("one", "Tell me something long")
    two.script.on.clear()
    ended = 0.0
    with two.stream("one") as came:
        off = 0.0
        for text in came.iter_text():
            if "event: text" in text and not off:
                two.let(on=False)
                off = time.monotonic()
        ended = time.monotonic() - off
    assert off
    assert ended < scaled(3)
    assert two.get("heinzel/session").json()["code"] == "chats-closed"
    assert two.say("two", "Still there?").json()["code"] == "chats-closed"
    assert [text for role, text in two.talk() if role == "user"] == ["Tell me something long"]


def test_switching_off_here_ends_it_at_once_and_drops_what_waits(two):
    two.wire.cut()
    two.say("one", "Never mind")
    assert two.card()["kept"] == 1
    two.larch.press("workspace-chats-show", connection=two.connection, on=False)
    assert (two.card()["kept"], two.card()["chats"]) == (0, "shut")
    two.wire.mend()
    assert two.get("heinzel/session").json()["code"] == "chats-closed"
    two.larch.press("workspace-chats-show", connection=two.connection, on=True)
    until(lambda: two.get("heinzel/session").status_code == 200)
    assert two.talk() == []


def test_nothing_but_the_chat_can_be_reached(two):
    for path in ("heinzel/sessions", "heinzel/workspaces", "system/config/show", "heinzel/new-chat", "heinzel/undo"):
        assert two.get(path).json()["code"] == "only-there", path
        assert two.post(path).json()["code"] == "only-there", path
    always = two.post("heinzel/answer-data-question", question="q", answer="always")
    assert always.json()["code"] == "only-there"
    other = two.larch.http.get(two.there("heinzel/session"), headers=HERE, params={"session_id": "hz-" + "0" * 26})
    assert other.json()["code"] == "only-there"


def test_without_the_persons_window_nobody_asks(two):
    path = two.there("heinzel/session")
    query = {"session_id": two.heinzel}
    assert two.larch.http.get(path, params=query).status_code in {401, 403}
    foreign = {**HERE, "Origin": "https://evil.example"}
    body = {"session_id": two.heinzel, "request_id": "x", "message": "Hi"}
    said = two.larch.http.post(two.there("heinzel/chat"), headers=foreign, json=body)
    assert said.status_code in {401, 403}, said.text
    assert two.talk() == []
