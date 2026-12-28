"""The web head's end of the browser bridge: who may connect as the desktop, and what crosses it (ADR 0162)."""

import base64
import contextlib
import json
import logging
import re
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from heinzel.heads import _kit, web
from heinzel.heads.web import _browser_bridge, _resume, _serve
from heinzel.kernel._browser import NEEDS_DESKTOP, BrowserBridge, BrowserCommand, BrowserError
from heinzel.services.core._cookie_bridge import CookieBridge
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

TOKEN = "b" * 43
"""The bridge token: what only the desktop app's main process and the service it started know."""
SESSION = "s" * 43
"""The web app's session token, which every page of the app holds."""
ORIGIN = "http://testserver"
HELLO = {"hello": "hz-browser-bridge", "version": 1, "token": TOKEN}
READY = {"ready": True, "version": 1}
COMMAND = BrowserCommand(actor="chat-1", kind="heinzel", action="read", tab="t-00000001", arguments={"filter": "all"})


@pytest.fixture
def bridge() -> BrowserBridge:
    return BrowserBridge()


@pytest.fixture
def client(bridge, monkeypatch) -> TestClient:
    monkeypatch.setattr(_kit, "LOOPBACK", _kit.LOOPBACK | {"testserver"})
    app = FastAPI()
    _browser_bridge.add_route(app, token=TOKEN, port=None, bridge=lambda: bridge)
    return TestClient(app)


def connect(client, headers=None):
    return client.websocket_connect(_browser_bridge.PATH, headers={"origin": ORIGIN} if headers is None else headers)


def desktop(client):
    """A connected desktop: the socket after the hello and hz's ready answer."""
    socket = connect(client).__enter__()
    socket.send_text(json.dumps(HELLO))
    assert json.loads(socket.receive_text()) == READY
    return socket


def ask(bridge, command=COMMAND):
    """Run one command in a thread, as an operation does; returns the thread and where its outcome lands."""
    outcome: dict[str, object] = {}

    def run() -> None:
        try:
            outcome["result"] = bridge.request(command)
        except BrowserError as error:
            outcome["error"] = error

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


@pytest.mark.parametrize(
    "headers",
    [{"origin": "http://evil.example"}, {}, {"origin": ORIGIN, "sec-fetch-site": "cross-site"}],
    ids=["other origin", "no origin", "cross-site"],
)
def test_refuses_a_handshake_from_anywhere_but_this_computer(client, bridge, headers):
    with pytest.raises(WebSocketDisconnect) as refused, connect(client, headers):
        pass
    assert refused.value.code == 1008
    assert not bridge.available


def test_an_origin_shared_for_the_web_app_is_not_the_desktop(bridge, monkeypatch):
    # The route takes no allowed origins at all: a shared web app (ADR 0084) never reaches the browser.
    app = FastAPI()
    _browser_bridge.add_route(app, token=TOKEN, port=8737, bridge=lambda: bridge)
    headers = {"host": "hz.example.ts.net", "origin": "https://hz.example.ts.net"}
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        TestClient(app).websocket_connect(_browser_bridge.PATH, headers=headers),
    ):
        pass
    assert refused.value.code == 1008


@pytest.mark.parametrize(
    "hello",
    [
        {**HELLO, "token": "wrong"},
        {**HELLO, "token": SESSION},
        {**HELLO, "token": TOKEN + "x"},
        {**HELLO, "token": "\ud800" * 40},  # half a character: no bytes to compare
        {**HELLO, "token": None},
        {"token": TOKEN},
        {**HELLO, "version": 2},
        {**HELLO, "version": True},
        {**HELLO, "hello": "terminal"},
        {**HELLO, "extra": 1},
        [TOKEN],
        "not json",
    ],
)
def test_closes_without_the_exact_hello_and_the_session_token(client, bridge, hello):
    with connect(client) as socket:
        socket.send_text(hello if isinstance(hello, str) else json.dumps(hello))
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()
    assert closed.value.code == 1008
    assert not bridge.available


@pytest.mark.parametrize(
    ("token", "bridge"),
    [(TOKEN, None), (None, BrowserBridge())],
    ids=["the browser module is not loaded", "no desktop app started this service"],
)
def test_refuses_every_socket_without_a_bridge_or_a_bridge_token(monkeypatch, token, bridge):
    monkeypatch.setattr(_kit, "LOOPBACK", _kit.LOOPBACK | {"testserver"})
    app = FastAPI()
    _browser_bridge.add_route(app, token=token, port=None, bridge=lambda: bridge)
    with pytest.raises(WebSocketDisconnect) as refused, connect(TestClient(app)):
        pass
    assert refused.value.code == 1008


