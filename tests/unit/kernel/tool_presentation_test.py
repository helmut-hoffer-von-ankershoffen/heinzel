"""Presentation adapters retain shell spelling, redaction order and late injection."""

import json
import shlex
from types import SimpleNamespace

import pytest

from heinzel.kernel.session import _chat_tools as chat
from heinzel.services.session import _tool_presentation as presentation

pytestmark = pytest.mark.unit


def test_cli_names_and_shell_escaping():
    path = ("system", "runner", "chat", "confirm-authorized-mcp")
    arguments = {"session": "a'b $(echo hi)", "some_value": ["ü", True], "empty": "", "absent": None}
    expected = ["hz", *path, "--session", arguments["session"], "--some-value", '["ü", true]', "--empty", ""]
    rendered = chat.command_line(SimpleNamespace(path=path), arguments)
    assert shlex.split(rendered) == expected
    assert rendered == presentation.command_words(path, arguments, dumps=json.dumps, quote=shlex.quote)


def test_saved_adapters_keep_public_annotations_and_late_dependencies(monkeypatch):
    command = chat.command_line
    render_result = chat._result_text
    assert command.__module__ == render_result.__module__ == chat.__name__
    assert command.__annotations__["item"] is chat.Exposed
    assert render_result.__annotations__ == {"result": object, "return": str}
    monkeypatch.setattr(chat.shlex, "quote", lambda text: f"<{text}>")
    monkeypatch.setattr(chat.json, "dumps", lambda value, **kwargs: "serialized")
    assert command(SimpleNamespace(path=("system", "config", "set")), {"value": 1}) == (
        "hz system config set --value <serialized>"
    )
    calls = []

    def serialize(value, *, fallback):
        calls.append((value, fallback))
        return value

    monkeypatch.setattr(chat, "to_jsonable_python", serialize)
    monkeypatch.setattr(chat, "redact_emails", lambda text: text.replace("serialized", "safe"))
    monkeypatch.setattr(chat, "RESULT_LIMIT", 3)
    assert render_result(42) == "saf…(cut)"
    assert calls == [(42, str)]


@pytest.mark.parametrize("limit", [0, 4, 20000])
def test_redaction_precedes_limit(monkeypatch, limit):
    value = {"email": "example@example.org", "text": "ü"}
    expected = chat.redact_emails(json.dumps(value, ensure_ascii=False))
    monkeypatch.setattr(chat, "RESULT_LIMIT", limit)
    assert chat._result_text(value) == expected[:limit] + ("…(cut)" if len(expected) > limit else "")


def test_command_serialization_errors_propagate():
    with pytest.raises(TypeError):
        chat.command_line(SimpleNamespace(path=("system", "config", "set")), {"value": object()})


@pytest.mark.parametrize("dependency", ["to_jsonable_python", "redact_emails"])
def test_result_dependency_errors_propagate(monkeypatch, dependency):
    error = ValueError("presentation failed")

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(chat, dependency, fail)
    with pytest.raises(ValueError, match=r"^presentation failed$") as raised:
        chat._result_text({"value": 1})
    assert raised.value is error
