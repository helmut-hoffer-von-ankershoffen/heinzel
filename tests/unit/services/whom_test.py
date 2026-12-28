"""A message that goes to nobody is seen before a card is made of it (ADR 0197)."""

import pytest

from heinzel.services.session._whom import goes_to_nobody

pytestmark = pytest.mark.unit

TO = {"type": "object", "properties": {"to": {}, "text": {}}, "required": ["to", "text"]}
ANY = {"type": "object", "properties": {"to": {}, "text": {}}}


@pytest.mark.parametrize(
    ("arguments", "schema"),
    [
        ({"to": "", "text": "Hello"}, ANY),
        ({"to": "  ", "text": "Hello"}, ANY),
        ({"to": [], "text": "Hello"}, ANY),
        ({"To": ["", " "], "text": "Hello"}, ANY),
        ({"to": None, "cc": [], "text": "Hello"}, ANY),
        ({"channel": "", "user": "", "text": "Hello"}, {}),
        ({"text": "Hello"}, TO),
        ({"to": "", "subject": "Hi", "text": "Hello", "html": True}, ANY),
        ({"to": "", "message_id": "m1", "text": "Hello"}, TO),
    ],
)
def test_an_empty_recipient_is_nobody(arguments, schema):
    assert goes_to_nobody("send_email", arguments, schema)


@pytest.mark.parametrize(
    ("tool", "arguments", "schema"),
    [
        ("send_email", {"to": "emma@example.com", "text": "Hello"}, TO),
        ("send_email", {"to": ["", "emma@example.com"], "text": "Hello"}, TO),
        ("send_email", {"to": [], "bcc": ["emma@example.com"], "text": "Hello"}, TO),
        ("send_message", {"channel": "", "user": "U1", "text": "Hello"}, {}),
        ("send_message", {"to": [{"name": "Emma"}], "text": "Hello"}, TO),
        ("send_message", {"user_id": 7, "text": "Hello"}, {}),
        ("reply_to_email", {"message_id": "m1", "text": "Hello"}, ANY),
        ("send_email", {"text": "Hello"}, {"required": "to"}),
        ("send_email", {"to": "", "to_email": "emma@example.com", "text": "Hello"}, ANY),
        ("send_message", {"chat_id": 5, "user": "", "text": "Hello"}, {}),
        ("reply_to_email", {"to": "", "message_id": "m1", "text": "Hello"}, ANY),
        ("create_draft", {"to": "", "text": "Hello"}, TO),
        ("delete_page", {"user": ""}, {}),
    ],
)
def test_whoever_is_named_and_whatever_hz_cannot_tell_is_somebody(tool, arguments, schema):
    assert not goes_to_nobody(tool, arguments, schema)
