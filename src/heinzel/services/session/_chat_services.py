"""Public service contracts for heads that bridge runner chats to other Heinzel modules."""

import sys
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, cast


def _published[T](contract: type[T]) -> type[T]:
    """Adopt resident contracts before binding dependent annotations or DI keys."""
    contract.__module__ = "heinzel.kernel.session._chat_services"
    resident = sys.modules.get(contract.__module__)
    if resident is None or "CheckInHistoryMessage" not in vars(resident):
        # The pre-.54 kernel exposed these contracts directly from its flat namespace.
        resident = sys.modules.get("heinzel.kernel._chat_services")
    if resident is None:
        return contract
    return cast("type[T]", vars(resident).get(contract.__name__, contract))


@_published
@dataclass(frozen=True)
class CheckInHistoryMessage:
    """One bounded, already-authorized message from a durable personal conversation."""

    role: str
    text: str


@_published
@dataclass(frozen=True)
class CheckInChatContext:
    """The durable-session projection a runner chat may use to describe its check-in context."""

    name: str
    state: str
    schedule_status: str | None
    cron: str | None
    timezone: str | None
    history: tuple[CheckInHistoryMessage, ...]


@_published
class CheckInChatContextSource:
    """Provides only the owning user's current personal-session context and bounded conversation history."""

    def get(self, session_id: str) -> CheckInChatContext:
        """Read one durable session using the current authenticated owner."""
        raise NotImplementedError


@_published
class McpChatSessions:
    """The narrow chat-session checks needed by the MCP head; no conversation contents are exposed."""

    def require(self, session_id: str) -> None:
        """Raise when the local chat session is missing or invalid."""
        raise NotImplementedError

    def is_check_in(self, session_id: str) -> bool:
        """Whether the existing session is scoped to a personal check-in."""
        raise NotImplementedError

    def turn_running(self, session_id: str) -> bool:
        """Whether some process holds the existing session right now: a turn is being answered, or an action run.

        The process with the desktop's browser asks this before it runs another process's call as that session
        (ADR 0162): a session nobody is working in has no agent that could be calling.
        """
        raise NotImplementedError

    def heinzel_actions(self, durable_session: str) -> str:
        """The chat that holds what a Heinzel's own turn proposes, bound to its owner; made on first use (ADR 0162).

        A Heinzel's chat (`hz-…`) is not a runner chat; its turn's tools propose into this one, and the person
        confirms there with the chat's card. A full one is followed by a new one.

        Raises:
            HeinzelError: If no owner is signed in.
        """
        raise NotImplementedError

    def heinzel_of(self, session_id: str) -> str | None:
        """The Heinzel's chat an existing actions chat belongs to; None for any other chat, and without a provider."""
        del session_id
        return None

    def answering(self, session_id: str) -> AbstractContextManager[None]:
        """Hold the existing session while a Heinzel's turn runs elsewhere, so `turn_running` says yes meanwhile.

        Raises:
            HeinzelError: If another process holds it.
        """
        raise NotImplementedError


FOUND_MODULE = "mcp:"
"""How a proposed call of a found MCP server's tool names its source in `ProposedCall.module`: `mcp:<server id>`.

No module's qualified name holds a colon, so a confirmation can never mistake it for one of hz's operations.
"""


@_published
@dataclass(frozen=True)
class FoundMcpTool:
    """One tool of a found MCP server that is switched on (ADR 0146, 0162), as its server lists it.

    `description` and `schema` are the server's own words: untrusted, like a web page.
    """

    server: str
    """The server's id, as `hz system claude list --json` shows it; what a confirmation calls it by."""
    namespace: str
    """The server's name in tool names, `mcp__<namespace>__<tool>`; unique among the turn's sources."""
    name: str
    """The tool's name on its server."""
    title: str
    """The tool's name as the agent calls it: `mcp__<namespace>__<tool>`."""
    description: str
    schema: dict[str, Any]
    read_only: bool
    """Whether the server marks the tool read-only (`readOnlyHint`); any other or unknown tool is proposed."""


@_published
@dataclass(frozen=True)
class FoundMcpDiagnostic:
    """Passive, owner-private metadata; an unknown tool count is not zero."""

    namespace: str
    scope: str
    running: bool
    known_tool_count: int | None
    enabled: bool
    available: bool | None


@_published
class FoundMcpServers:
    """hz as the MCP client of every found MCP server that is switched on; a module provides it (ADR 0162).

    A base class rather than a protocol, so the kernel injects it by type like any other service.
    """

    def tools(self) -> list[FoundMcpTool]:
        """The tools of every usable switched-on server; a server is started the first time its tools are needed."""
        raise NotImplementedError

    def names(self) -> list[str]:
        """Enabled server namespaces; implementations may list them without opening connections."""
        return sorted({tool.namespace for tool in self.tools()})

    def diagnostics(self) -> list[FoundMcpDiagnostic] | None:
        """Passive server metadata, or None when the provider cannot inspect it without connecting."""
        return None

    def tools_for(self, namespace: str) -> list[FoundMcpTool]:
        """The tools of one enabled server; implementations may avoid opening the others."""
        return [tool for tool in self.tools() if tool.namespace == namespace]

    def call(self, server: str, tool: str, arguments: dict[str, Any]) -> str:
        """Call `tool` of the server `server` and return its text, which is untrusted data.

        Raises:
            HeinzelError: If the server is off, not usable, fails, times out or the tool reports an error.
        """
        raise NotImplementedError
