"""How many changes that tasks of outside agents prepared wait at once, and which went with their task (ADR 0247).

A person has to read each. So there is a most for all agents together, and a smaller one for each, or a single agent
could take every place. One that is refused stands on no card: the run keeps that, for its task is not done then.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._outside_journal",
    "heinzel.modules.heinzel._outside_places",
]

from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from datetime import datetime
from typing import TYPE_CHECKING, Final, override

from heinzel import Kernel
from heinzel.modules.heinzel._outside_journal import STOPPED, Known, OutsideJournal
from heinzel.modules.heinzel._outside_places import placed
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._outside_cards import OutsideCards

if TYPE_CHECKING:
    from heinzel.services.session._outside_tasks import Agent

MOST: Final = 20
"""So many changes that tasks prepared wait at once for one Heinzel's person."""
MOST_OF_ONE: Final = 10
"""And so many of them from the tasks of one agent."""
_FULL: Final = (
    "Nothing was done: {many} wait for your person already, and more can't wait. Say in the report that they have to "
    "look at those first, and what is left."
)
_ON_NO_CARD: Final = "A change of this task could not be suggested, for {many} waited for its person already"
_OF_ALL: Final = "{most} changes that tasks from outside prepared"
_OF_ONE: Final = "{most} changes that tasks of this agent prepared"
REFUSED: Final[ContextVar[dict[str, str] | None]] = ContextVar("hz_outside_refused", default=None)
"""Each change that the run of a task could not leave, and why, for its agent; None outside such a run."""


class OutsideRoom(OutsideCards):
    """Knows from the record of the tasks whose a card is."""

    def __init__(self, sessions: SessionCrud) -> None:
        """Read the tasks through `sessions`."""
        self._journal = OutsideJournal(sessions)

    @override
    def stopped(self, session: str) -> Mapping[str, datetime]:
        """When the task of each run was stopped; the runs of the others are not in it."""
        tasks = [each for each in self._journal.all().values() if each.heinzel == session]
        return {run.run_id: task.stopped for task in tasks if task.stopped is not None for run in task.runs}

    @override
    def no_room(self, session: str, run: str, change: str, waiting: Sequence[str]) -> str:
        """Why the change can't wait beside those of the runs in `waiting`; the run hears it, and later its agent."""
        whose = {each.run_id: task.agent for task in self._journal.all().values() for each in task.runs}
        agent, many = whose.get(run), ""
        if len(waiting) >= MOST:
            many = _OF_ALL.format(most=MOST)
        elif agent is not None and sum(whose.get(each) == agent for each in waiting) >= MOST_OF_ONE:
            many = _OF_ONE.format(most=MOST_OF_ONE)
        refused = REFUSED.get()
        if refused is not None:
            refused.pop(change, None)  # asked for once more, it counts as it ended then
            if many:
                refused[change] = _ON_NO_CARD.format(many=many)
        return _FULL.format(many=many) if many else ""


def on_no_card(known: Known) -> str | None:
    """Why the last run of a task could not leave a change for the person; None when it left all it wanted to."""
    ended = known.runs[-1].ended if known.runs else None
    if ended is None or ended.data.get("state") != "declined":
        return None
    return str(ended.data.get("why") or "") or None


def stop(kernel: Kernel, journal: OutsideJournal, agent: "Agent", task: str) -> None:
    """Stop a task, also one that is over but for changes at a place: the cards that wait for them go then.

    Raises:
        HeinzelError: If it is not this agent's.
    """
    before = journal.stop(agent, task)
    if before.goes_on or before.stopped is not None:
        return
    if all(card.state != "waits" for card in placed(kernel, before.heinzel, before.cards).cards):
        return
    month = journal.files()[0].parent.name
    with journal.store.writer(month, wait=True) as writer:
        if journal.one(agent, task).stopped is None:
            writer.append(STOPPED, data={"task": task})


__all__ = ["MOST", "MOST_OF_ONE", "REFUSED", "OutsideRoom", "on_no_card", "stop"]
