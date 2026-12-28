"""The base classes chat and presence providers subclass, for the kernel to inject by type (ADR 0045, 0081).

`ProposedCall` and `ActionGate` keep `heinzel.kernel.session._chat` as their published path, `Presence` keeps
`heinzel.kernel.session._presence`. A process that holds a class at that path keeps its own after a wheel swap, so
a provider registered before the swap stays reachable by its type. This module imports nothing of Heinzel's:
loading it fresh beneath an older process defines nothing else again.
"""

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from pydantic import JsonValue

if TYPE_CHECKING:
    from heinzel.spec._run_changes import FromRun

_CHAT = "heinzel.kernel.session._chat"
_PRESENCE = "heinzel.kernel.session._presence"


def _published[T](published: str) -> Callable[[type[T]], type[T]]:
    """Give a class its published `__module__` and keep a resident generation's class authoritative."""

    def publish(contract: type[T]) -> type[T]:
        home = contract.__module__
        for value in vars(contract).values():
            if callable(value) and getattr(value, "__module__", None) == home:
                value.__module__ = published
        contract.__module__ = published
        for path in (published,):
            resident = sys.modules.get(path)
            if resident is not None and contract.__name__ in vars(resident):
                return cast("type[T]", vars(resident)[contract.__name__])
        return contract

    return publish


@_published(_CHAT)
@dataclass(frozen=True, kw_only=True, slots=True)
class ProposedCall:
    """An operation an agent asked to run in a chat session, held until the person confirms it."""

    session: str
    """The chat session the agent runs in."""
    module: str
    """The qualified name of the operation's module, e.g. `system.config`."""
    operation: str
    """The operation's name in its module, e.g. `set`."""
    tool: str
    """The tool name the agent called, e.g. `system_config_set`."""
    arguments: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """The arguments the agent passed, as JSON; confirming runs exactly these."""
    command: str
    """The call as a person reads it: `hz system config set org.role lead`."""
    run: "FromRun | None" = None
    """The run that asks for it while nobody watches, and for which place; none for a turn in a chat (ADR 0197)."""
    instead: str = ""
    """The proposal of the same session whose text this one has written anew; it takes that one's place."""
    guessed: list[str] = field(default_factory=list[str])
    """Those of its arguments whose value nobody said (`services/session/_guessed.py`); only for showing."""


@_published(_CHAT)
class ActionGate:
    """Holds what an agent in a chat asked to change until the person decides; a module provides a subclass.

    A base class rather than a protocol, so the kernel injects it by type like any other service.
    """

    def propose(self, call: ProposedCall) -> str:
        """Record `call` as waiting for the person's confirmation and return its id; nothing runs.

        Raises:
            NotImplementedError: Always; the providing module stores proposals with its sessions, and refuses with
                `PersonOnlyError` what no chat may do.
        """
        raise NotImplementedError


@_published(_PRESENCE)
class Presence:
    """Notes that hz was used today on this machine; a module provides a subclass (`system.state` in the core).

    A base class rather than a protocol, so the kernel injects it by type like `TelemetryLog`. Nothing finer than a
    day is ever kept: no time, no count, no command.
    """

    def mark(self, module: str) -> None:
        """Note that an operation of `module` (its qualified name) ran for someone today; nothing by default.

        Implementations are cheap, write at most once a day and never raise: a head calls this before every
        operation, and presence must never cost one.
        """
        del module


__all__ = ["ActionGate", "Presence", "ProposedCall"]
