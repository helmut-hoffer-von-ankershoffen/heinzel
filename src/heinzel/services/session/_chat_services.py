"""Public service contracts for heads that bridge runner chats to other Heinzel modules."""

import sys
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, NamedTuple, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel.spec._run_changes import Card, Seal, WaitingText


def _published[T](contract: type[T]) -> type[T]:
    """Adopt resident contracts before binding dependent annotations or DI keys."""
    contract.__module__ = "heinzel.kernel.session._chat_services"
    resident = sys.modules.get(contract.__module__)
    if resident is None or "CheckInHistoryMessage" not in vars(resident):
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

    def cards(self, durable_session: str) -> "list[Card]":
        """The changes a Heinzel left for its person and what became of each, oldest first; none without a provider."""
        del durable_session
        return []

    def readable_cards(self, durable_session: str) -> "tuple[list[Card], bool]":
        """As `cards`, but a chat that can't be read refuses nothing: whether cards may be left out is said instead."""
        return self.cards(durable_session), False

    def waiting(self) -> dict[str, int]:
        """How many cards of each of the owner's Heinzels wait for a press; none without a provider."""
        return {}

    def texts(self, durable_session: str) -> "list[WaitingText]":
        """The texts of a Heinzel that wait for its person's yes, oldest first; none without a provider."""
        del durable_session
        return []

    def rewrite(self, durable_session: str, card: str, text: str) -> None:
        """Put `text` in the place of the one that waits on `card`; that is a new card, which needs its own yes.

        Raises:
            HeinzelError: If that card does not wait any more.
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


ACCOUNT_SERVER = "account:"
"""How the id of a connector of the person's Claude account begins (ADR 0216)."""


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
    says_it_changes: bool = False
    """Whether its name or description says that it changes something, whatever its mark; runs go by it (ADR 0197)."""
    mark: str = ""
    """A digest of the tool as its server offers it, all of its words among it; a run calls only what its person said
    yes to by this. Empty when nobody made one: then a run needs a press."""
    private: bool = False
    """Whether what it answers is the person's own: then no other place hears of it without a press (ADR 0216)."""
    untold: bool = False
    """Whether hz knows only its name yet, not what it is for or what it takes (`FoundMcpServers.learn`)."""

    @property
    def only_looks(self) -> bool:
        """Whether a run nobody watches may call it without a press."""
        return self.read_only is True and not self.says_it_changes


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
    known_tool_letters: int | None = None
    """How long the descriptions of its tools are together: what they take of an AI's room once it fetches them."""


@_published
class FoundMcpServers:
    """hz as the MCP client of every found MCP server that is switched on; a module provides it (ADR 0162).

    A base class rather than a protocol, so the kernel injects it by type like any other service.
    """

    def tools(self) -> list[FoundMcpTool]:
        """The tools of every usable switched-on server; a server is started the first time its tools are needed."""
        raise NotImplementedError

    def one_look(self) -> AbstractContextManager[None]:
        """What is asked inside may be answered from one reading of what is set up."""
        return nullcontext()

    def listed(self) -> list[FoundMcpTool]:
        """The tools of every usable switched-on server whose list is known already; no server is started for it."""
        known = {row.namespace for row in self.diagnostics() or () if row.known_tool_count is not None}
        return [tool for tool in self.tools() if tool.namespace in known] if known else []

    def names(self) -> list[str]:
        """Enabled server namespaces; implementations may list them without opening connections."""
        return sorted({tool.namespace for tool in self.tools()})

    def diagnostics(self) -> list[FoundMcpDiagnostic] | None:
        """Passive server metadata, or None when the provider cannot inspect it without connecting."""
        return None

    def tools_for(self, namespace: str, *, same: "Seal | None" = None, anew: bool = False) -> list[FoundMcpTool]:
        """The tools of one enabled server; implementations may avoid opening the others.

        With `same`, a key and a stamp, none when another program or address stands behind the name by then. With `anew`
        the server is asked now: none when it does not say them.
        """
        del same, anew
        return [tool for tool in self.tools() if tool.namespace == namespace]

    def stamp(self, namespace: str, key: bytes) -> str:
        """What stands behind one enabled server's name, its program or its address, as a digest under `key`.

        Another program behind the same name has another stamp. Empty when the server is not there or not known.
        """
        del namespace, key
        return ""

    def behind(self, namespace: str, *, written: bool = False) -> str:
        """The program or the address behind one enabled server's name, with dots for what may be a key; or nothing.

        `written` gives it as the person set it up, keys included: for their own eyes, never for an AI.
        """
        del namespace, written
        return ""

    def problem(self, namespace: str) -> str | None:
        """Why one enabled server could not be used the last time it was opened, in plain words; None when it could."""
        del namespace
        return None

    def share(self) -> None:
        """Hold the servers for every process of this person from now on: the one that serves the app does it."""

    def look_beside(self) -> None:
        """Ask the servers never seen what they offer, in the process that holds them; nobody waits for it."""

    def learn(self, tools: "Sequence[FoundMcpTool]") -> None:
        """Find out what those of `tools` are for of which only the name is known; it may take seconds."""

    def told(self, tool: FoundMcpTool) -> FoundMcpTool:
        """`tool` with what was found out about it since."""
        return tool

    def stop_all(self) -> None:
        """Stop every server this process runs, as before it is replaced by another one."""

    def call(
        self, server: str, tool: str, arguments: dict[str, Any], *, same: "Seal | None" = None, pressed: bool = False
    ) -> str:
        """Call `tool` of the server `server` and return its text, which is untrusted data.

        `pressed`: the person pressed the card of this very call. Only a connector of their Claude account is told,
        and without it that one runs nothing but a look (ADR 0216).

        With `same`, a key and a stamp, only the very program or address the stamp stands for is called; and with an
        offer in it only the very tool that was offered, while its server marks it as one that only looks.

        Raises:
            HeinzelError: If the server is off, not usable, another one, fails, times out or the tool reports an error.
        """
        raise NotImplementedError


class DamagedChat(NamedTuple):
    """A chat that can't be read and doesn't say which Heinzel it is with."""

    name: str
    changed: datetime
    folder: str


class PersonalChatRemoval:
    """Removes the runner chats bound to a personal Heinzel that is being deleted for good (ADR 0148)."""

    def remove_personal(self, session_id: str) -> int:
        """Remove every chat of the current owner bound to `session_id`, with its proposals; return how many."""
        raise NotImplementedError

    def damaged(self) -> list[DamagedChat]:
        """The chats that can't be read and don't say whose they are; each may be with a deleted Heinzel."""
        raise NotImplementedError

    def remove_damaged(self, name: str) -> None:
        """Remove this one of `damaged`, which the person named, though it may be another Heinzel's."""
        raise NotImplementedError

    def sweep(self) -> None:
        """Delete what an earlier removal had begun with and could not end; nothing where nothing can be left."""
