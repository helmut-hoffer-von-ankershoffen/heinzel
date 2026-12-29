"""The web head: another workspace of the person comes in by its signature alone, through six doors (ADR 0219)."""

import contextlib
import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
import uvicorn
from packaging.version import Version

from heinzel import __version__
from heinzel.modules.heinzel import _between_call, _workspace_here
from heinzel.modules.heinzel._between_call import Direct, NotThereError
from heinzel.modules.heinzel._this_workspace import name_workspace
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration
TOKEN = "between-test-session"
HERE = {"Authorization": f"Bearer {TOKEN}"}
DOOR = "/api/_web/between/"
DOORS = ["connect", "who", "message", "notes", "note", "cut"]


READS = _workspace_here._in_the_background
"""As hz has it; `conftest.py` switches it off for every test."""


@pytest.fixture(autouse=True)
def _keys_in_the_folder(monkeypatch):
    monkeypatch.setenv("HZ_BETWEEN_KEYS", "folder")


class Hz:
    """One workspace with a real socket on this computer."""

    def __init__(self, name: str, port: int) -> None:
        self.name, self.port = name, port
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=scaled(20))

    def get(self, name: str) -> dict:
        answer = self.http.get(f"/api/heinzel/{name}", headers=HERE)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def press(self, name: str, **arguments) -> dict:
        answer = self.http.post(f"/api/heinzel/{name}", headers=HERE, json=arguments)
        assert answer.status_code == 200, answer.text
        return answer.json()


@contextmanager
def serving(make_kernel, settings, folder, name: str, monkeypatch) -> Iterator[Hz]:
    """Serve one workspace as `hz web` does, with the thread that visits the others."""
    from heinzel.heads.web._between import visiting

    monkeypatch.setenv("HZ_STATE_DIR", str(folder / name / "state"))
    own = settings.model_copy(update={"state_dir": folder / name / "state", "data_dir": folder / name / "data"})
    name_workspace(own.state_dir, name)
    (own.data_dir / "Heinzel" / "Notes" / name).mkdir(parents=True, exist_ok=True)
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    kernel = make_kernel(builtins=True, settings_=own)
    app = WebHarness(kernel, token=TOKEN, port=port).app
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        with visiting(kernel, lambda: bool(server.started)):
            hz = Hz(name, port)
            with hz.http:
                yield hz
    finally:
        server.should_exit = True
        thread.join(scaled(20))
        listener.close()


def until(check, seconds: float = 25.0):
    end = time.monotonic() + scaled(seconds)
    while not (found := check()):
        assert time.monotonic() < end, "it never came"
        time.sleep(scaled(0.2))
    return found


def connect(larch: Hz, birch: Hz, shares: str = "everything") -> str:
    code = larch.press("workspace-invite", shares=shares)["code"]
    offer = birch.press("workspace-code-read", code=code)
    assert (offer["name"], offer["address"]) == (larch.name, f"http://127.0.0.1:{larch.port}")
    birch.press("workspace-join", code=code, shares=shares)
    [asks] = larch.get("workspaces")["connections"]
    assert (asks["state"], asks["name"]) == ("asks", birch.name)
    larch.press("workspace-accept", connection=asks["id"], shown=asks["shown"])
    until(lambda: birch.get("workspaces")["connections"][0]["state"] == "joined")
    return asks["id"]


def test_two_real_servers_connect_share_a_note_and_part(make_kernel, settings, tmp_path, monkeypatch):
    with (
        serving(make_kernel, settings, tmp_path, "larch", monkeypatch) as larch,
        serving(make_kernel, settings, tmp_path, "birch", monkeypatch) as birch,
    ):
        connection = connect(larch, birch)
        note = tmp_path / "larch" / "data" / "Heinzel" / "Notes" / "larch" / "Garden.md"
        note.write_text("Nuts\n", encoding="utf-8")
        copy = tmp_path / "birch" / "data" / "Heinzel" / "Notes" / "larch" / "Garden.md"
        until(copy.exists, 12)  # nobody nudges: it was written with an editor
        assert copy.read_text(encoding="utf-8") == "Nuts\n"
        birch.press("workspace-cut", connection=connection)
        until(lambda: larch.get("workspaces")["connections"][0]["state"] == "ended")
        assert birch.get("workspaces")["connections"] == []


def test_two_real_servers_know_each_others_version_and_when_one_was_last_heard(
    make_kernel, settings, tmp_path, monkeypatch
):
    def birch_at_larch() -> dict:
        return larch.get("workspaces")["connections"][0]

    monkeypatch.setattr(_workspace_here, "_in_the_background", READS)
    monkeypatch.setattr(_workspace_here, "kind_of_mac", lambda: "Mac mini, Apple M5 Pro, 48 GB memory, macOS 27.2")
    with serving(make_kernel, settings, tmp_path, "larch", monkeypatch) as larch:
        with serving(make_kernel, settings, tmp_path, "birch", monkeypatch) as birch:
            until(lambda: birch.get("workspaces")["facts"]["mac"])
            connect(larch, birch)
            facts = until(lambda: (birch_at_larch()["facts"] or {}).get("tells") and birch_at_larch()["facts"])
            assert (facts["runs"], facts["compared"]) == (str(Version(__version__).public), "same")
            assert larch.get("workspaces")["facts"]["runs"] == facts["runs"]
            mac = {"mac": "Mac mini", "chip": "Apple M5 Pro", "memory_gb": 48, "system_version": "27.2"}
            assert {name: facts[name] for name in mac} == mac
            assert (facts["heinzels"], facts["at_work"], facts["channel"]) == (0, 0, settings.update_channel)
            assert isinstance(facts["troubles"], list)
            told = json.dumps(facts)
            assert "127.0.0.1" not in told
            assert str(tmp_path) not in told
        kept = birch_at_larch()
        assert (kept["facts"]["runs"], bool(kept["heard"])) == (facts["runs"], True)


