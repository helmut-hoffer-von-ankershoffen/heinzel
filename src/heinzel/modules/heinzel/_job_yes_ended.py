"""When the person's yes to changes at a place ended, as the Heinzel's journal has it (ADR 0197).

A card that a run prepared under a yes goes with that yes. The moment is the one of the record that ended it, so it is
the same however often somebody looks.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
]

from datetime import datetime
from typing import override

from heinzel import SessionEvent
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_records import accesses
from heinzel.modules.heinzel._session_crud import SessionCrud


class _Then(JobJournal):
    """The journal as it was right after one of its records."""

    def __init__(self, crud: SessionCrud, events: list[SessionEvent]) -> None:
        super().__init__(crud)
        self._until = events

    @override
    def _events(self, session: str) -> list[SessionEvent]:
        return self._until


def yes_ended(crud: SessionCrud, session: str, place: tuple[str, str], yes: int) -> datetime | None:
    """When the yes with the number `yes` stopped to hold at `place` and its stamp; None while it holds."""
    events = crud.repository.control_read(session).events
    for number, _ in accesses(events):
        if number <= yes:
            continue
        then = [event for event in events if event.seq <= number]
        if _Then(crud, then).yes_to_changes(session).get(place) != yes:
            return then[-1].ts
    return None


__all__ = ["yes_ended"]
