"""One more job for a Heinzel that is there, from what was said in a chat.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_day_tool",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_tool_words",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._task_times",
]

from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_day_tool import named_fields
from heinzel.modules.heinzel._job_journal import MAX_JOBS
from heinzel.modules.heinzel._job_model import one_of_both
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._job_tool_words import OtherChange
from heinzel.modules.heinzel._job_tools import job_id_for
from heinzel.modules.heinzel._task_times import timeless

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from heinzel.modules.heinzel._crew_words import Stand
    from heinzel.modules.heinzel._job_model import JobModel

_ITS_OWN: Final = ("skill", "task", "tell", "thinking", "title", "today")


def fields_of(said: "Mapping[str, JsonValue]") -> dict[str, Any]:
    """What is said about a job but its times; `auto` is no level, so that hz chooses again."""
    return named_fields(said, *_ITS_OWN)


def new_job(now: "Stand", said: "Mapping[str, JsonValue]", runs_on: "JobModel | None") -> HeinzelJob:
    """The job as it is `said`, on the model the Heinzel judged right for it.

    Raises:
        HeinzelError: If this one has the job, has as many as it can have, or no time was said.
    """
    when = OtherChange.model_validate({"name": "it", **said}).when()
    if not when.times and when.every_minutes is None:
        msg = "Say when it runs: every_minutes, or at"
        raise HeinzelError(msg)
    job = HeinzelJob.model_validate(
        {"job_id": job_id_for(str(said["title"])), "when": when, **fields_of(said)}
        | ({} if "tell" in said else {"tell": "every-time"})
    )
    job = timeless(job)
    if runs_on is not None:
        job = job.model_copy(update=one_of_both({"runs_on": runs_on}))
    if job.job_id in now.jobs:
        msg = f"It has a job called “{job.title}” already: change that one, or give this one another title"
        raise HeinzelError(msg)
    if len(now.jobs) >= MAX_JOBS:
        msg = f"A Heinzel can have {MAX_JOBS} jobs; one has to go first"
        raise HeinzelError(msg)
    return job


__all__ = ["fields_of", "new_job"]
