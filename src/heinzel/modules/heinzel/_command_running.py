"""A command while it is started (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180): an hz up to 0.9.99rc93, still in memory after an update,
takes these from `_command_start`, and must not find a second `Known` beside them.
"""

from dataclasses import dataclass, field
from typing import NamedTuple

from heinzel.modules.heinzel._command_fence import Openings
from heinzel.modules.heinzel._command_models import Asked, Command, Ended
from heinzel.modules.heinzel._space_record import Change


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
