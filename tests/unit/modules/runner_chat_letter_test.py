"""What a card shows of a text that would go to somebody, whatever tool sends it (ADR 0197)."""

from types import SimpleNamespace

import pytest

from heinzel.modules.system.runner.chat._letter import but_for_its_text, letter_of, with_text

pytestmark = pytest.mark.unit


def action(operation: str, **arguments) -> SimpleNamespace:
    return SimpleNamespace(module="mcp:1", operation=operation, arguments=arguments, cleared=None)


@pytest.mark.parametrize(
    ("operation", "arguments", "whom", "subject", "text"),
    [
        ("send_message", {"channel": "#general", "text": "Hi"}, ["#general"], "", "Hi"),
        ("slack_send_message", {"channel_id": "C1", "message": "Hi", "thread": "9"}, ["C1"], "", "Hi"),
        ("sendMail", {"to": ["a@b.c", "d@e.f"], "Subject": "S", "body": "Hi"}, ["a@b.c", "d@e.f"], "S", "Hi"),
        ("publish_post", {"channel": "news", "title": "T", "content": "Hi"}, ["news"], "T", "Hi"),
    ],
)
def test_a_text_is_told_from_what_it_goes_with(operation, arguments, whom, subject, text):
    letter = letter_of(action(operation, **arguments), [])
    assert (letter.whom, letter.subject, letter.text) == (whom, subject, text)


@pytest.mark.parametrize(
    ("operation", "arguments"),
    [
        ("create_issue", {"to": "a", "text": "Hi"}),
        ("send_message", {"text": "Hi"}),
        ("send_message", {"to": "a"}),
        ("send_message", {"to": "a", "text": "  "}),
        ("send_message", {"to": {"id": 1}, "text": "Hi"}),
        ("send_message", {"to": ["a", {"id": 1}], "text": "Hi"}),
        ("send_message", {"to": "a", "text": ["Hi"]}),
    ],
)
def test_what_hz_can_not_tell_stays_a_plain_card(operation, arguments):
    assert letter_of(action(operation, **arguments), []) is None
    assert but_for_its_text(action(operation, **arguments)) == ""


def test_the_same_letter_is_the_same_but_for_its_text():
    first = action("send_message", to="a", text="Hi", cc="b")
    assert but_for_its_text(first) == but_for_its_text(action("send_message", to="a", text="Ho", cc="b"))
    assert but_for_its_text(first) != but_for_its_text(action("send_message", to="a", text="Hi", cc="c"))
    assert with_text(first, "Ho") == {"to": "a", "text": "Ho", "cc": "b"}


def test_what_nobody_sees_is_written_out():
    letter = letter_of(action("send_message", to="a\u202e", text="Hi\u200b"), [])
    assert "202E" in letter.whom[0]
    assert "200B" in letter.text
