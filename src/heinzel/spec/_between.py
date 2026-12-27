"""What the web server needs to know of the connection between two workspaces: where a request of the other goes (0219).

The module that keeps the connections gives a subclass. The server only reads a request and brings back the answer;
whether it is signed, by whom, and what it may have is decided behind this.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class DoorAnswer:
    """What goes back to another workspace."""

    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict[str, str])


class WorkspaceDoors:
    """What another workspace of the same person can ask of this one: a module provides a subclass."""

    def has(self, door: str) -> bool:
        """Whether another workspace can ask for this now; asked before anything of a request is read.

        Raises:
            NotImplementedError: Always; the subclass knows.
        """
        raise NotImplementedError

    def knock(self, door: str, headers: Mapping[str, str], body: bytes) -> DoorAnswer:
        """Answer one request; `headers` by their names in lower case, each of them once.

        Raises:
            NotImplementedError: Always; the subclass checks the signature and answers.
        """
        raise NotImplementedError

    def visit_until(self, stopped: Callable[[], bool]) -> None:
        """Look after the other workspaces, in a thread of the web server, until `stopped`.

        Raises:
            NotImplementedError: Always; the subclass does it.
        """
        raise NotImplementedError

    def wake(self) -> None:
        """Let `visit_until` look at once whether it is over.

        Raises:
            NotImplementedError: Always; the subclass does it.
        """
        raise NotImplementedError


__all__ = ["DoorAnswer", "WorkspaceDoors"]
