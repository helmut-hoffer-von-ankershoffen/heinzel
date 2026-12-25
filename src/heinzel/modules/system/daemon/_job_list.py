"""The jobs a running service knows: it takes up what was approved, changed or taken away meanwhile (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel.modules.system.daemon._task_state import Task, TaskState
from heinzel.services.core import _jobs_changed

if TYPE_CHECKING:
    from heinzel.modules.system.daemon._scheduler import Scheduler

EVERY: Final = timedelta(minutes=15)
"""The service reads the jobs again after this without a word, for data that changes without one."""

_NEVER: Final = timedelta(days=365_000)


def take_up(scheduler: "Scheduler", tasks: Sequence[Task]) -> bool:
    """Go on with these jobs. A new one starts at its next slot; False while a run of one that is gone still goes on."""
    there = {task.id for task in tasks}
    going = [
        replace(task, trigger="every", schedule="", every=_NEVER)  # it is only watched to its end
        for task in scheduler.tasks
        if task.id not in there and scheduler.running[task.id]
    ]
    for task in going:
        scheduler.queue[task.id].clear()
    scheduler.tasks = [*tasks, *going]
    for task in tasks:
        if task.id not in scheduler.states:
            scheduler.states[task.id], scheduler.running[task.id] = TaskState(), []
            scheduler.queue[task.id] = deque()
    known = {task.id for task in scheduler.tasks}
    for table in (scheduler.states, scheduler.running, scheduler.queue, scheduler.queued_at, scheduler.rests):
        for gone in [job for job in table if job not in known]:
            del table[gone]
    return not going


class JobList:
    """When to read the jobs again, and what to make of them."""

    def __init__(self, folder: Path, now: datetime) -> None:
        """Begin where the service just read them all; `folder` is its state folder."""
        self._folder, self._said, self._until = folder, _jobs_changed.told(folder), now + EVERY

    def look(self, scheduler: "Scheduler", read: Callable[[], Sequence[Task] | None], now: datetime) -> None:
        """Take up what `read` finds if something was said or the time is up; None from it means: not readable now."""
        said = _jobs_changed.told(self._folder)
        if said == self._said and self._until - EVERY <= now < self._until:
            return
        tasks = read()
        if tasks is None:
            self._said, self._until = said, now + timedelta(minutes=1)
            return
        settled = take_up(scheduler, tasks)
        self._said, self._until = said, now + (EVERY if settled else timedelta(0))
