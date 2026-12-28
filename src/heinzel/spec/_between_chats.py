"""What the web server needs to know of a chat between two workspaces (ADR 0243).

The module that keeps the connections gives a subclass. The server reads and writes HTTP and nothing more; whether
somebody may ask, for what, and how an answer is signed is decided behind this.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

from heinzel.spec._between import DoorAnswer

AUDIENCE = "hz-between-chats"
"""What the identity of a call that came from another workspace is made for: a press for more than a chat refuses it."""


@dataclass(frozen=True, slots=True)
class Errand:
    """One thing a person does in a chat here, at another workspace of theirs; it was checked and may be done."""

    connection: str
    method: str
    path: str
    """The operation below `/api/`, which stands on hz's own short list."""
    query: Mapping[str, str]
    body: bytes
    seal: Callable[[int, bytes, bool], bytes]
    """Makes one part of the answer ready to go: its number, what it says, and whether it is the last one."""
    stands: Callable[[], bool]
    """Whether chats may still be open from there: what an errand has open ends as soon as they may not."""


@dataclass(frozen=True, slots=True)
class Came:
    """The answer of the other workspace, as it comes."""

    status: int
    media: str
    parts: Iterator[bytes]
    """Ends early when the other one is gone; an empty part only says that it is still there."""
    close: Callable[[], None] = field(default=lambda: None)


class WorkspaceChats:
    """The chats with Heinzels of other workspaces, both ways: a module provides a subclass."""

    def has(self) -> bool:
        """Whether any other workspace may open chats here now; asked before anything of a request is read.

        Raises:
            NotImplementedError: Always; the subclass knows.
        """
        raise NotImplementedError

    def knock(self, headers: Mapping[str, str], body: bytes) -> Errand | DoorAnswer:
        """Check what another workspace asks; `headers` by their names in lower case, each of them once.

        Raises:
            NotImplementedError: Always; the subclass checks it.
        """
        raise NotImplementedError

    def ask(  # noqa: PLR0913, PLR0917 - one request of the page, in its parts
        self, connection: str, heinzel: str, method: str, path: str, query: Mapping[str, str], body: bytes
    ) -> Came:
        """Have something done in the chat of a Heinzel that lives in another workspace.

        Raises:
            NotImplementedError: Always; the subclass does it.
        """
        raise NotImplementedError


__all__ = ["AUDIENCE", "Came", "Errand", "WorkspaceChats"]
