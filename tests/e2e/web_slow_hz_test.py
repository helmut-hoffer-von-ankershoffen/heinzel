"""A chat while hz is slow, in a real browser: from the press on it shows the person's words and a sign of life, never
an empty conversation, and the moment the answer is there one can go on (the owner's report of 25 December)."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from heinzel import Config, CurrentUser, Settings
from heinzel.modules.ai import dummy
from heinzel.modules.heinzel._session_crud import SessionCrud
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person
from tests.e2e._question import question_in
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
SIZES = ("1280x844", "820x1180", "390x844")


async def in_pieces(messages, info):
    """Answer with the question, a few letters at a time, so that somebody can type meanwhile."""
    from pydantic_ai.models.function import DeltaToolCall

    question = question_in(messages)
    answer = json.dumps({"report": "Answered", "summary": f"You asked: {question} Here is my answer, word by word."})
    for start in range(0, len(answer), 12):
        name = info.output_tools[0].name if start == 0 else None
        yield {0: DeltaToolCall(name=name, json_args=answer[start : start + 12])}
        await asyncio.sleep(0.03)


@pytest.fixture
def walk(make_kernel, tmp_path, monkeypatch):
    """Run one driver of `web/e2e` against a real hz whose model answers `in_pieces`; its last line, read."""

    def run(driver, engine, names, arguments):
        from pydantic_ai.models.function import FunctionModel

        known_person(monkeypatch)
        web_build.ensure_built()
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
        monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
        monkeypatch.setattr(
            dummy.DummyModels,
            "model",
            lambda _self, model_id: FunctionModel(stream_function=in_pieces, model_name=model_id),
        )
        folders = {f"{name}_dir": tmp_path / name for name in ("data", "cache", "state", "log")}
        kernel = make_kernel(builtins=True, settings_=Settings(**folders), config=Config.load(tmp_path))
        crud = kernel.resolve(SessionCrud)
        with kernel.resolve(CurrentUser).local("cli"):
            chats = [crud.new_chat(f"chat-{name}", "Pip").session_id for name in names]
        with MountedServer(kernel, monkeypatch) as served:
            command = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", f"e2e/{driver}"]
            guarded = GuardedCommand([*command, served.url, engine, *arguments(chats)], cwd=ROOT, env=os.environ.copy())
            try:
                returncode = require_browser(wait_browser(guarded, 240))
            finally:
                guarded.stop()
            stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
            check_browser(returncode, (stderr + "\n" + stdout).replace(served.token, "<redacted-session>"))
        return json.loads(stdout.strip().splitlines()[-1])

    return run


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
on_linux = pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")


@on_linux
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_slow_hz_never_shows_an_empty_chat_nor_holds_the_field(walk, engine):
    def pairs(chats):
        return [f"{size}={chat}" for size, chat in zip(SIZES, chats, strict=True)]

    assert walk("slow-hz.mjs", engine, SIZES, pairs)["slowHz"] == "verified"


@on_linux
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_two_windows_and_a_phone_that_send_at_once_all_get_an_answer(walk, engine):
    told = walk("two-windows.mjs", engine, ["both"], list)
    assert told["twoWindows"] == "verified"