def test_the_session_token_of_the_web_app_never_opens_the_bridge(make_kernel, monkeypatch):
    # The whole web head: a page holds SESSION and passes Host and Origin, and is still not the desktop app.
    monkeypatch.setattr(_kit, "LOOPBACK", _kit.LOOPBACK | {"testserver"})
    kernel = make_kernel(builtins=True)
    client = TestClient(web.build(kernel, port=None, token=SESSION, static=None, bridge_token=TOKEN))
    bridge = _browser_bridge.kernel_bridge(kernel)
    assert bridge is not None
    with connect(client) as socket:
        socket.send_text(json.dumps({**HELLO, "token": SESSION}))
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()
    assert closed.value.code == 1008
    assert not bridge.available
    with connect(client) as socket:
        socket.send_text(json.dumps(HELLO))
        assert json.loads(socket.receive_text()) == READY
        assert bridge.available
    # Without a bridge token (hz ui serve in a terminal, no desktop app) nothing opens it, not even that token.
    plain = TestClient(web.build(make_kernel(builtins=True), port=None, token=SESSION, static=None))
    with pytest.raises(WebSocketDisconnect) as refused, connect(plain):
        pass
    assert refused.value.code == 1008


def test_a_bridge_token_is_well_formed_and_never_the_session_token():
    assert _browser_bridge.bridge_token(TOKEN, SESSION) == TOKEN
    for given in (None, "", "short", "b" * 31, "b" * 257, "b" * 40 + " x", "b" * 40 + "\n", SESSION):
        assert _browser_bridge.bridge_token(given, SESSION) is None


def test_a_command_goes_to_the_desktop_and_its_answer_comes_back(client, bridge):
    assert not bridge.available
    socket = desktop(client)
    assert bridge.available
    thread, outcome = ask(bridge)
    frame = json.loads(socket.receive_text())
    assert frame == {
        "id": frame["id"],
        "command": "read",
        "agent": {"id": "heinzel:chat-1", "name": "chat-1", "kind": "heinzel"},
        "args": {"filter": "all", "tab": "t-00000001"},
    }
    # Events and answers nobody waits for pass without harm.
    socket.send_text(json.dumps({"event": "take-over", "agent": "chat-1", "tab": "t-00000001"}))
    socket.send_text(json.dumps({"id": "unknown", "ok": True, "result": {}}))
    socket.send_text(
        json.dumps({"id": frame["id"], "ok": True, "result": {"url": "https://a.example.com/", "content": "x"}})
    )
    thread.join(scaled(5))
    assert outcome == {"result": {"url": "https://a.example.com/", "content": "x"}}

    thread, outcome = ask(bridge, BrowserCommand(actor="chat-1", kind="heinzel", action="tabs"))
    frame = json.loads(socket.receive_text())
    assert frame["args"] == {}
    socket.send_text(
        json.dumps(
            {"id": frame["id"], "ok": False, "error": {"code": "paused", "message": "The person took over this tab."}}
        )
    )
    thread.join(scaled(5))
    error = outcome["error"]
    assert isinstance(error, BrowserError)
    assert (error.code, str(error)) == ("paused", "The person took over this tab.")

    thread, outcome = ask(bridge)
    frame = json.loads(socket.receive_text())
    socket.send_text(json.dumps({"id": frame["id"], "ok": False, "error": {"code": "made-up", "message": "a\x00b"}}))
    thread.join(scaled(5))
    assert (outcome["error"].code, str(outcome["error"])) == ("failed", "a b")

    # The desktop leaves: a waiting command fails, and so does the next one.
    thread, outcome = ask(bridge)
    socket.receive_text()
    socket.close()
    thread.join(scaled(5))
    assert (outcome["error"].code, str(outcome["error"])) == ("unavailable", NEEDS_DESKTOP)
    assert not bridge.available
    with pytest.raises(BrowserError, match="needs the desktop app"):
        bridge.request(COMMAND)


@pytest.mark.parametrize(
    "frame",
    [
        {"id": "1", "ok": True},
        {"id": "1", "ok": "yes", "result": {}},
        {"id": "1", "ok": True, "result": {}, "more": 1},
        {"id": "1", "ok": True, "error": {"code": "paused", "message": "x"}},
        {"id": "1", "ok": False, "error": {"code": "paused"}},
        {"id": 1, "ok": True, "result": {}},
        {"event": "made-up", "agent": "chat-1", "tab": None},
        {"event": "stop", "agent": "chat-1"},
        {"command": "tabs"},
        [],
        "not json",
    ],
)
def test_a_frame_outside_the_protocol_ends_the_connection(client, bridge, frame):
    socket = desktop(client)
    socket.send_text(frame if isinstance(frame, str) else json.dumps(frame))
    with pytest.raises(WebSocketDisconnect) as closed:
        socket.receive_text()
    assert closed.value.code == 1002
    assert not bridge.available


