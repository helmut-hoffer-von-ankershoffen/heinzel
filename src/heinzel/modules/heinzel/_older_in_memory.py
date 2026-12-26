"""What an hz that has replaced its files while it runs still can do for a Heinzel, and what waits for its restart.

It goes on with the classes it loaded before the update, and new files meet them: a `JobJournal` that can't change one
thing of a job or tell the jobs alone, times of a job that know no first and last one, a `SessionCrud` that doesn't tell
a name (ADR 0180).

A file of its own, which no published hz has loaded.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_models",
]

from typing import TYPE_CHECKING

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.services.core._restart_first import RESTART_FIRST

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud


def refuse_until_restarted() -> None:
    """Let nothing be changed by halves: what is saved and what is on the card are written by the older classes.

    Raises:
        HeinzelError: If this process holds them; the text says what to do.
    """
    if not hasattr(JobJournal, "update") or "first" not in JobWhen.model_fields:
        raise HeinzelError(RESTART_FIRST)


def jobs_of(journal: JobJournal, session: str, events: list[SessionEvent]) -> list[StandingJob]:
    """The jobs by its `events`; an older journal reads them itself, and tells the jobs with all else that stands."""
    return journal.jobs(session, events) if hasattr(journal, "jobs") else list(journal.standing(session).jobs)


def profile_of(crud: "SessionCrud", session: str, events: list[SessionEvent] | None = None) -> PersonalProfile:
    """The name and the look of this Heinzel as they were written last; `events`: its journal, if it was read already.

    Raises:
        HeinzelError: If it has none.
        ValidationError: If it can't be read any more.
        FileNotFoundError: If its words are gone.
    """
    written = events or crud.repository.control_read(session).events
    saved = next((event for event in reversed(written) if event.kind == "profile.updated"), None)
    if saved is None:
        msg = "This Heinzel's creation is incomplete; retry its original creation request"
        raise HeinzelError(msg)
    return PersonalProfile.model_validate(crud.read_body(session, saved), strict=False)
