"""What the person knows already from the runs of a job before: its last reports, and since when of one kind (ADR 0194).

Runs that failed say nothing, however many there are: an hourly job whose AI is away for days has dozens in a row.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_records"]

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._job_records import ENDED, STARTED
from heinzel.spec._private_data import DATA_KINDS, DataKind

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

_LOOKED_BACK: Final = 10
"""The reports of a job that say what it usually reads."""
_FIRST_LOOK: Final = timedelta(hours=24)
"""How far back a job must look that never read a kind before, or it says that it did not."""


class Reports:
    """The runs of a job that have a report, from one look at the records."""

    def __init__(self, crud: "SessionCrud", session: str, job_id: str) -> None:
        """Find them, newest first."""
        self._crud, self._session = crud, session
        events = crud.repository.control_read(session).events
        ended = {each.key: each for each in events if each.kind == ENDED and each.data.get("outcome") == "done"}
        self._found = [
            (datetime.fromisoformat(str(each.data["started_at"])), ended[each.key])
            for each in reversed(events)
            if each.kind == STARTED and each.data.get("job_id") == job_id and each.key in ended
        ]

    @property
    def last(self) -> datetime | None:
        """When the run of the last report began."""
        return self._found[0][0] if self._found else None

    def usual(self) -> frozenset[DataKind]:
        """The kinds the last reports read."""
        return frozenset(kind for _, end in self._found[:_LOOKED_BACK] for kind in self._read(end))

    def known_until(self, kind: DataKind, now: datetime) -> datetime:
        """Up to when the person knows of `kind`: the start of the last run that read it, else a day before `now`.

        Without such a run it is the last report if that is older than a day: 0.9.99rc74 did not write what it read.
        """
        day = now - _FIRST_LOOK
        return next((began for began, end in self._found if kind in self._read(end)), min(self.last or day, day))

    def _read(self, end: "SessionEvent") -> list[DataKind]:
        """What a run read; an older hz wrote it only into the kept text of the run, which may be gone."""
        read = end.data.get("read")
        if read is None:
            try:
                kept = self._crud.read_body(self._session, end)
            except FileNotFoundError:
                return []
            read = kept.get("read") if isinstance(kept, dict) else None
        return [kind for kind in DATA_KINDS if isinstance(read, list) and kind in read]
