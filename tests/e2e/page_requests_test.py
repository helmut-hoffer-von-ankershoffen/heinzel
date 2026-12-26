"""Page requests reach a real `hz ui` as the browser sent them, also through the app's worker (ADR 0046)."""

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from heinzel import Config, Settings
from heinzel.heads import web
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def served(make_kernel, tmp_path, monkeypatch):
    """A real `hz ui` with a home and a built app of its own, and the file its worker is served from."""
    known_person(monkeypatch)
    static = shutil.copytree(web_build.ensure_built(), tmp_path / "static")
    monkeypatch.setitem(web.serve.__kwdefaults__, "static", static)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / f"xdg-{name.lower()}"))
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    folders = {f"{name}_dir": tmp_path / name for name in ("data", "cache", "state", "log")}
    kernel = make_kernel(builtins=True, settings_=Settings(**folders), config=Config.load(tmp_path / "home"))
    with MountedServer(kernel, monkeypatch) as server:
        yield server, static / "sw.js"


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_page_requests_arrive_as_the_browser_sent_them(served, engine):
    server, worker = served
    command = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/page-requests.mjs"]
    guarded = GuardedCommand([*command, server.url, engine, str(worker)], cwd=ROOT, env=os.environ.copy())
    try:
        returncode = require_browser(wait_browser(guarded, 240))
    finally:
        guarded.stop()
    stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
    check_browser(returncode, (stderr + "\n" + stdout).replace(server.token, "<redacted-session>"))
    assert json.loads(stdout.strip().splitlines()[-1])["pageRequests"] == "verified"
