"""The web head: another workspace of the person comes in by its signature alone, through six doors (ADR 0219)."""

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
import uvicorn

from heinzel.modules.heinzel._between_call import Direct
from heinzel.modules.heinzel._this_workspace import name_workspace
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration
TOKEN = "between-test-session"
HERE = {"Authorization": f"Bearer {TOKEN}"}
DOOR = "/api/_web/between/"
DOORS = ["connect", "who", "message", "notes", "note", "cut"]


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


def test_the_direct_way_reaches_only_this_computer_or_the_private_network():
    from heinzel import HeinzelError

    public = Direct(lambda _host, _port: ["93.184.216.34"])
    with pytest.raises(HeinzelError, match="public internet"):
        public.ask("https://larch.example.com", "who", {}, b"{}")
    one_of_two = Direct(lambda _host, _port: ["100.64.0.7", "93.184.216.34"])
    with pytest.raises(HeinzelError, match="public internet"):
        one_of_two.ask("https://larch.example.com", "who", {}, b"{}")
