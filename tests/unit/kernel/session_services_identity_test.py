"""Session extraction retains resident ABI and historical text patchpoints."""

import runpy
import sys
from pathlib import Path
from types import ModuleType
from typing import get_type_hints

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3] / "src/heinzel"
PUBLISHED = "heinzel.kernel.session._chat_services"
CONTRACTS = (
    "CheckInHistoryMessage",
    "CheckInChatContext",
    "CheckInChatContextSource",
    "McpChatSessions",
    "FoundMcpTool",
    "FoundMcpDiagnostic",
    "FoundMcpServers",
)


@pytest.mark.parametrize("complete", [False, True])
def test_resident_contracts_precede_nested_annotations_and_registration(monkeypatch, complete):
    resident = ModuleType(PUBLISHED)
    names = CONTRACTS if complete else ("CheckInHistoryMessage", "McpChatSessions")
    for name in names:
        setattr(resident, name, type(name, (), {"__module__": PUBLISHED}))
    monkeypatch.setitem(sys.modules, PUBLISHED, resident)
    fresh = runpy.run_path(str(ROOT / "services/session/_chat_services.py"))
    for name in names:
        assert fresh[name] is getattr(resident, name)
    # A provider registered before the swap must still be reachable by fresh consumers.
    provider = object()
    registrations = {resident.McpChatSessions: provider}
    assert registrations[fresh["McpChatSessions"]] is provider
    if not complete:
        assert (
            get_type_hints(fresh["CheckInChatContext"], fresh)["history"] == tuple[resident.CheckInHistoryMessage, ...]
        )
        message = resident.CheckInHistoryMessage()
        context = fresh["CheckInChatContext"]("Example", "ready", None, None, None, (message,))
        assert context.history[0] is message


def test_historical_text_constants_are_read_at_call_time(monkeypatch):
    from heinzel.kernel.session import _self_chat as chat

    monkeypatch.setattr(chat, "MAX_SELF_TEXT", 8)
    monkeypatch.setattr(chat, "INERT_AT", "\uff20")
    assert chat.self_text("@here abcdef") == "\uff20here a…"
    monkeypatch.setattr(chat, "INERT_AT", "\ufe6b")
    assert chat.inert_mentions("<@U123> @here") == "\ufe6bU123 \ufe6bhere"
    assert chat.self_context("@here") == "\ufe6bhere"
    assert chat.self_options(("@here",)) == ("\ufe6bhere",)


def test_historical_text_helpers_are_looked_up_for_each_call(monkeypatch):
    from heinzel.kernel.session import _self_chat as chat

    calls = []

    def clean(value):
        calls.append(("clean", value))
        return value.replace("old", "new")

    def inert(value):
        calls.append(("inert", value))
        return value.replace("@here", "\uff20here")

    monkeypatch.setattr(chat, "clean_text", clean)
    monkeypatch.setattr(chat, "inert_mentions", inert)
    assert chat.self_text("old @here") == "new \uff20here"
    assert chat.self_context("old @here") == "new \uff20here"
    assert chat.self_options(("old @here",)) == ("new \uff20here",)
    assert calls == [("clean", "old @here"), ("inert", "new @here")] * 3
