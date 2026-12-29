"""What an agent hears of the jobs that wake a Heinzel by itself: that they are there, not when they ran (ADR 0264).

Such a job begins the runs of tasks on a trigger, too. When it ran would say when something turned, such as that
somebody came home. That a job fails or is stopped is still told.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Callable, Iterable
from typing import Final

from heinzel import Kernel
from heinzel.modules.system.daemon._models import DaemonStatus, JobInfo, LogLine
from heinzel.spec._trigger_tasks import TriggerTasks

OWN: Final = "heinzel:own-"
"""How the jobs are called that wake one Heinzel (`_own_runs`)."""
_POSTED: Final = "posted "
"""How the line begins that says how many notices came up."""
_NAMED: Final = re.compile(rf"{OWN}[\w-]*")


type Woken = Callable[[str], bool]
"""Whether this is the job of a Heinzel that a trigger wakes, or once did."""


def woken_by_a_trigger(kernel: Kernel) -> Woken:
    """How such a job is known; when nobody can tell now, every job that wakes a Heinzel counts as one."""
    said = kernel.resolve(TriggerTasks).sessions() if kernel.provides(TriggerTasks) else None
    those = None if said is None else {f"{OWN}{each.lower()}" for each in said}
    return lambda job: job.startswith(OWN) and (those is None or job in those)


def jobs_for_an_agent(jobs: Iterable[JobInfo], woken: Woken) -> list[JobInfo]:
    """The jobs, those that a trigger wakes without their last run."""
    unsaid = {"next_run": None, "last_disposition": None, "last_as_of": None, "passed": None, "tried": None}
    return [each.model_copy(update=unsaid) if woken(each.job) else each for each in jobs]


def status_for_an_agent(status: DaemonStatus, woken: Woken) -> DaemonStatus:
    """The state of the service without the tasks that a trigger wakes."""
    return status.model_copy(
        update={
            "tasks": [each for each in status.tasks if not woken(each.id)],
            "overdue": [each for each in status.overdue if not woken(each.partition(" ")[0])],
        }
    )


def lines_for_an_agent(lines: Iterable[LogLine], woken: Woken) -> list[LogLine]:
    """The log without what names such a job, and without how many notices came up when."""

    def tells(line: LogLine) -> bool:
        named = _NAMED.findall(f"{line.job} {line.message} {line.receipt}")
        return line.message.startswith(_POSTED) or any(map(woken, named))

    return [each for each in lines if not tells(each)]


__all__ = ["OWN", "jobs_for_an_agent", "lines_for_an_agent", "status_for_an_agent", "woken_by_a_trigger"]
