"""How long a new look takes until the last figure has it: by the chat, a card, the editor and Undo, five times each.

A real hz whose AI is scripted: it makes the call a model would make for "make it blue", and hz does all the rest.
"""

import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from heinzel import Config, Notifications, Settings
from heinzel.modules.ai import dummy
from heinzel.testing import scaled
from tests.e2e._person import known_person
from tests.e2e._question import question_in
from tests.e2e.chat_profile_color_test import served, web_build
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE
from tests.e2e.template_scheduled_test import MountedNotices
from tests.integration.chat_test import AUTH, web_client

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
ROSE = {"age": "old", "beard": "long", "hat": "green", "shirt": "rose", "build": "round", "accessories": []}


async def does_as_told(messages, info):
    """Call hz's own tool once: for the colour in "make it blue", or the one that the message names with its words."""
    from pydantic_ai.messages import ModelRequest, ToolReturnPart
    from pydantic_ai.models.function import DeltaToolCall

    asked = question_in(messages)
    called = any(
        isinstance(part, ToolReturnPart) for each in messages if isinstance(each, ModelRequest) for part in each.parts
    )
    colour, wish = re.search(r"^make it (\w+)$", asked), re.search(r"^call (\w+) with (\{.*\})$", asked)
    if (colour or wish) and not called:
        tool = wish[1] if wish else "heinzel_change"
        words = wish[2] if wish else json.dumps({"look": {"hat": colour[1]}})
        name = next(each.name for each in info.function_tools if each.name.endswith(tool))
        yield {0: DeltaToolCall(name=name, json_args=words)}
        return
    answer = json.dumps({"report": "Answered", "summary": "Done."})
    yield {0: DeltaToolCall(name=info.output_tools[0].name, json_args=answer)}


@contextmanager
def helmi(make_kernel, tmp_path, monkeypatch, engine):
    """Helmi in an hz of its own; gives what runs a walk there and hands back its last line."""
    from pydantic_ai.models.function import FunctionModel

    web_build.ensure_built()
    known_person(monkeypatch)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    monkeypatch.setattr(
        dummy.DummyModels,
        "model",
        lambda _self, model_id: FunctionModel(stream_function=does_as_told, model_name=model_id),
    )
    folders = {f"{name}_dir": tmp_path / name for name in ("data", "cache", "state", "log")}
    kernel = make_kernel(builtins=True, settings_=Settings(**folders), config=Config.load(tmp_path))
    kernel.bind(Notifications, MountedNotices())
    made = web_client(kernel, tmp_path).post(
        "/api/heinzel/new-chat", headers=AUTH, json={"request_id": "new", "name": "Helmi", "appearance": ROSE}
    )
    run = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec"]
    install = [*run, "playwright-core", "install", engine]
    subprocess.run(install, cwd=ROOT, capture_output=True, check=True, timeout=scaled(600))
    with served(kernel, monkeypatch) as url:

        def walks(script: str) -> dict:
            walk = subprocess.run(
                [*run, "node", f"e2e/{script}", url, made.json()["session_id"], engine],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=scaled(600),
                check=False,
            )
            token = parse_qs(urlsplit(url).fragment)["token"][0]
            assert walk.returncode == 0, (walk.stderr + "\n" + walk.stdout).replace(token, "<redacted-session>")
            return json.loads(walk.stdout.strip().splitlines()[-1])

        yield walks


on_linux = pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")


@on_linux
@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_last_figure_is_new_within_half_a_second(make_kernel, tmp_path, monkeypatch, engine):
    with helmi(make_kernel, tmp_path, monkeypatch, engine) as walks:
        took = walks("look-times.mjs")
    assert {way: {where: len(times) for where, times in by.items()} for way, by in took.items()} == {
        way: dict.fromkeys(("same window", "second window", "second browser", "chat of another one"), 5)
        for way in ("chat", "card", "editor", "undo")
    }


@on_linux
@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_everything_else_about_a_heinzel_is_new_in_every_window_too(make_kernel, tmp_path, monkeypatch, engine):
    """Its name, role, jobs, checklist, topics, tags, skills, mood and AI; a press right after an answer; its end."""
    with helmi(make_kernel, tmp_path, monkeypatch, engine) as walks:
        took = walks("every-aspect.mjs")
    assert {"name", "role", "job", "checklist", "topic", "tags", "mood", "level", "skill", "deleted"} <= took.keys()
