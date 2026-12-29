"""A person chats in the browser with a Heinzel on another computer of theirs, at two real hz (ADR 0243)."""

import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests.e2e._person import known_person, no_claude
from tests.fixtures.local_http import LoopbackThreadingHTTPServer
from tests.integration._two_workspaces import TOKEN, AcmeTracker, Two, until, workspaces_apart

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
STATIC = REPO / "src" / "heinzel" / "heads" / "web" / "static"


@contextmanager
def _told(what: dict[str, Callable[[], object]]) -> Iterator[str]:
    """What the browser's script can do to the wire and to the made-up model.

    Yields:
        The address it does that at.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            does = what.get(self.path.strip("/"))
            if does is not None:
                does()
            self.send_response(200 if does is not None else 404)
            self.end_headers()

        def log_message(self, *_: object) -> None:
            """Say nothing."""

    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def apart(make_kernel, settings, tmp_path, monkeypatch) -> Iterator[Two]:
    """Two connected workspaces with the built app; nobody has pressed for chats yet."""
    known_person(monkeypatch)
    no_claude(monkeypatch, tmp_path)
    with workspaces_apart(make_kernel, settings, tmp_path, monkeypatch, STATIC) as both:
        yield both


@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_one_press_opens_the_chat_and_it_survives_a_cut_wire(apart, engine):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", engine], cwd=REPO, capture_output=True, check=True, timeout=scaled(600)
    )
    asked = apart.script.asked
    with _told(
        {
            "cut": apart.wire.cut,
            "mend": apart.wire.mend,
            "hold": apart.script.on.clear,
            "began": lambda: until(lambda: "Tell me something long" in asked),
            "go": apart.script.on.set,
        }
    ) as wire:
        addresses = [f"http://127.0.0.1:{port}/#token={TOKEN}" for port in (apart.larch.port, apart.birch.port)]
        shots = [os.environ["HZ_SHOTS"]] if "HZ_SHOTS" in os.environ else []
        result = subprocess.run(
            [*run, "node", "e2e/chat-there.mjs", *addresses, wire, engine, *shots],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(600),
        )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1])["done"] is True
    assert len(AcmeTracker.events) == 1, "the card was done at birch, once"
    assert sorted(asked) == sorted(set(asked)), "the model was asked once for each message"