def test_a_newer_desktop_replaces_the_older_one(client, bridge):
    first = desktop(client)
    second = desktop(client)
    with pytest.raises(WebSocketDisconnect) as closed:
        first.receive_text()
    assert closed.value.code == 1001
    # The newer one stays the link, also after the older socket's cleanup ran.
    thread, outcome = ask(bridge)
    frame = json.loads(second.receive_text())
    second.send_text(json.dumps({"id": frame["id"], "ok": True, "result": {}}))
    thread.join(scaled(5))
    assert outcome == {"result": {}}
    assert bridge.available
    second.close()


def test_agent_ids_are_apart_by_kind_and_stable_for_any_name():
    wire = _browser_bridge.wire_agent
    assert wire("ci-bot", "external") == {"id": "external:ci-bot", "name": "ci-bot", "kind": "external"}
    # A token named like a Heinzel's session, or like stdio's `local`, never shares that one's tabs.
    assert wire("chat-1", "heinzel")["id"] != wire("chat-1", "external")["id"]
    assert wire("local", "external")["id"] != wire("token:local", "external")["id"]
    assert wire("token:local", "external")["id"] == "external:token:local"
    spaced = wire("Release bot\n(2)", "external")
    assert spaced["name"] == "Release bot (2)"
    assert re.fullmatch(r"external:x-[0-9a-f]{32}", spaced["id"])
    assert spaced == wire("Release bot\n(2)", "external")
    assert spaced["id"] != wire("Release bot (2)", "external")["id"]
    long = wire("n" * 200, "heinzel")
    assert len(long["name"]) == 60
    assert re.fullmatch(r"heinzel:x-[0-9a-f]{32}", long["id"])
    assert all(
        re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", wire(actor, "external")["id"]) for actor in ("a" * 71, "a" * 72, "ü", "")
    )


def test_a_commit_card_may_wait_for_the_person_and_a_silent_desktop_times_out(client, bridge, monkeypatch):
    monkeypatch.setattr(_browser_bridge, "ANSWER_SECONDS", 0.05)
    monkeypatch.setattr(_browser_bridge, "CONFIRM_SLACK_SECONDS", 0.0)
    socket = desktop(client)
    thread, outcome = ask(bridge)
    socket.receive_text()
    thread.join(scaled(5))
    assert outcome["error"].code == "timeout"
    confirm = BrowserCommand(
        actor="ci-bot",
        kind="external",
        action="confirm",
        tab="t-00000001",
        arguments={"summary": "Send", "fingerprint": "a" * 64, "seconds": 2},
    )
    thread, outcome = ask(bridge, confirm)
    frame = json.loads(socket.receive_text())
    thread.join(scaled(0.3))
    assert thread.is_alive()
    socket.send_text(json.dumps({"id": frame["id"], "ok": True, "result": {"approved": True}}))
    thread.join(scaled(5))
    assert outcome == {"result": {"approved": True}}
    socket.close()


def test_the_cookie_consent_dialog_may_wait_for_the_person(client, bridge, monkeypatch):
    """The desktop's native dialog of a Chrome import (ADR 0173) waits for a click, as a commit card does."""
    monkeypatch.setattr(_browser_bridge, "ANSWER_SECONDS", 0.05)
    monkeypatch.setattr(_browser_bridge, "CONFIRM_SLACK_SECONDS", 0.0)
    socket = desktop(client)
    consent = BrowserCommand(
        actor="cookie-import",
        kind="person",
        action="cookies_consent",
        arguments={"purpose": "import", "sites": [{"site": "example.org", "cookies": 1, "kind": None}], "seconds": 2},
    )
    thread, outcome = ask(bridge, consent)
    frame = json.loads(socket.receive_text())
    thread.join(scaled(0.3))
    assert thread.is_alive()
    socket.send_text(json.dumps({"id": frame["id"], "ok": True, "result": {"allowed": False}}))
    thread.join(scaled(5))
    assert outcome == {"result": {"allowed": False}}
    socket.close()


OTHER = "o" * 43
"""Another program's bridge token."""
MALFORMED = "not!a~bridge~token~qz7"
"""A token the slot refuses as malformed; no unrelated log record holds this string."""


