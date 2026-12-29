"""Tells other modules which tasks run on a trigger, out of the records of the Heinzels (ADR 0264).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_marks",
    "heinzel.modules.heinzel._rules",
]

from datetime import UTC, datetime
from typing import TYPE_CHECKING, override

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_marks import ruled_runs
from heinzel.modules.heinzel._rules import Ruled, ruled
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._trigger_tasks import TriggerTasks

if TYPE_CHECKING:
    from collections.abc import Iterator


class HeinzelTriggerTasks(TriggerTasks):
    """The tasks on a trigger of one owner's Heinzels."""

    def __init__(self, crud: SessionCrud) -> None:
        """Nothing is read yet."""
        self._crud = crud

    @override
    def sessions(self) -> frozenset[str] | None:
        """The Heinzels that have such a task, or once had a run of one; None when nobody can tell now."""
        try:
            return frozenset(session for session, tasks, ran in self._all() if tasks or ran)
        except (HeinzelError, OSError):
            return None

    @override
    def titles(self) -> dict[str, str]:
        """What these tasks are called; empty when nobody can tell now."""
        try:
            return {f"{session}/{each.task}": each.title for session, tasks, _ in self._all() for each in tasks}
        except (HeinzelError, OSError):
            return {}

    def _all(self) -> "Iterator[tuple[str, list[Ruled], bool]]":
        """Every Heinzel with its tasks on a trigger, and whether one ran.

        Raises:
            HeinzelError: If the records of one can't be read: then hz says less, not more.

        Yields:
            One after the other.
        """
        now, repository = datetime.now(UTC), self._crud.repository
        for head in repository.heads():
            if head.problem:
                msg = "The records of a Heinzel can't be read"
                raise HeinzelError(msg)
            events = repository.control_read(head.session).events
            yield head.session, ruled(self._crud, head.session, now, events), bool(ruled_runs(events))


__all__ = ["HeinzelTriggerTasks"]
