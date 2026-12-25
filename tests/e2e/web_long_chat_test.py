"""A chat of more than 25 questions in a real browser: it opens at its end, and a new answer stays (bead ndecy)."""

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
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build
from tests.unit.modules.message_page_test import asked

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


async def _echo(messages, info):
    """Answer at once with the question, so that the browser knows whose answer it sees."""
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models.function import DeltaToolCall

    parts = [part for message in messages if isinstance(message, ModelRequest) for part in message.parts]
    question = json.loads(next(part.content for part in parts if isinstance(part, UserPromptPart)))[-1]["text"]
    answer = json.dumps({"report": "Answered", "summary": f"You asked: {question}"})
    yield {0: DeltaToolCall(name=info.output_tools[0].name, json_args=answer)}


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_long_chat_opens_at_its_end_and_keeps_a_new_answer(make_kernel, tmp_path, monkeypatch, engine):
    from pydantic_ai.models.function import FunctionModel

    known_person(monkeypatch)
    web_build.ensure_built()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    monkeypatch.setattr(
        dummy.DummyModels, "model", lambda _self, model_id: FunctionModel(stream_function=_echo, model_name=model_id)
    )
    folders = {f"{name}_dir": tmp_path / name for name in ("data", "cache", "state", "log")}
    kernel = make_kernel(builtins=True, settings_=Settings(**folders), config=Config.load(tmp_path))
    crud = kernel.resolve(SessionCrud)
    with kernel.resolve(CurrentUser).local("cli"):
        chats = [crud.new_chat(f"chat-{turns}", f"Chat {turns}").session_id for turns in (25, 60)]
        for session, turns in zip(chats, (25, 60), strict=True):
            asked(crud, session, range(turns))
    with MountedServer(kernel, monkeypatch) as served:
        command = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/long-chat.mjs"]
        guarded = GuardedCommand([*command, served.url, engine, *chats], cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 240))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(served.token, "<redacted-session>"))
    assert json.loads(stdout.strip().splitlines()[-1])["longChat"] == "verified"