@pytest.fixture
def slot_client(bridge, monkeypatch):
    monkeypatch.setattr(_kit, "LOOPBACK", _kit.LOOPBACK | {"testserver"})
    slot = _browser_bridge.BridgeSlot(SESSION, TOKEN)
    app = FastAPI()
    _browser_bridge.add_route(app, token=slot, port=None, bridge=lambda: bridge)
    return slot, TestClient(app)


def events(caplog) -> list[tuple[str, object]]:
    """The bridge's audit events, each with its refusal reason."""
    found = [record for record in caplog.records if record.name == "heinzel.browser.bridge"]
    return [(getattr(record, "event", ""), getattr(record, "reason", None)) for record in found]


def wait_until(condition) -> None:
    """Poll until the server saw the socket close: its cleanup runs on the server's loop."""
    pause = threading.Event()
    end = time.monotonic() + scaled(5)
    while not condition() and time.monotonic() < end:
        pause.wait(scaled(0.01))
    assert condition()


def test_no_other_program_replaces_the_token_while_the_desktop_is_connected(slot_client, bridge, caplog):
    slot, client = slot_client
    caplog.set_level(logging.INFO)
    socket = desktop(client)
    assert slot.connected
    assert slot.register(OTHER) is False
    assert slot.current() == TOKEN
    # The connected desktop keeps the browser: a command still reaches it.
    thread, outcome = ask(bridge)
    frame = json.loads(socket.receive_text())
    socket.send_text(json.dumps({"id": frame["id"], "ok": True, "result": {}}))
    thread.join(scaled(5))
    assert outcome == {"result": {}}
    # The other token opens nothing.
    with connect(client) as other:
        other.send_text(json.dumps({**HELLO, "token": OTHER}))
        with pytest.raises(WebSocketDisconnect) as closed:
            other.receive_text()
    assert closed.value.code == 1008
    assert events(caplog) == [("browser.bridge.refused", "desktop-connected")]
    socket.close()


def test_the_same_desktop_registers_and_reconnects_while_connected(slot_client, bridge):
    slot, client = slot_client
    first = desktop(client)
    # `hz ui attach` again with its own token (a lost service, a probe), then a new socket.
    assert slot.register(TOKEN) is True
    second = desktop(client)
    with pytest.raises(WebSocketDisconnect):
        first.receive_text()
    assert slot.current() == TOKEN
    assert bridge.available
    second.close()
    wait_until(lambda: not slot.connected)


def test_a_restarted_desktop_with_a_new_token_takes_over_once_the_old_one_left(slot_client, bridge, caplog):
    slot, client = slot_client
    caplog.set_level(logging.INFO)
    socket = desktop(client)
    socket.close()
    wait_until(lambda: not slot.connected and not bridge.available)
    assert slot.register(OTHER) is True
    assert slot.current() == OTHER
    with connect(client) as fresh:
        fresh.send_text(json.dumps({**HELLO, "token": OTHER}))
        assert json.loads(fresh.receive_text()) == READY
        assert slot.connected
    assert ("browser.bridge.replaced", None) in events(caplog)


def test_a_web_restart_hands_the_registered_desktop_token_to_its_successor(monkeypatch):
    # A service the desktop attached to later (no token at start) hands the registered token on when it restarts.
    first = _browser_bridge.BridgeSlot(SESSION, None)
    assert first.register(TOKEN) is True
    executed = []
    monkeypatch.delenv(web.BROWSER_BRIDGE, raising=False)
    handover = _serve._Handover(
        None, SESSION, first.current, lambda *call: executed.append(call), pending=lambda: False
    )
    handover.fd = 7
    handover._replace()
    [(_executable, _command, environment)] = executed
    assert web.BROWSER_BRIDGE not in environment
    assert not any(secret in value for value in environment.values() for secret in (SESSION, TOKEN))
    _session, bridge_token = _resume.accept(environment[web.RESUME], None)
    successor = _browser_bridge.BridgeSlot(SESSION, bridge_token)
    assert successor.current() == TOKEN
    assert successor.register(TOKEN) is True  # the desktop's re-attach is taken
    assert successor.admit(OTHER) is False
    # A crash restart hands nothing on; the desktop's own token fills the empty slot.
    forgotten = _browser_bridge.BridgeSlot(SESSION, None)
    assert forgotten.register(TOKEN) is True
    assert forgotten.current() == TOKEN


@pytest.mark.parametrize("fails", [False, True])
def test_a_web_restart_ends_the_mcp_servers_first_and_goes_on_when_that_fails(fails):
    """The next hz has the same number: a server that ignores the end of its input would look like one of its own."""
    done = []
    handover = _serve._Handover(None, SESSION, lambda: None, lambda *_: done.append("started"), pending=lambda: False)

    def let_go():
        done.append("ended")
        if fails:
            raise RuntimeError

    handover.fd, handover.let_go = 7, let_go
    handover.take_over()
    assert done == ["ended", "started"]


