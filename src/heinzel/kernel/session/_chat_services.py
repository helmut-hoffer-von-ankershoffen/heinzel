"""Compatibility names for session chat service contracts."""

from typing import TYPE_CHECKING

from heinzel.kernel import _chat_services as _flat
from heinzel.kernel._chat_services import (
    CheckInChatContext,
    CheckInChatContextSource,
    CheckInHistoryMessage,
    McpChatSessions,
)
from heinzel.services.session._found_contracts import found_contracts

if TYPE_CHECKING:
    from heinzel.kernel._chat_services import FOUND_MODULE, FoundMcpDiagnostic, FoundMcpServers, FoundMcpTool
else:
    _found = found_contracts(_flat)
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
