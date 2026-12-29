"""Going back in time in a chat of 5,000 messages, in real browsers (ADR 0234)."""

import json
import os
import sys
from pathlib import Path

import pytest

from heinzel import Config, CurrentUser, Settings
from heinzel.modules.heinzel._session_crud import SessionCrud
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._long_talk import MARKER, long_talk
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.e2e_early
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_any_day_of_a_talk_of_months_is_two_presses_away(make_kernel, tmp_path, monkeypatch, engine):
    known_person(monkeypatch)
    web_build.ensure_built()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    folders = {f"{name}_dir": tmp_path / name for name in ("data", "cache", "state", "log")}
    kernel = make_kernel(builtins=True, settings_=Settings(**folders), config=Config.load(tmp_path))
    crud = kernel.resolve(SessionCrud)
    with kernel.resolve(CurrentUser).local("cli"):
        session = crud.new_chat("chat-long", "Helmi").session_id
        long_talk(crud, session)
        # Another Heinzel's record is damaged: the search of all of them says so and goes on.
        damaged = crud.new_chat("chat-damaged", "Anton").session_id
        control = crud.repository.owner_store("control", lambda _state, _event: {}, "damage").root
        with (control / damaged / "session.jsonl").open("a", encoding="utf-8") as record:
            record.write("{}\n")
    with MountedServer(kernel, monkeypatch) as served:
        command = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/chat-time.mjs"]
        guarded = GuardedCommand([*command, served.url, engine, session, MARKER], cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 400))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(served.token, "<redacted-session>"))
    said = json.loads(stdout.strip().splitlines()[-1])
    assert said["chatTime"] == "verified"
    if where := os.environ.get("HZ_CHAT_TIME_NUMBERS"):
        Path(where, f"{engine}.json").write_text(json.dumps(said, indent=1))
