"""The session `hz shot` looks with: it reads what the person's page reads, and nothing else is open to it."""

import json

import pytest
from starlette.testclient import TestClient

from heinzel import Module
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.heads.web._pictures import AT_ONCE, Pictures
from heinzel.heads.web._serve import _verbs
from heinzel.kernel import CurrentUser
from heinzel.spec._picture_sessions import END, LASTS_SECONDS, OPEN
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration

TOKEN = "t" * 43


@pytest.fixture
def pages(monkeypatch) -> Module:
    monkeypatch.setattr(web._kit, "LOOPBACK", web._kit.LOOPBACK | {"testserver"})
    module = Module("pages", "Test-only operations.")

    @module.operation(private=True, heads={"web"})
    def mine(user: CurrentUser) -> list[str]:
        """Say who reads and what they may."""
        context = user.context()
        return [context.authentication, *sorted(context.permissions)]

    @module.operation(read_only=False)
    def change() -> str:
        """Change something."""
        return "changed"

    return module


@pytest.fixture
def harness(make_kernel, pages) -> WebHarness:
    return WebHarness(make_kernel(builtins=True, pages=pages), token=TOKEN)


@pytest.fixture
def looking(harness):
    token = harness.app.state.pictures.open()
    return harness.client(), {"Authorization": f"Bearer {token}"}, token


def test_it_reads_as_the_person_does_without_the_right_to_write(looking):
    client, only_looks, _ = looking
    mine = client.get("/api/pages/mine", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    seen = client.get("/api/pages/mine", headers=only_looks)
    assert seen.status_code == 200
    assert (seen.json()[0], len(seen.json())) == (mine[0], len(mine) - 1)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/pages/change"),
        ("POST", "/api/restart"),
        ("POST", "/api/system/notify/ack"),
        ("PUT", "/api/pages/mine"),
        ("DELETE", "/api/_web/devices/this"),
        ("OPTIONS", "/api/pages/mine"),
        ("GET", "/api/system/notify/stream?popups=true&once=true"),
    ],
)
def test_every_other_request_is_refused_by_the_server_itself(looking, method, path):
    client, only_looks, _ = looking
    answer = client.request(method, path, headers=only_looks)
    assert answer.status_code == 403
    assert "it may only look" in answer.json()["error"]


def test_it_opens_no_terminal_and_no_mcp(harness, looking):
    client, only_looks, token = looking
    with TestClient(harness.app).websocket_connect("/api/terminal", headers={"origin": "http://testserver"}) as socket:
        socket.send_text(json.dumps({"token": token}))
        assert socket.receive()["type"] == "websocket.close"
    assert client.post("/mcp", headers=only_looks, json={}).status_code != 200


def test_it_pairs_no_device_and_is_no_window_in_use(harness, looking):
    client, only_looks, _ = looking
    mine = {"Authorization": f"Bearer {TOKEN}"}
    assert client.get("/api/pages/mine", headers=only_looks).status_code == 200
    assert client.post("/api/_web/device", headers=only_looks, json={"name": "x"}).status_code == 403
    assert client.post("/api/_web/link", headers=only_looks).status_code == 403
    assert client.get("/api/_web/device", headers=only_looks).status_code == 403
    assert harness.devices.paired() == []
    assert client.get("/api/recent-clients", headers=mine).json() == []
    assert client.get("/api/pages/mine", headers=mine).status_code == 200
    assert client.get("/api/recent-clients", headers=mine).json() != []


def test_it_ends_with_the_picture(harness):
    verbs, client = _verbs(harness.app), harness.client()
    token = verbs[OPEN]("")[OPEN]
    header = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/pages/mine", headers=header).status_code == 200
    assert verbs[END](token) == {}
    assert client.get("/api/pages/mine", headers=header).status_code == 401
    assert client.get("/api/pages/mine", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_it_ends_by_itself_and_there_are_never_many():
    now = [0.0]
    pictures = Pictures(clock=lambda: now[0])
    first = pictures.open()
    assert pictures.accept(first)
    now[0] = LASTS_SECONDS
    assert pictures.accept(first) is None
    tokens = [pictures.open() for _ in range(AT_ONCE + 1)]
    assert [pictures.accept(token) is not None for token in tokens] == [False] + [True] * AT_ONCE


def test_only_the_command_line_has_the_command(make_kernel):
    kernel = make_kernel(builtins=True)
    heads = ("cli", "mcp", web.HEAD, api.HEAD, "agent")
    assert [head for head in heads if any(item.name == "shot" for item in exposed(kernel, head))] == ["cli"]
