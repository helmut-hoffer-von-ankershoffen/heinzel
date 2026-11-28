"""ADR 0159 Head A review probe R1: the chat the web Conversation and `hz chat send` use, with a plugin's models chosen.

Desired: with ai_access = a plugin's `ai-models` option, `hz chat send` (POST /system/runner/chat/send, the web
Conversation with its ModelPicker) runs on the plugin's model, or refuses clearly; it never hands the plugin's model
id to whatever agent runner happens to be bound.
"""

import sys
from pathlib import Path

import pytest

from heinzel import Config
from heinzel.testing.heads import operate
from tests.integration.chat_test import Script, fake_runner_module

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures/ai_models"))
from heinzel_models_demo import module as demo

pytestmark = pytest.mark.integration


def test_probe_r1_runner_chat_with_plugin_models_selected(make_kernel):
    script, ran = Script(calls=[]), []
    config = Config(files=(), data={"capabilities": {"agent_runner": "fake"}})
    kernel = make_kernel(builtins=True, fakeagent=fake_runner_module(script, ran), models_demo=demo, config=config)
    script.kernel = kernel
    used = operate("cli", kernel, "ai.access.use", name="demo-models")
    assert used.status == 0, used.detail
    # bind the fake runner in the profile's files, as a person whose chat ran on another runner before
    bound = operate("cli", kernel, "system.config.set", key="capabilities.agent_runner", value="fake")
    assert bound.status == 0, bound.detail
    kernel = make_kernel(
        builtins=True, fakeagent=fake_runner_module(script, ran), models_demo=demo, config=Config.load()
    )
    script.kernel = kernel
    opened = operate("cli", kernel, "system.runner.chat.open")
    assert isinstance(opened.payload, dict), opened.detail
    sent = operate(
        "cli", kernel, "system.runner.chat.send", session=opened.payload["id"], message="hi", model="demo-deep"
    )
    assert "brings its own models" in sent.detail
    assert script.choices == [], (
        f"the bound agent runner ran with the plugin's model id: {script.choices}; prompts went to it, not the plugin"
    )