def test_without_a_connection_there_is_no_door_and_no_other_one_ever(make_kernel, settings):
    client = WebHarness(make_kernel(builtins=True), token=TOKEN, port=8000).client()
    for door in [*DOORS, "chat", "jobs", "..", "who/"]:
        assert client.post(DOOR + door, content=b"{}", headers=HERE).status_code in {404, 405}, door
    client.post("/api/heinzel/workspace-invite", headers=HERE, json={})
    for door in DOORS:
        assert client.post(DOOR + door, content=b"{}").status_code == 401, door
        assert client.post(DOOR + door, content=b"{}", headers=HERE).status_code == 401, "a bearer is no signature"
        assert client.get(DOOR + door, headers=HERE).status_code != 200, door
    assert client.post(DOOR + "chat", content=b"{}", headers=HERE).status_code == 404


def test_a_request_is_short_has_no_query_and_no_header_twice(make_kernel):
    client = WebHarness(make_kernel(builtins=True), token=TOKEN, port=8000).client()
    client.post("/api/heinzel/workspace-invite", headers=HERE, json={})
    assert client.post(DOOR + "who", content=b" " * (64 * 1024 + 1)).status_code == 413
    assert client.post(DOOR + "who?x=1", content=b"{}").status_code == 400
    twice = [("Heinzel-Nonce", "a"), ("Heinzel-Nonce", "b")]
    assert client.post(DOOR + "who", content=b"{}", headers=twice).status_code == 400


def test_the_signature_opens_none_of_the_other_ways_in(make_kernel, settings, tmp_path):
    """What a connected workspace signs its requests with is nothing at the API, for a chat or for a job."""
    from heinzel.modules.heinzel._between_keys import new_key, sign_request

    client = WebHarness(make_kernel(builtins=True), token=TOKEN, port=8000).client()
    signed = sign_request(new_key(), "ws-" + "0" * 32, "who", b"{}", time.time()).headers
    for path in ("/api/heinzel/workspaces", "/api/heinzel/sessions", "/api/lifecycle"):
        assert client.get(path, headers=signed).status_code in {401, 403}, path


@contextlib.contextmanager
def slowly(first: bytes, drop: bytes = b"") -> Iterator[int]:
    """A workspace that says `first`, and then one `drop` after the other for as long as anybody listens."""
    over = threading.Event()

    def serve() -> None:
        with contextlib.suppress(OSError):
            while True:
                near, _ = listener.accept()
                threading.Thread(target=drip, args=(near,), daemon=True).start()

    def drip(near: socket.socket) -> None:
        with near, contextlib.suppress(OSError):
            near.recv(65536)
            near.sendall(first)
            while not over.wait(scaled(0.02)):
                near.sendall(drop)

    with socket.create_server(("127.0.0.1", 0)) as listener:
        threading.Thread(target=serve, daemon=True).start()
        try:
            yield listener.getsockname()[1]
        finally:
            over.set()


OK, CHUNKED = b"HTTP/1.1 200 OK\r\n", b"Transfer-Encoding: chunked\r\n\r\n"
SLOW = {
    "its first line": (b"", b"H"),
    "its headers": (OK + b"X: ", b"x"),
    "a length": (OK + CHUNKED, b"0"),
    "its words": (OK + b"Content-Length: 9999\r\n\r\n", b"x"),
    "nothing": (OK + b"Content-Length: 9999\r\n\r\n", b""),
}


def _reads(there: str, piece: str) -> None:
    opened = Direct().open(there, "chat", {}, b"{}")
    try:
        getattr(opened, piece)(5000)
    finally:
        opened.close()


@pytest.mark.parametrize("how", SLOW)
def test_an_answer_that_comes_byte_by_byte_holds_nobody(how, monkeypatch):
    monkeypatch.setattr(_between_call, "WHOLE", 1.0)
    with slowly(*SLOW[how]) as port:
        began, there = time.monotonic(), f"http://127.0.0.1:{port}"
        for piece in ("read", "rest"):
            with pytest.raises(NotThereError):
                _reads(there, piece)
        with pytest.raises(NotThereError):
            Direct().ask(there, "who", {}, b"{}")
        assert time.monotonic() - began < scaled(8)


def test_an_answer_nobody_wants_any_more_ends_while_it_is_read(monkeypatch):
    monkeypatch.setattr(_between_call, "LOOKS", 0.05)
    wanted = [True]
    with slowly(*SLOW["nothing"]) as port:
        opened = Direct().open(f"http://127.0.0.1:{port}", "chat", {}, b"{}", lambda: wanted[0])
        wanted[0], began = False, time.monotonic()
        with pytest.raises(NotThereError):
            opened.read(10)
        opened.close()
        assert time.monotonic() - began < scaled(5)


def test_the_direct_way_reaches_only_this_computer_or_the_private_network():
    from heinzel import HeinzelError

    public = Direct(lambda _host, _port: ["93.184.216.34"])
    with pytest.raises(HeinzelError, match="public internet"):
        public.ask("https://larch.example.com", "who", {}, b"{}")
    one_of_two = Direct(lambda _host, _port: ["100.64.0.7", "93.184.216.34"])
    with pytest.raises(HeinzelError, match="public internet"):
        one_of_two.ask("https://larch.example.com", "who", {}, b"{}")
