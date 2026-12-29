"""What the commands of a turn may, by who watches it and what it has read, and what the Heinzel hears else (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._space_record",
]

import contextlib
from dataclasses import dataclass
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_models import OF_ALL, Asked
from heinzel.modules.heinzel._space_record import GIVEN

if TYPE_CHECKING:
    from heinzel import Kernel

_NOTES: Final = "heinzel.modules.heinzel._note_closed"
"""Another part of hz; where it isn't yet, the head of each note says it."""


_THERE: Final = "Your person wrote something in this chat at another computer"


class NeedsYesError(HeinzelError):
    """A command asked for more than its turn may use, and its person can allow it on a card."""


@dataclass(frozen=True, slots=True)
class Turn:
    """Who asks: what the turn has heard so far, and whether somebody watches it."""

    id: str = ""
    watched: bool = False
    """The person began it in the app and sees what it does."""
    heard: int = 0
    """Whose words it has read: 0, only those in what its person gave it (`GIVEN`), or a stranger's (`STRANGER`)."""

    read: bool = False
    """Whether private data its person's yes is about is in this chat already: then a file with some adds nothing."""
    waits: bool = False
    """Its person wrote something in this chat at another computer: what needs more than the shared space is a card."""
    agreed: bool = False
    """No turn at all: its person read this very command on a card and pressed. What it prints is a stranger's."""

    @property
    def free(self) -> bool:
        """Whether a command may use more than the shared space."""
        return self.watched and not self.heard and not self.waits

    @property
    def sees(self) -> int:
        """Up to which mark the shared files are open to a command that doesn't ask for them.

        A marked file may hold private data. To a chat that has read none, only a stranger's words, all stay closed:
        else a page could have them printed and then sent off with a search.
        """
        return self.heard if self.read and self.watched else 0

    @property
    def uses_what_was_given(self) -> bool:
        """Whether it may use a folder its person gave; what is in the folder itself is no obstacle."""
        return self.watched and self.heard <= GIVEN and not self.waits


def may_see(asked: Asked, turn: Turn) -> None:
    """Keep private and marked things out of an answer nobody watches, as `note_read` does.

    Raises:
        NeedsYesError: If the command asks for them there.
    """
    if asked.marked and turn.watched is not True:
        msg = (
            "Nobody watches this answer, so its commands see nothing that may repeat private data or hold a "
            "stranger's words. Do it without `marked`, and say what is missing"
        )
        raise NeedsYesError(msg)


def may_begin_in_a_copy(asked: Asked, turn: Turn) -> None:
    """Let a command begin in a Heinzel's own copy of code only without the network, and while somebody watches.

    Raises:
        HeinzelError: If it asks for the network.
        NeedsYesError: If nobody watches this turn.
    """
    if asked.network is not False:
        msg = "In a copy of code a command has no network. Fetch what you need into `Files` with one that has it"
        raise HeinzelError(msg)
    if turn.watched is not True:
        raise NeedsYesError(not_there(turn))


def no_network(turn: Turn) -> str:
    if not turn.watched:
        return (
            "Nobody watches this answer, so its commands have no network. Do what you can without it, and say what is "
            "missing"
        )
    if turn.waits and not turn.heard:
        return f"{_THERE}, so your commands have no network here without a press. Say what your person can do"
    return (
        "You have read what a stranger may have written in this chat, so your commands have no network here: it could "
        "carry away what is in your files. Use hz's own tools for the web if you have them, or say what your person "
        "can do"
    )


def not_there(turn: Turn) -> str:
    why = (
        "Nobody watches this answer"
        if not turn.watched
        else _THERE
        if turn.waits and turn.heard <= GIVEN
        else "You have read what a stranger may have written in this chat"
    )
    return f"{why}, so your commands use the shared folder only. Say what your person can do"


def closed_notes(kernel: "Kernel", notes: Path) -> tuple[Path, ...]:
    """The notes a command sees only when it asks for them; all of them when nobody can say which."""
    if find_spec(_NOTES) is None:
        return _marked_by_their_heads(notes)
    try:
        return tuple(import_module(_NOTES).closed_notes(kernel))
    except HeinzelError:
        return (notes,)


def _marked_by_their_heads(notes: Path) -> tuple[Path, ...]:
    """A stand-in until hz's own notes say it."""
    found = [notes / ".trash"]
    for path in notes.rglob("*.md"):
        with contextlib.suppress(OSError, UnicodeDecodeError), path.open(encoding="utf-8") as file:
            head = file.read(2000)
            if "x-heinzel-strangers: true" in head or "x-heinzel-private: [" in head:
                found.append(path)
    return tuple(found) if len(found) <= OF_ALL * 20 else (notes,)


__all__ = ["NeedsYesError", "Turn", "closed_notes", "may_begin_in_a_copy", "may_see", "no_network", "not_there"]
