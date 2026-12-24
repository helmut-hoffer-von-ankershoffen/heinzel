"""The desktop app's own bridge code against hz's own: both prove that they know the token (ADR 0162)."""

import contextlib
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated

import pytest
import uvicorn
from fastapi import Body, FastAPI, WebSocket

from heinzel.heads.web import _browser_bridge
from heinzel.kernel import PersistentWeb
from heinzel.kernel._browser import BrowserBridge, BrowserCommand, BrowserError
from heinzel.modules.system.lifecycle._web_support import register_bridge
from heinzel.testing import scaled
from heinzel.testing.heads import typed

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
WHOLE_APP = """
const [source, hz] = process.argv.slice(1);
const { createBrowserBridge, PATIENCE_MS } = await import(source + "/browser-bridge.js");
const { createOwnedCli } = await import(source + "/owned-cli.js");
const { lifecycle } = await import(source + "/connection.js");
const bridge = createBrowserBridge({ connection: () => owned.currentConnection(), listen: () => () => {},
  engine: { handle: async ({ command }) => ({ heard: command }) }, unknown: () => void owned.renew(),
  setTimer: (run, wait) => setTimeout(run, wait === PATIENCE_MS ? wait : wait / 10) });
const owned = createOwnedCli({ executable: () => hz, bridge, probe: (connection) => lifecycle(connection),
  probeIntervalMs: 200, setInterval: () => 1, clearInterval: () => {} }); // the app's regular look is not the subject
await owned.start();
bridge.start();
process.stdin.on("end", () => { bridge.stop(); process.exit(0); }).resume();
"""
STAND_IN = """#!{python}
import json, sys, urllib.request
given = json.dumps(sys.stdin.read()).encode()
asked = urllib.request.Request("http://127.0.0.1:{port}/attach", given, {{"Content-Type": "application/json"}})
printed, said = json.load(urllib.request.urlopen(asked))
sys.stdout.write(printed)
sys.stderr.write(said)
"""
"""In place of the installed `hz`: the service of the test runs the real `hz ui attach` for it."""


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


@pytest.mark.parametrize("reads", ["both lines", "the first line"], ids=["new hz ui attach", "old hz ui attach"])
def test_an_app_that_attached_before_hz_restarted_into_its_update_comes_back_by_itself(
    port, tmp_path, make_kernel, reads
):
    # hz is updated, but the service of the version before still runs when the app attaches: it knows no `proven:`.
    # The app's own token must never be offered to it without the mark.
    kernel, link, registered = make_kernel(builtins=True), f"http://127.0.0.1:{port}/#token={'s' * 43}", []

    def service(name: str, slots: _browser_bridge.BridgeSlot | _browser_bridge.BridgeSlots) -> FastAPI:
        bridge, hz = BrowserBridge(), FastAPI()
        _browser_bridge.add_route(hz, token=slots, port=port, bridge=lambda: bridge)
        hz.state.bridge = bridge

        @hz.get("/api/lifecycle")
        def lifecycle() -> dict[str, str]:
            return {"instance": name, "version": name}

        @hz.post("/attach")
        def attach(given: Annotated[str, Body()]) -> list[str]:
            def register(command: str) -> dict:
                registered.append(name)
                return {"bridge": slots.register(command.removeprefix("bridge "))}

            def attached(_port: int, token: str | None) -> str:
                clock = iter(range(10))
                register_bridge(register, token or "", link, (lambda: next(clock), lambda _seconds: None))
                return link

            kernel.bind(PersistentWeb, PersistentWeb(open_local=lambda: link, attach=attached))
            lines = given if reads == "both lines" else given.split("\n", maxsplit=1)[0] + "\n"
            said = typed(kernel, ["ui", "attach", "--bridge-token-stdin"], lines).detail
            return [f"{link}\n", said.replace(f"{link}\n", "")] if f"{link}\n" in said else ["", said]

        return hz

    executable = tmp_path / "hz"
    executable.write_text(STAND_IN.format(python=sys.executable, port=port))
    executable.chmod(0o700)
    before = _browser_bridge.BridgeSlot("s" * 43, None)
    command = ["node", "--input-type=module", "-e", WHOLE_APP, MODULE.parent.as_uri(), str(executable)]
    with contextlib.ExitStack() as stack:
        with listening(service("before", before), port):
            app = subprocess.Popen(command, stdin=subprocess.PIPE)
            assert app.stdin is not None
            stack.callback(app.wait, scaled(10))
            stack.callback(app.stdin.close)
            until(lambda: "before" in registered)
            time.sleep(scaled(0.5))  # the app has heard by now that this one doesn't know it
        handed = before.current()
        assert (handed is None) is (reads == "both lines"), "only an `hz ui attach` from before tells it the token"
        after = _browser_bridge.BridgeSlots("s" * 43, handed)
        hz = service("after", after)
        # The service of the update brings its own `hz ui attach`.
        reads = "both lines"
        with listening(hz, port):
            asked = BrowserCommand(actor="chat-1", kind="heinzel", action="tabs", arguments={})

            def answered() -> bool:
                with contextlib.suppress(BrowserError):
                    return hz.state.bridge.request(asked) == {"heard": "tabs"}
                return False

            until(answered)
            assert after.proven, "hz takes nothing but the proof for the token it has now"
            assert after.tabs.current() not in {None, handed}
            assert registered.count("after") == 1
