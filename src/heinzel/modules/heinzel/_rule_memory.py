"""What hz saw when it last looked at the rules of one Heinzel, so that a restart wakes nobody again (ADR 0264).

One file for each Heinzel in hz's state folder, readable by nobody else. The background service writes it, from two of
its processes: the one that looks and the one that runs the Heinzel, so it is written under a lock. For each task it
holds how each comparison stood and since when, the outcome, the changes a run has not heard yet, and the last twenty.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import fcntl
import os
import time
from collections.abc import Callable, Generator
from typing import TYPE_CHECKING, Any, Final

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.services.core._durable_state import load
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

    from heinzel import Kernel

_FOLDER: Final = "own-rules"
LAST: Final = 20
"""How many changes are kept to be looked at."""
WAITING: Final = 12
"""How many changes one run hears at most; the oldest go first when there are more."""
_KNOWN_IDS: Final = 100
_WAIT: Final = 40.0
"""So many seconds one process waits for the other to finish its look."""


class _Kept(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Because(_Kept):
    """How one comparison stood at a change."""

    text: str
    outside: bool = False
    """Whether somebody else may have written the value in it."""


class Change(_Kept):
    """The outcome of a rule turned."""

    number: int = 0
    at: AwareDatetime
    became: bool
    observation: str = ""
    """The weather transition only, with no place, coordinates or file contents."""
    late: bool = False
    """Whether it was so at `at` at the latest."""
    because: list[Because] = Field(default_factory=list[Because])
    woken: bool = False
    why: str = ""
    """Why no run came of it, or not yet."""


class PartSeen(_Kept):
    """How one comparison stood when it was looked at last."""

    known: bool = False
    holds: bool | None = None
    """What held when it was last known; between the two numbers of a band it stays so."""
    since: AwareDatetime | None = None
    """When it turned; none while it has stood so since the first look."""
    value: Any = None
    shown: str = ""
    why: str = ""
    outside: bool = False
    looked: AwareDatetime | None = None
    anew: str = ""
    """By what its source learned the value last; see `Value.anew`."""
    keep: dict[str, Any] = Field(default_factory=dict[str, Any])
    """What its source remembers."""


class TaskSeen(_Kept):
    """One task with a rule."""

    of: str
    """The rule this belongs to; another one begins anew."""
    places: list[str] = Field(default_factory=list[str])
    """Which places of its rule there were, by their ids: with one forgotten or brought back it begins anew."""
    stands: str = ""
    """Since when the task stands as it does; the end of a pause is another one."""
    began: AwareDatetime
    parts: list[PartSeen] = Field(default_factory=list[PartSeen])
    outcome: bool | None = None
    since: AwareDatetime | None = None
    changes: list[Change] = Field(default_factory=list[Change])
    waits: list[Change] = Field(default_factory=list[Change])
    """What no run has heard yet."""
    given: list[Change] = Field(default_factory=list[Change])
    """What the run `run` hears now."""
    run: str = ""
    tried: int = 0
    again: AwareDatetime | None = None
    """Not before this moment, after a run that failed."""
    rests: bool = False
    """Whether what waits comes only with the next change: two runs failed."""
    told: list[str] = Field(default_factory=list[str])
    """The late values that were taken already, by their ids."""
    woken: list[AwareDatetime] = Field(default_factory=list[AwareDatetime])
    """When it woke its Heinzel, for the limit of a day."""

    def add(self, change: Change) -> None:
        """Keep one more change, with the next number."""
        change.number = (self.changes[-1].number if self.changes else 0) + 1
        self.changes = [*self.changes, change][-LAST:]

    def say(self, changes: list[Change], *, woken: bool, why: str) -> None:
        """Note what came of these changes, in the list that is looked at."""
        numbers = {each.number for each in changes}
        for each in self.changes:
            if each.number in numbers:
                each.woken, each.why = woken, why

    def knows(self, told: str) -> bool:
        """Whether this late value was taken already; from now on it was."""
        if told in self.told:
            return True
        self.told = [*self.told, told][-_KNOWN_IDS:]
        return False


class SessionSeen(_Kept):
    """All rules of one Heinzel."""

    tasks: dict[str, TaskSeen] = Field(default_factory=dict[str, TaskSeen])
    looked: AwareDatetime | None = None
    used: dict[str, Any] = Field(default_factory=dict[str, Any])
    """What its sources count, such as the calls of a day (`Look.used`)."""
    ran: str = ""
    """The run of this Heinzel that ended last: after it, what a run can change is read anew and wakes nobody."""


class Memory:
    """The file of one Heinzel."""

    def __init__(self, kernel: "Kernel", session: str, *, there: Callable[[], bool] = lambda: True) -> None:
        """Nothing is read yet. `there`: whether this Heinzel is not being deleted for good."""
        self._folder: Path = kernel.settings.state_dir / _FOLDER
        self._path, self._there = self._folder / f"{session}.json", there

    @staticmethod
    def sessions(kernel: "Kernel") -> list[str]:
        """The Heinzels that have such a file."""
        return sorted(path.stem for path in (kernel.settings.state_dir / _FOLDER).glob("*.json"))

    def read(self) -> SessionSeen:
        """What stands there. Of a damaged file hz keeps a copy; every rule then begins anew and wakes nobody at first.

        Raises:
            StateUnreadableError: If it is there and can't be read: nothing is written over it then.
        """
        return load(self._path, "what the triggers saw last", SessionSeen.model_validate_json, SessionSeen)

    @contextlib.contextmanager
    def held(self) -> Generator[SessionSeen]:
        """What stands there, for one process alone; it is written when it is another one at the end.

        Yields:
            The memory, to be changed in place.

        Raises:
            TimeoutError: If another process holds it for long.
        """
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = os.open(self._path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            self._locked(lock)
            seen = self.read()
            before = seen.model_dump_json()
            yield seen
            if (now := seen.model_dump_json()) != before:
                self._write(now)
        finally:
            os.close(lock)
            if not self._there():
                self.forget()

    @staticmethod
    def _locked(lock: int) -> None:
        until = time.monotonic() + _WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if time.monotonic() > until:
                    msg = "another look at these rules takes long"
                    raise TimeoutError(msg) from None
                time.sleep(0.05)
            else:
                return

    def _write(self, text: str) -> None:
        if not self._there():
            return
        new = self._path.with_suffix(".new")
        opened = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(opened, "w", encoding="utf-8") as file:
            file.write(text)
        new.replace(self._path)

    def forget(self) -> None:
        """Take the file away with its Heinzel."""
        for suffix in (".json", ".new", ".lock"):
            with contextlib.suppress(OSError):
                self._path.with_suffix(suffix).unlink(missing_ok=True)


def of_day(moments: "list[datetime]", now: "datetime") -> int:
    """How many of these were on the day of `now`."""
    today = now.astimezone().date()
    return sum(each.astimezone().date() == today for each in moments)


__all__ = ["Because", "Change", "Memory", "PartSeen", "SessionSeen", "TaskSeen", "of_day"]
