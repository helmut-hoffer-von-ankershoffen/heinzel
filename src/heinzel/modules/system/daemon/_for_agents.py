"""What an agent hears of the jobs that wake a Heinzel by itself: that they are there, not when they ran (ADR 0264).

Such a job begins the runs of tasks on a trigger, too. When it ran would say when something turned, such as that
somebody came home. That a job fails or is stopped is still told.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable
from typing import Final

from heinzel.modules.system.daemon._models import DaemonStatus, JobInfo, LogLine

OWN: Final = "heinzel:own-"
"""How the jobs are called that wake one Heinzel (`_own_runs`)."""
_POSTED: Final = "posted "
"""How the line begins that says how many notices came up."""


def jobs_for_an_agent(jobs: Iterable[JobInfo]) -> list[JobInfo]:
    """The jobs, those of Heinzels without their last run."""
    unsaid = {"next_run": None, "last_disposition": None, "last_as_of": None, "passed": None, "tried": None}
    return [each.model_copy(update=unsaid) if each.job.startswith(OWN) else each for each in jobs]


def status_for_an_agent(status: DaemonStatus) -> DaemonStatus:
    """The state of the service without the tasks that wake Heinzels."""
    return status.model_copy(
        update={
            "tasks": [each for each in status.tasks if not each.id.startswith(OWN)],
            "overdue": [each for each in status.overdue if not each.startswith(OWN)],
        }
    )


def lines_for_an_agent(lines: Iterable[LogLine]) -> list[LogLine]:
    """The log without what names such a job, and without how many notices came up when."""
    return [
        each
        for each in lines
        if OWN not in f"{each.job} {each.message} {each.receipt}" and not each.message.startswith(_POSTED)
    ]


__all__ = ["OWN", "jobs_for_an_agent", "lines_for_an_agent", "status_for_an_agent"]