def test_a_socket_opened_under_an_older_token_cannot_take_over_a_connected_desktop(slot_client, bridge, caplog):
    # The hello is checked against the token current when it arrives, not when the socket opened (ei58y F2).
    slot, client = slot_client
    caplog.set_level(logging.INFO)
    with connect(client) as early:  # opened under TOKEN, hello held back
        assert slot.register(OTHER) is True  # nobody connected yet: the real app's new token
        with connect(client) as real:
            real.send_text(json.dumps({**HELLO, "token": OTHER}))
            assert json.loads(real.receive_text()) == READY
            early.send_text(json.dumps(HELLO))
            with pytest.raises(WebSocketDisconnect) as closed:
                early.receive_text()
            assert closed.value.code == 1008
            assert slot.current() == OTHER
            # The real desktop still holds the browser: a command reaches it.
            thread, outcome = ask(bridge)
            frame = json.loads(real.receive_text())
            real.send_text(json.dumps({"id": frame["id"], "ok": True, "result": {}}))
            thread.join(scaled(5))
            assert outcome == {"result": {}}
            assert slot.register(TOKEN) is False
    wait_until(lambda: not slot.connected)


def test_an_abrupt_disconnect_frees_the_slot(slot_client, bridge):
    slot, client = slot_client
    socket = desktop(client)
    assert slot.connected
    socket.send({"type": "websocket.disconnect", "code": 1006})  # the peer vanished: no close frame
    wait_until(lambda: not slot.connected and not bridge.available)
    assert slot.register(OTHER) is True


def test_bridge_slot_logs_never_carry_a_token(slot_client, caplog):
    slot, client = slot_client
    caplog.set_level(logging.DEBUG)
    socket = desktop(client)
    assert slot.register(OTHER) is False
    assert slot.register(MALFORMED) is False
    socket.close()
    wait_until(lambda: not slot.connected)
    assert slot.register(OTHER) is True
    assert [event for event, _reason in events(caplog)] == [
        "browser.bridge.refused",
        "browser.bridge.refused",
        "browser.bridge.replaced",
    ]
    for record in caplog.records:
        shown = f"{record.getMessage()} {vars(record)}"
        for token in (TOKEN, OTHER, SESSION, MALFORMED):
            assert token not in shown


COOKIES = "c" * 43
"""The Mac app's token, for the cookie import alone."""


@pytest.fixture
def two(bridge, monkeypatch):
    """The slots of the desktop app and the Mac app, each with its bridge, and a client."""
    monkeypatch.setattr(_kit, "LOOPBACK", _kit.LOOPBACK | {"testserver"})
    slots, cookies, app = _browser_bridge.BridgeSlots(SESSION, None), CookieBridge(), FastAPI()
    _browser_bridge.add_route(app, token=slots, port=None, bridge=lambda: bridge, cookies=lambda: cookies)
    return slots, cookies, TestClient(app)


WHERE = "testserver"
"""What both sides put into their proof; the test server has no port."""
NONCE = "n" * 43


def proven(socket, token: str = COOKIES, where: str = WHERE, **place: str) -> dict:
    """An app's end: it proves that it knows `token` and hears what hz says then, `{}` for a closed socket."""
    socket.send_text(json.dumps({"hello": "hz-browser-bridge", "version": 1, "nonce": NONCE, **place}))
    try:
        theirs = json.loads(socket.receive_text())
        assert set(theirs) == {"nonce", "proof"}
        socket.send_text(json.dumps({"proof": _browser_bridge.proof(token, "app", where, NONCE, theirs["nonce"])}))
        return {**json.loads(socket.receive_text()), "hz": theirs}
    except WebSocketDisconnect:
        return {}


def test_hz_proves_that_it_knows_the_apps_token_and_neither_side_sends_it(two):
    slots, cookies, client = two
    slots.register(f"cookies:{COOKIES}")
    with connect(client) as mac:
        said = proven(mac)
        theirs = said.pop("hz")
        assert (said, cookies.available) == (READY, True)
        assert theirs["proof"] == _browser_bridge.proof(COOKIES, "hz", WHERE, NONCE, theirs["nonce"])
        assert COOKIES not in json.dumps(theirs)
    with connect(client) as again:
        assert proven(again)["hz"]["nonce"] != theirs["nonce"], "what one connection heard opens no other"


