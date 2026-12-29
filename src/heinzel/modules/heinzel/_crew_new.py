"""What a Heinzel's word adds: one more job for one that is there (ADR 0220).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_named",
    "heinzel.modules.heinzel._crew_wish",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_tool_words",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._task_times",
    "heinzel.modules.heinzel._with_sound",
]

import contextlib
import hashlib
import secrets
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._crew_named import job_to_go
from heinzel.modules.heinzel._crew_wish import about_a_job
from heinzel.modules.heinzel._job_journal import MAX_JOBS
from heinzel.modules.heinzel._job_model import one_of_both
from heinzel.modules.heinzel._job_models import HeinzelJob, NewHeinzel
from heinzel.modules.heinzel._job_tool_words import OtherChange
from heinzel.modules.heinzel._job_tools import job_id_for
from heinzel.modules.heinzel._task_times import timeless
from heinzel.modules.heinzel._with_sound import hearable

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from heinzel import Kernel
    from heinzel.modules.heinzel._crew_wish import Wish
    from heinzel.modules.heinzel._crew_words import Stand
    from heinzel.modules.heinzel._job_model import JobModel


def new_job(now: "Stand", said: "Mapping[str, JsonValue]", runs_on: "JobModel | None" = None) -> HeinzelJob:
    """One more job for one that is there, on the model that was judged right for it.

    Raises:
        HeinzelError: If it has this job, has as many as it can have, or no time was said.
    """
    when = OtherChange.model_validate({"name": "it", **said}).when()
    if not when.times and when.every_minutes is None:
        msg = "Say when it runs: every_minutes, or at"
        raise HeinzelError(msg)
    job = HeinzelJob.model_validate(
        {"job_id": job_id_for(str(said["title"])), "when": when, **about_a_job(said, None)}
        | ({} if "tell" in said else {"tell": "every-time"})
    )
    job = timeless(hearable(job))
    if runs_on is not None:
        job = job.model_copy(update=one_of_both({"runs_on": runs_on}))
    if job.job_id in now.jobs:
        msg = f"It has a job called “{job.title}” already: change that one, or give this one another title"
        raise HeinzelError(msg)
    if len(now.jobs) >= MAX_JOBS:
        msg = f"A Heinzel can have {MAX_JOBS} jobs; one has to go first"
        raise HeinzelError(msg)
    return job


def job_of(
    now: "Stand", wish: "Wish", said: "Mapping[str, JsonValue]", runs_on: "JobModel | None"
) -> HeinzelJob | str | None:
    """The job that a wish adds, or the id of the one it takes away; None where it is about neither."""
    if wish.job_is == "new":
        return new_job(now, said, runs_on)
    return job_to_go(now, wish.job) if wish.job_is == "gone" else None


def on_what_was_judged(new: NewHeinzel, runs_on: "JobModel | None") -> NewHeinzel:
    """A new one whose jobs run on what was judged right for them; nothing judged leaves them as they are."""
    if runs_on is None:
        return new
    on = one_of_both({"runs_on": runs_on})
    return new.model_copy(update={"jobs": [job.model_copy(update=on) for job in new.jobs]})


def born_as(session: str, turn: str | None, name: str) -> str:
    """The request a new one is made with: the same in a turn that runs again, so that nobody is made twice."""
    seed = f"{session}\0{turn}\0{name}" if turn else secrets.token_hex(16)
    return f"said-{hashlib.sha256(seed.encode()).hexdigest()[:40]}"


def first_runs(kernel: "Kernel | None", session: str, new: NewHeinzel) -> None:
    """Let each of its jobs run once, as after a press on a card; it runs at its times all the same."""
    if kernel is None:
        return
    from heinzel.modules.heinzel._job_runs import JobRuns  # noqa: PLC0415 - a run needs these tools itself

    with contextlib.suppress(HeinzelError):
        runs = kernel.resolve(JobRuns)
        for job in new.jobs:
            with contextlib.suppress(HeinzelError):
                runs.first(session, job.job_id)


__all__ = ["born_as", "first_runs", "job_of", "new_job", "on_what_was_judged"]
