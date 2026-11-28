"""Which heads an operation reaches, its CLI words, and the tools the stdio MCP server serves.

The rules a head applies to an operation's own declaration; they need no kernel type. `heinzel.kernel._exposure`
stays the published path: every class and function keeps it as its `__module__` and is re-exported there, and a module
loaded fresh beneath a process that held the published module serves that resident namespace.
"""

from dataclasses import dataclass
from typing import Any

from heinzel.spec._published import publish_namespace as _publish_namespace

MCP_STDIO = "mcp-stdio"
"""An operation's `heads` entry for MCP over stdio only: the client started the server as you, while streamable HTTP
MCP (head `mcp-http`) has no authentication, so whatever can reach its port could call it (ADR 0047)."""
MCP_HTTP = "mcp-http"
API_PRIVATE = "api-private"


def restricts(heads: frozenset[str] | None, head: str) -> bool:
    """Whether `heads` leaves `head` out. `mcp` in `heads` covers both MCP transports, `mcp-stdio` only stdio."""
    if heads is None or head in heads:
        return False
    if head == API_PRIVATE:
        return "api" not in heads
    if head == MCP_HTTP:
        return "mcp" not in heads
    if head == "mcp":
        return MCP_STDIO not in heads
    return True


_CHAT_PATH = ("system", "runner", "chat")


def command_words(path: tuple[str, ...]) -> tuple[str, ...]:
    """The words of an operation's CLI command, `hz chat ...` for the chat's (mounted at the top level only)."""
    return ("chat", *path[len(_CHAT_PATH) :]) if path[: len(_CHAT_PATH)] == _CHAT_PATH else path


@dataclass(frozen=True, slots=True)
class ServedTool:
    """A tool as an MCP client sees it."""

    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool


class ServedTools:
    """The tools the stdio MCP server lists. A head binds it; modules read it without importing a head."""

    def tools(self) -> dict[str, ServedTool]:
        """The served tools by name, aliases included, in the order the server lists them.

        Raises:
            NotImplementedError: Always; the head's subclass answers.
        """
        raise NotImplementedError


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._exposure")
