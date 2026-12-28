"""Hands a run in a folder to a process of its own, and gets the place ready where it works (ADR 0224).

The run itself is one turn of the Heinzel like every other (`_job_runs`). Here is what only such a run has: it is taken
once by the process it was handed to, hz looks again whether the folder may still be used, its person is told, and a
rehearsal gets its copy.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._folder_commands",
    "heinzel.modules.heinzel._folder_launch",
    "heinzel.modules.heinzel._folder_rehearsal",
    "heinzel.modules.heinzel._folder_space",
    "heinzel.modules.heinzel._job_folder",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_person",
    "heinzel.modules.heinzel._job_records",
]

import contextlib
import logging
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, Kernel, Notifications
from heinzel.modules.heinzel._folder_commands import Works
from heinzel.modules.heinzel._folder_launch import launch
from heinzel.modules.heinzel._folder_rehearsal import copied, make_room, tidy
from heinzel.modules.heinzel._folder_space import servers
from heinzel.modules.heinzel._job_folder import LAST_WORDS, MINUTES, folder_of
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_left import at_work
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun, MayFolder
from heinzel.modules.heinzel._job_person import short_folder, tell_of_folder, unable_now
from heinzel.modules.heinzel._job_records import HANDED, STARTED
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

AT_ONCE: Final = 4
"""Runs in folders that go on at the same time."""
_REHEARSED: Final = (
    "This was a rehearsal: {folder} is as it was. What it did is in the copy {copy}, until the next run."
)


class FolderRuns:
    """What the runs in the folders of one owner's Heinzels need."""

    def __init__(self, kernel: Kernel, crud: "SessionCrud", journal: JobJournal) -> None:
        self._kernel, self._crud, self._journal = kernel, crud, journal

    def folder(self, session: str) -> MayFolder | None:
        """The folder this Heinzel works in; None also when hz can't tell, and the run then says why."""
        with contextlib.suppress(HeinzelError):
            return folder_of(self._journal.access(session))
        return None

    def longest(self, session: str, usual: timedelta) -> timedelta:
        """How long a run may take in all; `usual` is what every other run may."""
        return usual if self.folder(session) is None else usual + timedelta(minutes=MINUTES) + LAST_WORDS

    def hand_over(self, session: str, run: JobRun, longest: timedelta) -> str:
        """Start a process of its own for a run that has begun; why it can't, or nothing."""
        state_dir = self._kernel.settings.state_dir
        if len(at_work(state_dir)) >= AT_ONCE:
            return f"{AT_ONCE} Heinzels work in folders already; one of them must be done first."
        try:
            launch(state_dir, session, run.run_id, run.started_at + longest)
        except (HeinzelError, OSError) as exc:
            log_event(logger, "heinzel.folder.not_started", level=logging.ERROR, error=broke(exc))
            return "hz could not start it."
        return ""

    def take(self, session: str, run_id: str) -> tuple[JobRun, HeinzelJob | None, datetime] | None:
        """A run that was handed to this process, its job, and when it is over; None when somebody has it already."""
        with self._crud.repository.control_writer(session) as writer:
            events = self._crud.repository.control_read(session).events
            if any(event.kind == HANDED and event.key == run_id for event in events):
                return None
            try:
                run, job = self._journal.cut_off(session, run_id)
            except HeinzelError:  # there is no such run, or it has ended
                return None
            until = next(event.data["until"] for event in events if event.kind == STARTED and event.key == run_id)
            writer.append(HANDED, key=run_id, data={})
        return run, job, datetime.fromisoformat(str(until))

    @contextmanager
    def ready(self, session: str, run: JobRun, may: MayFolder, ends: Callable[[], bool]) -> Generator[Works]:
        """The place where this run works, for as long as the block runs.

        Yields:
            Where it is; its time begins with `Works.begin`.

        Raises:
            HeinzelError: If no Heinzel can work in the folder now, or no copy of it can be made.
        """
        if why := unable_now(self._kernel, may):
            raise HeinzelError(why)
        state, folder = self._kernel.settings.state_dir, Path(may.folder)
        cache = make_room(state, session)
        try:
            at = copied(state, session, run.run_id, folder, ends) if may.rehearsal else folder
            yield Works(
                folder=at,
                cache=cache,
                run=run.run_id,
                until=time.monotonic() + MINUTES * 60,
                rehearsal=may.rehearsal,
                servers={} if may.rehearsal else servers(folder),
            )
        finally:
            tidy(state, session)

    def said_first(self, session: str, job: HeinzelJob, may: MayFolder, works: Works) -> str:
        """What stands above the report, in hz's own words; tells the person of a new folder on the way."""
        yes = self._journal.yes(session)
        told = tell_of_folder(self._crud, self._kernel.resolve(Notifications), session, job, may, yes)
        copy = _REHEARSED.format(folder=short_folder(may.folder), copy=works.folder) if works.rehearsal else ""
        return "\n\n".join(filter(None, [told, copy]))


__all__ = ["AT_ONCE", "FolderRuns"]
