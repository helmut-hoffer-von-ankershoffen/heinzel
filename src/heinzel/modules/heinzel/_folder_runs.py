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
import fcntl
import logging
import os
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
from heinzel.modules.heinzel._job_folder import LAST_WORDS, MINUTES, agreed_servers, folder_of
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_left import RunFile, at_work
from heinzel.modules.heinzel._job_left import folder_of as files_of
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun, MayFolder
from heinzel.modules.heinzel._job_person import short_folder, tell_of_folder, unable_now
from heinzel.modules.heinzel._job_records import HANDED, STARTED
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.services.core._private_control import private_directory

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

AT_ONCE: Final = 4
"""Runs in folders that go on at the same time."""
_REHEARSED: Final = (
    "This was a rehearsal: {folder} is as it was. What it did is in the copy {copy}, until the next run."
)
_NEW_SERVERS: Final = (
    "git signs in at no new server: {names} came into the settings of git in {folder} after your yes. To allow it, "
    "take the folder back on this Heinzel's page and give it again."
)
_NAMED: Final = 3
"""New servers the report names; of more it says how many."""


@contextmanager
def _one_begins(state_dir: Path) -> Generator[None]:
    """Let one run after the other count and begin, whichever process of hz begins it.

    Yields:
        While nobody else is in here.
    """
    private_directory(files_of(state_dir))
    lock = os.open(files_of(state_dir) / "begin.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
    finally:
        os.close(lock)


def _allowed(now: dict[str, list[str]], agreed: dict[str, list[str]]) -> tuple[dict[str, list[str]], tuple[str, ...]]:
    """Of the servers in the folder's settings those its person said yes to, and the names of the others."""
    known = {kind: [each for each in names if each in agreed.get(kind, ())] for kind, names in now.items()}
    others = (each.rpartition("@")[2] for kind, names in now.items() for each in names if each not in known[kind])
    return {kind: names for kind, names in known.items() if names}, tuple(dict.fromkeys(others))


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
        state_dir, until = self._kernel.settings.state_dir, run.started_at + longest
        try:
            with _one_begins(state_dir):
                if len(at_work(state_dir)) >= AT_ONCE:
                    return f"{AT_ONCE} Heinzels work in folders already; one of them must be done first."
                # In this process's name until its own is there: if hz ends in between, that is noticed (`_job_left`).
                with RunFile(state_dir, session, run.run_id, until=until).kept_unless(HeinzelError, OSError):
                    launch(state_dir, session, run.run_id, until)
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
            events = self._crud.repository.control_read(session).events
            agreed = agreed_servers(events, self._journal.yes(session))
            known, new = _allowed({} if may.rehearsal else servers(folder), agreed)
            at = copied(state, session, run.run_id, folder, ends) if may.rehearsal else folder
            yield Works(
                folder=at,
                cache=cache,
                run=run.run_id,
                until=time.monotonic() + MINUTES * 60,
                rehearsal=may.rehearsal,
                servers=known,
                new=new,
            )
        finally:
            tidy(state, session)

    def tell(self, session: str, job: HeinzelJob, may: MayFolder) -> str:
        """Tell the person of a new folder before anything runs there; what the report says when no notice went out."""
        yes = self._journal.yes(session)
        return tell_of_folder(self._crud, self._kernel.resolve(Notifications), session, job, may, yes)

    @staticmethod
    def said_first(may: MayFolder, works: Works, told: str) -> str:
        """What stands above the report, in hz's own words; `told`: the answer of `tell`."""
        copy = _REHEARSED.format(folder=short_folder(may.folder), copy=works.folder) if works.rehearsal else ""
        names = ", ".join(works.new[:_NAMED]) + (f" and {more} more" if (more := len(works.new) - _NAMED) > 0 else "")
        new = _NEW_SERVERS.format(names=names, folder=short_folder(may.folder)) if works.new else ""
        return "\n\n".join(filter(None, [told, copy, new]))


__all__ = ["AT_ONCE", "FolderRuns"]
