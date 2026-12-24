"""A chat turn of thirty steps in a real browser: it finishes, shows what it does, and a Stop ends another one at once.

The model is scripted and runs inside the served hz, as a plugin's model does. `HZ_LONG_TURN_STEP` sets the seconds each
step takes: 0.05 here, and several for a turn that lasts minutes (`HZ_LONG_TURN_STEP=6`).
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

from heinzel import Config, Module, Settings
from heinzel.modules.ai import dummy
from heinzel.testing import scaled
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
STEPS = 30
STEP_SECONDS = float(os.environ.get("HZ_LONG_TURN_STEP", "0.05"))
LETTER = "Dear Mira, the garden gate is painted and the apples are in. Yours, Emil. "


def _until_seen(gate: str) -> None:
    """Hold the turn until the browser has looked, however slow it is; it says so with a file."""
    seen = Path(os.environ["HZ_LONG_TURN_GATES"]) / gate
    deadline = time.monotonic() + scaled(60)
    while not seen.exists() and time.monotonic() < deadline:
        time.sleep(0.02)  # unscaled: the pause between two looks
    seen.unlink(missing_ok=True)


async def _scripted(messages, info):
    """Read thirty letters, one a step; think for ever when asked to; else answer at once."""
    from pydantic_ai.messages import ModelRequest, ToolReturnPart, UserPromptPart
    from pydantic_ai.models.function import DeltaToolCall

    parts = [part for message in messages if isinstance(message, ModelRequest) for part in message.parts]
    asked = json.loads(next(part.content for part in parts if isinstance(part, UserPromptPart)))[-1]["text"]
    done = sum(isinstance(part, ToolReturnPart) for part in parts)
    away = "away" in asked
    if "letters" in asked and done < (12 if away else STEPS) and info.function_tools:
        last = done == STEPS - 1
        await asyncio.sleep(STEP_SECONDS)
        if away and done == 5:
            await asyncio.to_thread(_until_seen, "away")
        name = "mcp__hz__letters_waiting" if last else "mcp__hz__letters_read"
        yield {0: DeltaToolCall(name=name, json_args=json.dumps({} if last else {"number": done + 1}))}
        return
    text = "All thirty letters are read. Two of them wait for an answer." if "letters" in asked else "I am here."
    if away:
        text = "The letters are read again."
    if "poem" in asked:
        text = "The gate stands open, the apples are in,\n\n"
    answer = json.dumps({"report": "Answered", "summary": text})
    name = info.output_tools[0].name
    if "poem" in asked:
        yield {0: DeltaToolCall(name=name, json_args=answer[:-2])}
        await asyncio.Event().wait()  # it never finds its second verse: only a Stop ends it
    yield {0: DeltaToolCall(name=name, json_args=answer)}


@pytest.fixture
def letters():
    module = Module("letters", "The letters on Mira's desk.")

    @module.operation(audience="everyday")
    def read(number: int) -> str:
        """Read a letter.

        Args:
            number: Which letter.
        """
        return f"Letter {number}. {LETTER * 20}"

    @module.operation(audience="everyday")
    def waiting() -> str:
        """Look up which of the letters on Mira's desk still wait for an answer."""
        _until_seen("long-title")  # its long title is what the line shows meanwhile
        return "Letters 4 and 17."

    return module


@pytest.fixture
def served(make_kernel, tmp_path, monkeypatch, letters):
    """A real `hz ui` with a home of its own, whose AI access is the scripted model."""
    from pydantic_ai.models.function import FunctionModel

    known_person(monkeypatch)
    web_build.ensure_built()
    for name, folder in {
        "HOME": "home",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "xdg-data",
        "XDG_STATE_HOME": "xdg-state",
        "XDG_CACHE_HOME": "xdg-cache",
    }.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    monkeypatch.setenv("HZ_LONG_TURN_GATES", str(tmp_path / "gates"))
    (tmp_path / "gates").mkdir()
    monkeypatch.setattr(
        dummy.DummyModels,
        "model",
        lambda _self, model_id: FunctionModel(stream_function=_scripted, model_name=model_id),
    )
    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )
    kernel = make_kernel(builtins=True, settings_=settings, config=Config.load(tmp_path / "home"), letters=letters)
    with MountedServer(kernel, monkeypatch) as server:
        yield server


@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_turn_of_thirty_steps_finishes_and_another_one_stops_at_once(served, engine):
    command = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/long-turn.mjs"]
    guarded = GuardedCommand([*command, served.url, engine], cwd=ROOT, env=os.environ.copy())
    try:
        returncode = require_browser(wait_browser(guarded, 240 + 40 * STEP_SECONDS * 2))
    finally:
        guarded.stop()
    stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
    check_browser(returncode, (stderr + "\n" + stdout).replace(served.token, "<redacted-session>"))
    assert json.loads(stdout.strip().splitlines()[-1])["longTurn"] == "verified"
