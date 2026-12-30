"""A run that a rule brought and that works in a folder, in the process of its own (ADR 0224, 0264).

The service that saw the rule turn only starts that process. What the run is for stands in the memory of the rule, so
the process takes it from there: the run hears that a trigger woke it, begins again as the same one when its model is
gone, and what it was told of is not new any more once it is through.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._own_runs",
    "heinzel.modules.heinzel._rule_marks",
    "heinzel.modules.heinzel._rules",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._user_chat",
]

import logging
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, override

from heinzel import Kernel
from heinzel.modules.heinzel._job_records import STARTED
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._own_runs import OwnRuns
from heinzel.modules.heinzel._rule_marks import ruled_runs
from heinzel.modules.heinzel._rule_runs import RuleRuns
from heinzel.modules.heinzel._rules import Rules, ruled
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core._durable_state import StateUnreadableError
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from collections.abc import Generator

    from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun

logger = logging.getLogger(__name__)


class FolderRuleRuns(RuleRuns):
    """Carries out one run in a folder that a rule brought."""

    @override
    def work(self, session: str, run_id: str, leaving: Callable[[], bool], until: Callable[[datetime], None]) -> None:
        """Carry it out, once, with the changes it is for."""
        try:
            self._takes(session, run_id)
        except StateUnreadableError as exc:  # the work is done all the same, but it never begins a second time
            self._not_noted(exc)
        super().work(session, run_id, leaving, until)

    def _takes(self, session: str, run_id: str) -> None:
        """Take from the memory of the rules what this run was begun for, if its task still has that rule."""
        tasks = Rules(self._kernel, self._crud, session).memory.read().tasks
        for each in ruled(self._crud, session, datetime.now(UTC)):
            seen = tasks.get(each.task)
            if seen is not None and seen.run == run_id and seen.of == each.rule.digest:
                self._woken_by[run_id] = (each, seen.given)

    @override
    @contextmanager
    def _place(
        self, session: str, run: "JobRun", access: "Access", ends: Callable[[], bool], *, own_process: bool
    ) -> "Generator[Any]":
        """The folder: only a job comes here, never what a Heinzel set itself to do.

        Yields:
            The place, for as long as the block runs.
        """
        with super(OwnRuns, self)._place(session, run, access, ends, own_process=own_process) as at:
            yield at

    @override
    def _begin_again(self, session: str, _run: "JobRun", following: "JobRun") -> "HeinzelJob | None":
        """Only as the run the rules know: another one would do the work, and then that of the rule once more."""
        return super()._begin_again(session, _run, following) if _run.run_id in self._woken_by else None

    @override
    def _carry_out(
        self,
        session: str,
        job: "HeinzelJob",
        run: "JobRun",
        ends: Callable[[], bool],
        over: datetime | None = None,
    ) -> "JobRun":
        ended = super()._carry_out(session, job, run, ends, over)
        if (by := self._woken_by.get(ended.run_id)) is not None:
            try:
                self._through(Rules(self._kernel, self._crud, session), by[0], ended.outcome)
            except StateUnreadableError as exc:  # the run is over; the next look of the service says it, too
                self._not_noted(exc)
        return ended

    @staticmethod
    def _not_noted(exc: StateUnreadableError) -> None:
        log_event(logger, "heinzel.rules.unreadable", level=logging.WARNING, error=broke(exc))


def runs_for(kernel: Kernel, session: str, run_id: str) -> JobRuns:
    """Who carries out this run in a folder: one that a rule brought has more to hear and to note."""
    crud = kernel.resolve(SessionCrud)
    events = crud.repository.control_read(session).events
    timed = any(e.kind == STARTED and e.key == run_id and e.data.get("meant_for") for e in events)
    if not timed or run_id not in ruled_runs(events):  # its person may have pressed Try it now
        return kernel.resolve(JobRuns)
    return FolderRuleRuns(kernel, crud, kernel.resolve(UserChatService))


__all__ = ["FolderRuleRuns", "runs_for"]
