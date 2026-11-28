"""Compatibility names for session chat service contracts."""

from types import ModuleType
from typing import TYPE_CHECKING

from heinzel.kernel import _chat_services as _flat
from heinzel.kernel._chat_services import (
    CheckInChatContext,
    CheckInChatContextSource,
    CheckInHistoryMessage,
    McpChatSessions,
)


def _found_contracts() -> ModuleType:
    """Supply newer contracts when an older process holds just the original four."""
    if hasattr(_flat, "FoundMcpServers"):
        return _flat
    from heinzel.services.session import _chat_services  # noqa: PLC0415 - post-upgrade definitions on .14/.15

    return _chat_services


if TYPE_CHECKING:
    from heinzel.kernel._chat_services import FOUND_MODULE, FoundMcpDiagnostic, FoundMcpServers, FoundMcpTool
else:
    _found = _found_contracts()
    FOUND_MODULE = _found.FOUND_MODULE
    FoundMcpDiagnostic = _found.FoundMcpDiagnostic
    FoundMcpServers = _found.FoundMcpServers
    FoundMcpTool = _found.FoundMcpTool

__all__ = [
    "FOUND_MODULE",
    "CheckInChatContext",
    "CheckInChatContextSource",
    "CheckInHistoryMessage",
    "FoundMcpDiagnostic",
    "FoundMcpServers",
    "FoundMcpTool",
    "McpChatSessions",
]