@pytest.mark.parametrize(
    "frame",
    [
        {**HELLO, "token": COOKIES},  # the token itself: whoever has it from the port must not get in with it
        {"hello": "hz-browser-bridge", "version": 1, "nonce": "short"},
        {"hello": "hz-browser-bridge", "version": 1, "nonce": NONCE, "token": COOKIES},
        {"hello": "hz-browser-bridge", "version": True, "nonce": NONCE},
    ],
    ids=["the token", "a short value", "both", "another version"],
)
def test_the_mac_apps_place_takes_a_proof_and_nothing_else(two, frame):
    slots, cookies, client = two
    slots.register(f"cookies:{COOKIES}")
    with connect(client) as mac:
        mac.send_text(json.dumps(frame))
        with pytest.raises(WebSocketDisconnect) as closed:
            mac.receive_text()
    assert (closed.value.code, cookies.available) == (1008, False)


@pytest.mark.parametrize(
    ("token", "where"), [(OTHER, WHERE), (COOKIES, "127.0.0.1:1")], ids=["another token", "passed on from elsewhere"]
)
def test_a_wrong_proof_opens_nothing(two, token, where):
    slots, cookies, client = two
    slots.register(f"cookies:{COOKIES}")
    with connect(client) as mac:
        assert proven(mac, token, where) == {}
    assert not cookies.available


@pytest.mark.parametrize(
    "given", ["\ud800" * 64, "\u00e9" * 64, "0" * 64], ids=["half a character", "accents", "zeros"]
)
def test_what_is_no_proof_is_refused_without_an_error(two, given):
    slots, cookies, client = two
    slots.register(f"cookies:{COOKIES}")
    with connect(client) as mac:
        mac.send_text(json.dumps({"hello": "hz-browser-bridge", "version": 1, "nonce": NONCE}))
        mac.receive_text()
        mac.send_text(json.dumps({"proof": given}))
        with pytest.raises(WebSocketDisconnect) as closed:
            mac.receive_text()
    assert (closed.value.code, cookies.available) == (1008, False)


def test_nobody_proves_anything_while_no_app_has_registered(two):
    with pytest.raises(WebSocketDisconnect) as closed, connect(two[2]):
        pass
    assert closed.value.code == 1008


