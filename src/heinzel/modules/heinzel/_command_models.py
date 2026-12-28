"""A command of a Heinzel in words: what was asked, how it goes, how it ended (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import Field

from heinzel.spec._model import BaseModel

AT_ONCE: Final = 8
"""The most commands of one call."""
OF_ONE: Final = 4
OF_ALL: Final = 12
"""The most that run in the background for one Heinzel, and on this Mac."""
WAIT: Final = 120.0
"""Seconds an answer waits for a command; then it goes on in the background."""
MINUTES: Final = 60
MOST_MINUTES: Final = 480

State = Literal["running", "done", "failed", "stopped", "ended-by-hz", "cut-off"]
CommandId = Annotated[str, Field(pattern=r"^c-[0-9a-hjkmnp-tv-z]{10}$")]
ABOUT: Final = "about.json"
"""The file in the folder of a command that says what it is."""
How = Literal[
    "ended", "time", "too-much", "full", "memory", "stopped", "restarted", "retired", "moved", "off", "offline"
]
"""`ended`: by itself. `time`, `too-much`, `full`, `memory`: hz ended it. `stopped`: its person or the Heinzel did."""
HOW: Final[dict[How, str]] = {
    "ended": "ended",
    "time": "took longer than it may, so hz ended it",
    "too-much": "printed more than hz keeps, so hz ended it",
    "full": "filled this Mac's disk, so hz ended it",
    "memory": "needed more memory than a command may have, so hz ended it",
    "stopped": "was stopped",
    "restarted": "was cut off: hz or this Mac was started anew",
    "retired": "was stopped because this Heinzel was retired",
    "moved": "was stopped because this Heinzel moves to another computer; it does not go on there by itself",
    "off": "was stopped because commands were switched off on this Mac",
    "offline": "was stopped because web access for commands was switched off on this Mac",
}


class Asked(BaseModel):
    """One command as the Heinzel asks for it."""

    name: str = Field(min_length=1, max_length=80)
    command: str = Field(min_length=1, max_length=20_000)
    folder: str = Field(default="", max_length=1000)
    background: bool = False
    network: bool = False
    marked: bool = False
    minutes: int = Field(default=MINUTES, ge=1, le=MOST_MINUTES)


class Command(BaseModel):
    """What hz writes down when a command starts."""

    id: CommandId
    session: str
    name: str
    command: str
    folder: str
    """Where it began, as its person would say it: `Files`, or a folder of theirs."""
    started: datetime
    minutes: int
    network: bool = False
    outside: int = 0
    """Whose words may be in what it prints and writes: 0, `GIVEN` or `STRANGER` of `_space_record`."""
    private: bool = True
    """Whether anything private may be in what it writes; then none with the network runs beside it."""
    read: bool = False
    """Whether it could see private data of its person: a folder they gave, or a note that repeats some."""
    given: str = ""
    """The folder of its person it may change beside `Files`; empty when there is none."""
    looks: str = ""
    """The folder of its person it may only read; empty when there is none."""
    alone: bool = False
    """Whether it belongs to a job in a folder: it reaches `given` and nothing else, not the shared files either."""
    lost: bool = False
    """Whether hz can't read what was written down of it. Then it counts as one that may do and has seen everything."""
    turn: str = ""


class Ended(BaseModel):
    """How it came to its end, as its keeper wrote it."""

    how: How
    code: int = 0
    seconds: float = 0
    at: float = 0
    gone: bool = True
    """Whether nothing it started runs any more."""

    @property
    def well(self) -> bool:
        """Whether it ended by itself and says that it worked."""
        return self.how == "ended" and self.code == 0

    def words(self) -> str:
        """One line for the Heinzel."""
        said = HOW[self.how]
        if self.how == "ended":
            said = "done" if self.code == 0 else f"failed with exit code {self.code}"
        left = "" if self.gone else "; something it started may still run"
        return f"{said}, after {spent(self.seconds)}{left}"


@dataclass(frozen=True, slots=True)
class Row:
    """Anything that works for a Heinzel in the background and is no command, such as a helper it has sent."""

    id: str
    session: str
    name: str
    started: datetime
    until: datetime
    ended: datetime | None
    state: State
    words: str
    """How it ended, in one plain line; empty while it works."""
    last: str = ""
    """The last line it said."""
    outside: bool = False
    """Whether a stranger's words may be in `words` or `last`."""


def spent(seconds: float) -> str:
    """A time as a person says it."""
    if seconds < 60:  # noqa: PLR2004 - a minute
        return f"{seconds:.1f} seconds"
    minutes = round(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    said = [f"{hours} h"] if hours else []
    return " ".join([*said, *([f"{minutes} min"] if minutes or not hours else [])])


__all__ = [
    "ABOUT",
    "AT_ONCE",
    "HOW",
    "MINUTES",
    "MOST_MINUTES",
    "OF_ALL",
    "OF_ONE",
    "WAIT",
    "Asked",
    "Command",
    "Ended",
    "Row",
    "State",
    "spent",
]
