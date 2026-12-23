"""The desktop app's own bridge code against hz's own: both prove that they know the token (ADR 0162)."""

import contextlib
import json
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, WebSocket

from heinzel.heads.web import _browser_bridge
from heinzel.kernel._browser import BrowserBridge, BrowserCommand
from heinzel.testing import scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("node") is None, reason="The desktop app's code runs in Node"),
]
MODULE = Path(__file__).resolve().parents[2] / "desktop/src/browser-bridge.js"
APP = """
import { createInterface } from "node:readline";
const [module, origin] = process.argv.slice(1);
const { createBrowserBridge } = await import(module);
const bridge = createBrowserBridge({ connection: () => ({ origin }), listen: () => () => {},
  engine: { handle: async ({ command }) => ({ heard: command }) } });
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
console.log(bridge.offer().split("\\n")[0]);
await lines.next();
bridge.registered(true);
bridge.start();
for (let left = 40; left && !bridge.connected(); left -= 1) await new Promise((done) => setTimeout(done, 50));
console.log(bridge.connected() ? "open" : "refused");
await lines.next();
bridge.stop();
process.exit(0);
"""


def until(true: Callable[[], object]) -> None:
    end = time.monotonic() + scaled(10)
    while not true() and time.monotonic() < end:
        time.sleep(scaled(0.02))
    assert true()


@contextlib.contextmanager
def listening(app: FastAPI, port: int) -> Iterator[None]:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        until(lambda: server.started)
        yield
    finally:
        server.should_exit = True
        thread.join(scaled(10))


@pytest.fixture
def port() -> int:
    with contextlib.closing(socket.socket()) as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


@contextlib.contextmanager
def desktop(port: int) -> Iterator[tuple[Callable[[], str], str]]:
    """The app's code in Node: what it says after it was told to go on, and the token of its attach."""
    command = ["node", "--input-type=module", "-e", APP, MODULE.as_uri(), f"http://127.0.0.1:{port}"]
    app = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert app.stdin is not None
    assert app.stdout is not None
    told, heard = app.stdin, app.stdout

    def go_on() -> str:
        told.write("\n")
        told.flush()
        return heard.readline().strip()

    try:
        yield go_on, heard.readline().strip()
    finally:
        told.close()
        app.wait(scaled(10))
        heard.close()


def test_the_desktop_app_and_hz_know_each_other_by_the_token_neither_sends(port):
    slots, bridge, hz = _browser_bridge.BridgeSlots("s" * 43, None), BrowserBridge(), FastAPI()
    _browser_bridge.add_route(hz, token=slots, port=port, bridge=lambda: bridge)
    with listening(hz, port), desktop(port) as (go_on, token):
        assert slots.register(f"proven:{token}") is True
        assert go_on() == "open"
        command = BrowserCommand(actor="chat-1", kind="heinzel", action="tabs", arguments={})
        assert bridge.request(command) == {"heard": "tabs"}


def test_whoever_listens_on_hzs_port_hears_nothing_the_desktop_app_could_be_taken_for(port):
    heard: list[dict] = []
    squatter = FastAPI()

    @squatter.websocket(_browser_bridge.PATH)
    async def take(websocket: WebSocket) -> None:
        await websocket.accept()
        with contextlib.suppress(Exception):
            heard.append(json.loads(await websocket.receive_text()))
            await websocket.send_text(json.dumps({"ready": True, "version": 1}))
            heard.append(json.loads(await websocket.receive_text()))

    with listening(squatter, port), desktop(port) as (go_on, token):
        assert go_on() == "refused"
    assert heard
    assert {frozenset(frame) for frame in heard} == {frozenset({"hello", "version", "place", "nonce"})}
    assert token not in json.dumps(heard)
