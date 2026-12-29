"""When a run comes at another time than its job's, and who its person is: what it hears of both (ADR 0194).

Right after Create a Heinzel runs once, so that its person sees what they will get. A reminder of tablets that came
then, at half past nine, read like the real one. So hz itself writes above such a report that it is a sample, and for
what time: a model may forget it, and nobody may take a tablet twice for that.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._two_places",
]

import logging
from datetime import datetime
from typing import Final

from heinzel import Kernel, ModuleSettings
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun
from heinzel.modules.heinzel._job_times import moment_words, next_time
from heinzel.modules.heinzel._said_language import named, say
from heinzel.modules.heinzel._two_places import theirs
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

logger = logging.getLogger(__name__)

FIRST: Final = "run-first-"
"""How the id of the run right after Create begins."""
_NAME: Final = 80
"""How many letters of a name a run hears."""


class _Person(ModuleSettings):
    """The one thing of the person's profile a run hears."""

    name: str | None = None


def name_of_person(kernel: Kernel) -> str:
    """The person's name as it stands in their own settings, on one line; empty when there is none.

    A project's file can't say it (`ModuleSettings`), and a run goes on without it when the settings can't be read.
    """
    try:
        said = kernel.config.reread().settings(_Person, "org").name or ""
    except Exception as exc:  # noqa: BLE001 - whoever needs these settings says what is wrong with them
        log_event(logger, "heinzel.job.nameless", level=logging.WARNING, error=broke(exc))
        return ""
    return " ".join(said.split())[:_NAME]


def sample_line(job: HeinzelJob, began: datetime) -> str:
    """What hz writes above a sample of `job`, in the job's language: when it is from, and when the real one comes.

    “This is how it looks at 19:00:” stood above an answer that named the time it was written, 15:16.
    """
    due = next_time(job.when, began)
    language = named(f"{job.title}. {job.task}")
    now, there = theirs(began), theirs(due) if due is not None else None
    if there is None:
        return say(language, "A sample from {now}:", now=f"{now.hour}:{now:%M}")
    line = "A sample from {now}. The real one comes at {at}:"
    return say(language, line, now=f"{now.hour}:{now:%M}", at=f"{there.hour}:{there:%M}")


def before_its_time(job: HeinzelJob, run: JobRun, sample: str) -> str:
    """What a run hears of the time that its person asked for, or that comes right after Create.

    `sample`: the line hz writes above its report.
    """
    began, due = run.started_at, next_time(job.when, run.started_at)
    first = run.run_id.startswith(FIRST)
    why = (
        "Your person has just made you, and this is your first run"
        if first
        else "Your person has just asked for this run"
    )
    comes = f"Its time has not come: it comes next on {moment_words(due)}." if due is not None else "It has no times."
    if sample:
        how = (
            "So it is a sample. Write what your person will read then, as if it were that time; what you read is as it "
            f"is now. hz writes “{sample}” above it, so don't say that yourself."
        )
    else:
        how = "Say what is so now, and never write as if its time had come: a reminder names the time it is for."
    return f"It is {moment_words(began)}. {why}. {comes} {how}"
