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
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
SIZES = ("1280x844", "820x1180", "390x844")


async def in_pieces(messages, info):
    """Answer with the question, a few letters at a time, so that somebody can type meanwhile."""
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models.function import DeltaToolCall

    parts = [part for message in messages if isinstance(message, ModelRequest) for part in message.parts]
    question = json.loads(next(part.content for part in parts if isinstance(part, UserPromptPart)))[-1]["text"]
    answer = json.dumps({"report": "Answered", "summary": f"You asked: {question} Here is my answer, word by word."})
    for start in range(0, len(answer), 12):
        name = info.output_tools[0].name if start == 0 else None
        yield {0: DeltaToolCall(name=name, json_args=answer[start : start + 12])}
        await asyncio.sleep(0.03)


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_slow_hz_never_shows_an_empty_chat_nor_holds_the_field(make_kernel, tmp_path, monkeypatch, engine):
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
        chats = [crud.new_chat(f"chat-{size}", "Pip").session_id for size in SIZES]
    with MountedServer(kernel, monkeypatch) as served:
        command = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/slow-hz.mjs"]
        pairs = [f"{size}={chat}" for size, chat in zip(SIZES, chats, strict=True)]
        guarded = GuardedCommand([*command, served.url, engine, *pairs], cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 240))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(served.token, "<redacted-session>"))
    assert json.loads(stdout.strip().splitlines()[-1])["slowHz"] == "verified"
