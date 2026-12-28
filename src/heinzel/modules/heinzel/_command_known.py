"""A command while it is started, and as it stands afterwards (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, NamedTuple

from heinzel.modules.heinzel._command_fence import Openings
from heinzel.modules.heinzel._command_models import Asked, Command, Ended
from heinzel.modules.heinzel._space_record import Change

KEPT: Final = 7 * 86_400.0
"""Seconds the output of a command stays."""


class Reach(NamedTuple):
    """What one command may use, and what that makes of what it prints and writes."""

    openings: Openings
    outside: int
    read: bool


@dataclass(slots=True)
class Running:
    """A command that has been started, or why it was not."""

    asked: Asked
    about: Command | None = None
    problem: str = ""
    asks: bool = False
    """Whether it was not started because its person has to say yes first."""
    pipe: int = -1
    ended: Ended | None = None
    changes: list[Change] = field(default_factory=list[Change])
    hidden: int = 0
    """How many places stayed closed to it because they may hold a stranger's words."""


@dataclass(frozen=True, slots=True)
class Known:
    """One command as it stands now."""

    about: Command
    ended: Ended | None
    later: bool
    """Whether it runs in the background."""

    def is_old(self) -> bool:
        """Whether it ended more than a week ago; its output is packed then, and no list names it."""
        return self.ended is not None and datetime.now(UTC).timestamp() - self.ended.at > KEPT


__all__ = ["KEPT", "Known", "Reach", "Running"]
