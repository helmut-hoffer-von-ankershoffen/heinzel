"""The declarative half of a chat turn's tool policy: its limits, names and error (ADR 0045, 0162).

The policy itself (`ChatTool`, `FoundTool`, the selection) runs in `heinzel.services.session._chat_policy`, the write
budget and the audit line in `heinzel.services.session._chat_writes`. `heinzel.kernel.session._chat_tools` stays the
published path of all three: `ChatToolError` keeps it as its `__module__`, so a pickle or a resident process names one
class.
"""

from typing import Final, Literal

from heinzel.spec._errors import HeinzelError

_PUBLISHED_MODULE = "heinzel.kernel.session._chat_tools"

RESULT_LIMIT = 20000
"""Characters of a tool result an agent in a chat gets; the rest is cut, so one call can't fill its context."""
SERVER = "hz"
"""hz's name among a turn's tool sources: its tools are `mcp__hz__<tool>` on both paths, as the chat's rules say."""
HEAD = "mcp"
"""The exposure a chat's tools follow: the MCP head's own, so what a UI hides from beginners is still a tool."""
CONFIRM_AUTHORIZED = ("system.runner.chat", "confirm-authorized-mcp")
ARGUMENT_LIMIT = 64 * 1024
"""Characters of JSON a call of a found server's tool may carry: what goes out to another program is bounded."""
AUTHENTICATION: Final = "mcp-stdio"
"""The identity a chat's reads run with, in the stdio child and in-process alike: the trusted local installation."""

Kind = Literal["operation", "confirm-authorized"]


class ChatToolError(HeinzelError):
    """A chat tool call that failed or was refused; its message is safe to show the agent (no email addresses)."""

    __module__ = _PUBLISHED_MODULE


__all__ = [
    "ARGUMENT_LIMIT",
    "AUTHENTICATION",
    "CONFIRM_AUTHORIZED",
    "HEAD",
    "RESULT_LIMIT",
    "SERVER",
    "ChatToolError",
    "Kind",
]
