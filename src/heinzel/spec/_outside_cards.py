"""What a chat asks about the tasks of outside agents, whose changes wait in it for a press (ADR 0247).

The chat has the cards; which task and which agent a run belongs to, and whether that task was stopped, the module with
the Heinzels knows.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final, NamedTuple

TASK_RUN: Final = "/run-out-"
"""What the run of such a task has in its name, JOB/RUN."""


class TaskOfRun(NamedTuple):
    """The task a run did its turn for."""

    task: str
    """The id of the task."""
    stopped: datetime | None
    """When the task was stopped; None while it was not."""


class OutsideCards:
    """The module with the Heinzels provides it.

    A base class rather than a protocol, so the kernel injects it by type like any other service.
    """

    def runs(self, session: str) -> Mapping[str, TaskOfRun]:
        """The runs of this Heinzel that did a task, by their ids: what a stopped task left goes with it.

        Raises:
            HeinzelError: If the record of the tasks can't be read.
        """
        raise NotImplementedError

    def no_room(self, session: str, run: str, change: str, waiting: Sequence[str]) -> str:
        """Why the run with the id `run` can't leave `change` for the person now; empty when it can.

        `waiting`: the run behind each change of such a task that would wait beside it.
        """
        raise NotImplementedError


__all__ = ["TASK_RUN", "OutsideCards", "TaskOfRun"]
