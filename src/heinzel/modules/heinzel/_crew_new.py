"""What a Heinzel's word adds: one more job for one that is there, and the look of a new one (ADR 0220).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_wish",
    "heinzel.modules.heinzel._crew_words",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_tool_words",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._new_look",
    "heinzel.modules.heinzel._task_times",
    "heinzel.modules.heinzel._with_sound",
]

import contextlib
import hashlib
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._crew_wish import about_a_job
from heinzel.modules.heinzel._crew_words import turned
from heinzel.modules.heinzel._job_journal import MAX_JOBS
from heinzel.modules.heinzel._job_model import one_of_both
from heinzel.modules.heinzel._job_models import HeinzelJob, NewHeinzel
from heinzel.modules.heinzel._job_tool_words import OtherChange
from heinzel.modules.heinzel._job_tools import job_id_for
from heinzel.modules.heinzel._new_look import HATS, SHIRTS
from heinzel.modules.heinzel._task_times import timeless
from heinzel.modules.heinzel._with_sound import hearable

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pydantic import JsonValue

    from heinzel import Kernel
    from heinzel.modules.heinzel._crew_words import Stand
    from heinzel.modules.heinzel._job_model import JobModel
    from heinzel.modules.heinzel._session_models import HeinzelAppearance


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


def own_look(name: str, said: "JsonValue", worn: "Callable[[], Sequence[HeinzelAppearance]]") -> "dict[str, JsonValue]":
    """What was said of its look, and for the rest a hat and a shirt that nobody of `worn` has together."""
    look = dict(said) if isinstance(said, dict) else {}
    if {"hat", "shirt"} <= set(look):
        return look
    begin = int(hashlib.sha256(name.casefold().encode()).hexdigest()[:8], 16)
    hats = [str(look["hat"])] if "hat" in look else [*HATS]
    shirts = [str(look["shirt"])] if "shirt" in look else [*SHIRTS]
    pairs = [(hat, shirt) for shirt in turned(shirts, begin // len(HATS)) for hat in turned(hats, begin)]
    # One that never chose is drawn in a red hat and a green shirt.
    together: list[tuple[str, str]] = [(each.hat or HATS[0], each.shirt or SHIRTS[0]) for each in worn()]
    hats_worn, shirts_worn = [each[0] for each in together], [each[1] for each in together]
    hat, shirt = min(pairs, key=lambda pair: (pair in together, hats_worn.count(pair[0]), shirts_worn.count(pair[1])))
    return {"hat": hat, "shirt": shirt, **look}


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


__all__ = ["first_runs", "new_job", "own_look"]