def test_after_a_restart_the_place_waits_a_moment_for_the_app_that_had_it(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(_browser_bridge.time, "monotonic", lambda: now[0])
    after = _browser_bridge.BridgeSlots(SESSION, f"{TOKEN} {COOKIES}")
    assert after.register(f"cookies:{OTHER}") is False
    assert after.register(f"cookies:{COOKIES}") is True, "the app itself is never refused"
    assert after.register(OTHER) is True, "the desktop app may start anew with another token at once"
    now[0] += _browser_bridge.COMES_BACK + 0.1
    assert after.register(f"cookies:{OTHER}") is True
    assert _browser_bridge.BridgeSlots(SESSION, None).register(f"cookies:{OTHER}") is True


@pytest.mark.parametrize("first", ["desktop", "mac"])
def test_the_mac_app_never_takes_the_browser_from_the_desktop_app_nor_the_other_way_round(two, bridge, first):
    slots, cookies, client = two
    tokens = {"desktop": (TOKEN, bridge, slots.tabs), "mac": (COOKIES, cookies, slots.cookies)}
    sockets = {}
    for name in sorted(tokens, key=lambda name: name != first):
        token, link, slot = tokens[name]
        assert slots.register(token if name == "desktop" else f"cookies:{token}") is True
        sockets[name] = connect(client).__enter__()
        if name == "mac":
            assert proven(sockets[name])["ready"] is True
        else:
            sockets[name].send_text(json.dumps({**HELLO, "token": token}))
            assert json.loads(sockets[name].receive_text()) == READY
        assert (slot.connected, link.available) == (True, True)
    assert slots.register("cookies:" + OTHER) is False, "while the Mac app is connected nobody takes its place"
    assert slots.register(OTHER) is False
    thread, outcome = ask(bridge)  # an agent's tab command goes to the desktop app alone
    frame = json.loads(sockets["desktop"].receive_text())
    sockets["desktop"].send_text(json.dumps({"id": frame["id"], "ok": True, "result": {}}))
    thread.join(scaled(5))
    assert outcome == {"result": {}}
    sockets["mac"].close()
    wait_until(lambda: not cookies.available and not slots.cookies.connected)
    assert bridge.available
    sockets["desktop"].close()
    wait_until(lambda: not bridge.available)


def test_with_the_mac_app_alone_an_agents_tab_still_needs_the_desktop_app(two, bridge):
    slots, cookies, client = two
    assert slots.register(f"cookies:{COOKIES}") is True
    with connect(client) as mac:
        assert proven(mac)["ready"] is True
        assert cookies.available
        thread, outcome = ask(bridge)
        thread.join(scaled(5))
        assert outcome["error"].code == "unavailable"


def test_the_mac_app_runs_the_tabs_of_agents_when_no_desktop_app_has_them(two, bridge):
    slots, cookies, client = two
    assert slots.register(f"app-tabs:{TOKEN}") is True
    assert slots.register(f"cookies:{COOKIES}") is True
    with connect(client) as old:
        old.send_text(json.dumps(HELLO))  # its token is proven, never sent
        with pytest.raises(WebSocketDisconnect):
            old.receive_text()
    with connect(client) as mac:
        assert proven(mac, TOKEN, place="tabs")["ready"] is True
        assert (bridge.available, cookies.available) == (True, False)
        thread, outcome = ask(bridge)
        mac.send_text(json.dumps({"id": json.loads(mac.receive_text())["id"], "ok": True, "result": {"tabs": []}}))
        thread.join(scaled(5))
        assert outcome["result"] == {"tabs": []}
        assert slots.register(f"proven:{OTHER}") is False, "a desktop app that comes later finds the place taken"
    wait_until(lambda: not slots.tabs.connected)
    assert slots.register(f"app-tabs:{OTHER}") is True, "the Mac app again, with the token of its next attach"
    assert slots.register(f"proven:{TOKEN}") is True, "and a desktop app may have the place now"


@pytest.mark.parametrize("mark", ["", "proven:"])
def test_the_mac_app_leaves_the_tabs_to_a_desktop_app_that_is_only_away_for_a_moment(two, bridge, monkeypatch, mark):
    slots, _, client = two
    clock = [1000.0]
    monkeypatch.setattr(_browser_bridge.time, "monotonic", lambda: clock[0])
    assert slots.register(mark + TOKEN) is True
    assert slots.register(f"app-tabs:{OTHER}") is False, "it attached and is about to connect"
    clock[0] += 3600
    with connect(client) as desktop:
        if mark:
            assert proven(desktop, TOKEN, place="tabs")["ready"] is True
        else:
            desktop.send_text(json.dumps(HELLO))
            assert json.loads(desktop.receive_text()) == READY
        assert slots.register(f"app-tabs:{OTHER}") is False
    # monotonic stands still, so nothing here waits on it.
    for _ in range(500):
        if not slots.tabs.connected:
            break
        time.sleep(scaled(0.01))
    after = _browser_bridge.BridgeSlots(SESSION, slots.current())
    for held in (slots, after):
        clock[0] = 4600.0 + _browser_bridge.DESKTOP_RETURNS - 1
        assert held.register(f"app-tabs:{OTHER}") is False
        assert held.tabs.current() == TOKEN
        clock[0] += 2
        assert held.register(f"app-tabs:{OTHER}") is True, "that app was quit"
        assert (held.app, held.proven, held.tabs.current()) == (True, True, OTHER)


@pytest.mark.parametrize("same_port", [True, False])
def test_a_restart_hands_the_mac_apps_place_for_tabs_on(same_port):
    before = _browser_bridge.BridgeSlots(SESSION, None)
    assert before.register(f"app-tabs:{TOKEN}")
    assert before.register(f"cookies:{COOKIES}")
    after = _browser_bridge.BridgeSlots(SESSION, before.current(), same_port=same_port)
    assert (after.app, after.proven) == (True, True)
    assert (after.tabs.current(), after.cookies.current()) == ((TOKEN, COOKIES) if same_port else (None, None))
    assert after.register(f"app-tabs:{OTHER}") is True, "the place was its own: it need not wait"


def test_the_mac_apps_token_never_moves_to_a_newly_taken_port():
    before = _browser_bridge.BridgeSlots(SESSION, None)
    assert before.register(TOKEN)
    assert before.register(f"cookies:{COOKIES}")
    after = _browser_bridge.BridgeSlots(SESSION, before.current(), same_port=False)
    assert (after.tabs.current(), after.cookies.current()) == (TOKEN, None)
    assert after.register(f"cookies:{OTHER}") is True, "the app's next attach brings a new one at once"


def test_both_ends_make_the_same_proof():
    # The same values are in desktop/test/browser-bridge.test.js.
    assert _browser_bridge.proof("t" * 43, "hz", "127.0.0.1:8737", "a" * 43, "b" * 43) == (
        "d99e24745141e62b71e5d90f60518b302379bb2a9a74594c282b50a3afd0cae3"
    )


def test_a_desktop_app_that_proves_its_token_gets_in_with_nothing_else(two, bridge):
    slots, cookies, client = two
    assert slots.register(f"proven:{TOKEN}") is True
    assert slots.register(f"cookies:{COOKIES}") is True
    with connect(client) as old:
        old.send_text(json.dumps(HELLO))  # the token itself, as somebody has it who listened on the port
        with pytest.raises(WebSocketDisconnect) as closed:
            old.receive_text()
    assert (closed.value.code, bridge.available) == (1008, False)
    for token, place in [(OTHER, "tabs"), (COOKIES, "tabs"), (TOKEN, "cookies"), (TOKEN, "elsewhere")]:
        with connect(client) as wrong:
            assert proven(wrong, token, place=place) == {}
    assert not cookies.available
    with connect(client) as app:
        assert proven(app, TOKEN, place="tabs")["ready"] is True
        assert (bridge.available, cookies.available) == (True, False)
        assert slots.register(f"proven:{OTHER}") is False, "while it is connected nobody takes its place"


def test_an_older_desktop_app_goes_on_until_it_has_updated_itself(two, bridge):
    slots, _, client = two
    assert slots.register(TOKEN) is True
    with connect(client) as old:
        old.send_text(json.dumps(HELLO))
        assert json.loads(old.receive_text()) == READY
    wait_until(lambda: not slots.tabs.connected and not bridge.available)
    assert slots.register(f"proven:{TOKEN}") is True, "the same app, updated"
    with connect(client) as old:
        old.send_text(json.dumps(HELLO))
        with pytest.raises(WebSocketDisconnect):
            old.receive_text()


@pytest.mark.parametrize("mark", ["", "proven:"])
@pytest.mark.parametrize("same_port", [True, False])
def test_a_restart_keeps_how_the_desktop_app_connects(mark, same_port):
    before = _browser_bridge.BridgeSlots(SESSION, None)
    assert before.register(mark + TOKEN) is True
    after = _browser_bridge.BridgeSlots(SESSION, before.current(), same_port=same_port)
    assert after.proven is bool(mark)
    assert after.tabs.current() == (TOKEN if same_port or not mark else None), "a proven token stays with its socket"


@pytest.mark.parametrize("held", [(TOKEN, None), (None, COOKIES), (TOKEN, COOKIES), (None, None)])
def test_a_restart_hands_both_tokens_on_each_into_its_own_slot(held):
    before = _browser_bridge.BridgeSlots(SESSION, None)
    for token, prefix in zip(held, ("", "cookies:"), strict=True):
        assert token is None or before.register(prefix + token)
    after = _browser_bridge.BridgeSlots(SESSION, before.current())
    assert (after.tabs.current(), after.cookies.current()) == held
    # An hz from before the second slot reads one token or none, never a wrong one.
    assert _browser_bridge.bridge_token(before.current(), SESSION) == (held[0] if held[1] is None else None)


def raw(port: int, *frames: dict) -> None:
    """A program that says `frames` to the bridge and hangs up at once, without a goodbye."""
    with socket.create_connection(("127.0.0.1", port), scaled(5)) as line:
        line.sendall(
            f"GET {_browser_bridge.PATH} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
            f"Sec-WebSocket-Key: {base64.b64encode(bytes(16)).decode()}\r\n\r\n".encode()
        )
        assert b" 101 " in line.recv(4096)
        for frame in frames:
            text = json.dumps(frame).encode()
            line.sendall(bytes([0x81, 0x80 | len(text), 0, 0, 0, 0]) + text)  # one short, masked text frame


@pytest.mark.parametrize(
    "frames",
    [[], [{"hello": "hz-browser-bridge", "version": 1, "nonce": NONCE}], [{"hello": "x"}]],
    ids=["before the hello", "before the proof", "after a wrong hello"],
)
def test_an_app_that_hangs_up_first_leaves_no_traceback_in_the_log(caplog, frames):
    caplog.set_level(logging.INFO)
    with contextlib.closing(socket.socket()) as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    slots, app, ended = _browser_bridge.BridgeSlots(SESSION, None), FastAPI(), threading.Event()
    slots.register(f"cookies:{COOKIES}")
    _browser_bridge.add_route(app, token=slots, port=port, bridge=lambda: None, cookies=CookieBridge)

    async def watched(scope, receive, send):
        try:
            await app(scope, receive, send)
        finally:
            if scope["type"] == "websocket":
                ended.set()

    config = uvicorn.Config(watched, host="127.0.0.1", port=port, log_config=None, lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        wait_until(lambda: server.started)
        raw(port, *frames)
        assert ended.wait(scaled(10))
    finally:
        server.should_exit = True
        thread.join(scaled(10))
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR] == []
