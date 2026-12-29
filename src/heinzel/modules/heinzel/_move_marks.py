"""The marks a move leaves in a Heinzel's own record (ADR 0225).

One that leaves is retired, so that every hz, also an older one, lets it do nothing; the name of the move beside it
says that nobody meant to end anything: its jobs aren't paused by it, and what it may use is not taken back by it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._two_places"]

from collections.abc import Sequence
from typing import Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._two_places import theirs

MOVES: Final = "moves"
"""Beside a retire or a restore: the move it belongs to."""
MOVED: Final = "heinzel.moved"
"""It lives here from now on: the move, from where and to where. What it was allowed there does not hold here."""
LEFT: Final = "heinzel.left-there"
"""In the place of a record that holds only where it was written, such as a yes to what it may use there."""


def by_a_move(event: SessionEvent) -> bool:
    """Whether this retire or restore only belongs to a move."""
    return isinstance(event.data.get(MOVES), str)


def last_word(events: Sequence[SessionEvent]) -> SessionEvent | None:
    """The latest retire or restore in this record."""
    return next((each for each in reversed(events) if each.kind in {"heinzel.retired", "heinzel.restored"}), None)


def moved_at(events: Sequence[SessionEvent]) -> int:
    """The entry with which it began to live here; 0 for one that never moved."""
    return next((each.seq for each in reversed(events) if each.kind == MOVED), 0)


def leaves_by(events: Sequence[SessionEvent]) -> str | None:
    """The move by which this Heinzel leaves or has left; None for one that is at home here, retired or not."""
    last = last_word(events)
    move = last.data.get(MOVES) if last is not None and last.kind == "heinzel.retired" else None
    return move if isinstance(move, str) else None


def lives_on(events: Sequence[SessionEvent]) -> dict[str, str]:
    """Where one that has moved lives now, as it hears it; nothing for one that never did."""
    last = next((each for each in reversed(events) if each.kind == MOVED), None)
    if last is None:
        return {}
    when = f"{theirs(last.ts):%d %B %Y at %H:%M}"
    said = (
        f"In the workspace {last.data.get('to')}. You moved here from {last.data.get('from')} on {when}; that move is "
        "done, whatever is said below. What you may use here your person allows here anew."
    )
    return {"where_you_live": said}


def why_silent(events: Sequence[SessionEvent]) -> str:
    """Why this Heinzel, which does nothing here, takes no message."""
    if leaves_by(events) is not None:
        return "This Heinzel is on its way to another workspace or lives there; its page says where"
    return "This Heinzel is retired; restore it to chat with it again"


def not_elsewhere(events: Sequence[SessionEvent]) -> None:
    """Refuse to retire or restore one that is on its way or lives elsewhere: restored here, there would be two.

    Raises:
        HeinzelError: If it is so.
    """
    if leaves_by(events) is not None:
        msg = "This Heinzel is on its way to another workspace or lives there; only there you can change it"
        raise HeinzelError(msg)


__all__ = [
    "LEFT",
    "MOVED",
    "MOVES",
    "by_a_move",
    "last_word",
    "leaves_by",
    "lives_on",
    "moved_at",
    "not_elsewhere",
    "why_silent",
]
