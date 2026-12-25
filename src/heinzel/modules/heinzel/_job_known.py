"""What the person knows already from the runs of a job before: its last reports, and since when of one kind (ADR 0194).

Runs that failed say nothing, however many there are: an hourly job whose AI is away for days has dozens in a row.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_journal", "heinzel.modules.heinzel._job_records"]

from collections.abc import Iterator
from datetime import datetime, timedelta
from itertools import islice
from typing import Final

from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import JobRun
from heinzel.modules.heinzel._job_records import ENDED, STARTED
from heinzel.spec._private_data import DataKind

_LOOKED_BACK: Final = 10
"""The reports of a job that say what it usually reads."""
_FIRST_LOOK: Final = timedelta(hours=24)
"""How far back a job must look that never read a kind before, or it says that it did not."""


def last_reports(journal: JobJournal, session: str, job_id: str) -> list[JobRun]:
    """The last runs of the job that have a report, newest first."""
    return [journal.run(session, run_id) for run_id, _, _ in islice(_done(journal, session, job_id), _LOOKED_BACK)]


def known_until(journal: JobJournal, session: str, run: JobRun, kind: DataKind) -> datetime:
    """Up to when the person knows of `kind`: the start of the last run that read it, else a day before `run`.

    Without such a run it is the last report if that is older than a day: one of 0.9.99rc74 does not say what it read.
    """
    last: datetime | None = None
    for run_id, began, read in _done(journal, session, run.job_id):
        last = last or began
        if kind in (journal.run(session, run_id).read if read is None else read):
            return began
    day = run.started_at - _FIRST_LOOK
    return min(last, day) if last is not None else day


def _done(journal: JobJournal, session: str, job_id: str) -> Iterator[tuple[str, datetime, list[str] | None]]:
    """The runs that have a report, newest first.

    Yields:
        The run, when it began, and the kinds it read if its end says so; an older hz did not write them there.
    """
    events = journal.crud.repository.control_read(session).events
    ended = {each.key: each for each in events if each.kind == ENDED and each.data.get("outcome") == "done"}
    for each in reversed(events):
        if each.kind == STARTED and each.data.get("job_id") == job_id and (end := ended.get(each.key)) is not None:
            read = end.data.get("read")
            kinds = [str(kind) for kind in read] if isinstance(read, list) else None
            yield each.key or "", datetime.fromisoformat(str(each.data["started_at"])), kinds
