"""Which job somebody means who names it, or who has only one (ADR 0220).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING

from heinzel import HeinzelError

if TYPE_CHECKING:
    from heinzel.modules.heinzel._crew_words import Stand


def plain(name: str) -> str:
    """A name as it is compared: case and spaces make no difference."""
    return " ".join(name.split()).casefold()


def own_job(now: "Stand", wanted: str) -> str:
    """The id of the job of its own that is meant.

    Raises:
        HeinzelError: If it has none, or hz can't tell which; the text is for the model.
    """
    found = [each for each, job in now.jobs.items() if each == wanted or plain(job.job.title) == plain(wanted)]
    if found or (not wanted and len(now.jobs) == 1):
        return (found or list(now.jobs))[0]
    if not now.jobs:
        msg = "You have no job yet. For a new one say job_is new, with title, task and times"
        raise HeinzelError(msg)
    msg = f"Your jobs are {', '.join(f'“{job.job.title}”' for job in now.jobs.values())}. Name one in `job`"
    raise HeinzelError(msg)


def job_to_go(now: "Stand", wanted: str) -> str:
    """The id of the job that shall go.

    Raises:
        HeinzelError: If hz can't tell which.
    """
    found = [each for each, job in now.jobs.items() if each == wanted or plain(job.job.title) == plain(wanted)]
    if not found and not wanted and len(now.jobs) == 1:
        found = list(now.jobs)
    if not found:
        titles = ", ".join(f"“{job.job.title}”" for job in now.jobs.values()) or "none"
        msg = f"Its jobs are: {titles}. Name the one that shall go in `job`"
        raise HeinzelError(msg)
    return found[0]


__all__ = ["job_to_go", "own_job", "plain"]
