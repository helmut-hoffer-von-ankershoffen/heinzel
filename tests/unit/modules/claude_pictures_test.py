"""What hz sends to Claude Code when a message has pictures: each right behind the text that names it (ADR 0214)."""

import asyncio
import base64
import json

import pytest
from pydantic_ai.messages import (
    AudioUrl,
    BinaryContent,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)

from heinzel import HeinzelError
from heinzel.services.core import _claude_wire
from heinzel.services.core._claude_pictures import with_pictures
from tests.unit.modules.claude_subscription_model_test import (
    FixtureVerifier,
    _answering,
    admission,
    fake_cli,
    fixture_model,
    parameters,
)

pytestmark = pytest.mark.unit


ONE, TWO = BinaryContent(b"one", media_type="image/jpeg"), BinaryContent(b"two", media_type="image/png")


def request(tmp_path, *messages):
    """The blocks of the one line that is sent for these messages."""
    policy, sent = admission(), []
    answering = _answering({"kind": "text", "text": "A garden."})

    def execute(command, *, input=None, **more):  # noqa: A002 - the runner's keyword
        if input:
            sent.append(input)
        return answering(command, input=input, **more)

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=execute)
    asyncio.run(model.request(list(messages), None, parameters()))
    return json.loads(sent[-1])["message"]["content"]


def shown(block):
    """A block as its text, or as what the picture in it is."""
    if block["type"] == "text":
        return block["text"]
    assert block["source"]["type"] == "base64"
    return block["source"]["media_type"], base64.b64decode(block["source"]["data"])


def test_a_picture_follows_the_message_that_names_it(tmp_path):
    blocks = request(
        tmp_path,
        ModelRequest(parts=[UserPromptPart(content=["What is this?", "f-1:", ONE, "f-2:", TWO])]),
        ModelResponse(parts=[TextPart(content="Two gardens.")]),
        ModelRequest(parts=[UserPromptPart(content="And now?")]),
    )
    first, one, two, answer, last = map(shown, blocks)
    assert (one, two) == (("image/jpeg", b"one"), ("image/png", b"two"))
    said = json.loads(first)["message"]
    assert said.index("f-1:") < said.index("[picture 1") < said.index("f-2:") < said.index("[picture 2")
    assert json.loads(answer) == {"you": "Two gardens."}
    assert json.loads(last) == {"message": "And now?"}


def test_what_is_no_picture_is_not_sent(tmp_path):
    with pytest.raises(HeinzelError):
        request(tmp_path, ModelRequest(parts=[UserPromptPart(content=["Hear", AudioUrl("https://a.example/a.mp3")])]))


def test_a_long_beginning_in_front_moves_no_picture():
    _, line = _claude_wire.sent("x" * (_claude_wire.MAX_ARGUMENT + 1), ["first", "second"])
    content = json.loads(with_pictures(line, 2, {1: [("image/jpeg", b"one")]}))["message"]["content"]
    assert [block["type"] for block in content] == ["text", "text", "text", "image"]


def test_a_message_without_pictures_is_the_same_line_as_ever():
    _, line = _claude_wire.sent("Be kind.", ["first"])
    assert with_pictures(line, 1, {}) is line
