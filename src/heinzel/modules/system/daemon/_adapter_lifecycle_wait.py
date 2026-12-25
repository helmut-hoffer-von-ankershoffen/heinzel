"""What a change of the installation waits for: another writer's lifecycle lock, and the jobs that run."""

__lazy_modules__ = ["heinzel.modules.system.daemon._runtime"]

import logging
import time
from typing import TYPE_CHECKING

from heinzel import Progress
from heinzel.kernel import DaemonLifecycleWait
from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon._runtime import held

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel import Kernel

logger = logging.getLogger("heinzel.modules.system.daemon._service")
LIFECYCLE_POLL_SECONDS = 2.0
JOBS_WAIT_SECONDS = 60.0
"""How long an installation waits for the jobs that run: most end in seconds, and a job loads its files as it starts."""
_HOLDERS = {"tick": "the background service's current run of its jobs", "other": "an update or another Heinzel change"}
"""Plain words for who holds the lifecycle lock, by the stable token the log records."""


_SECONDS_SHOWN_BELOW = 90


def _budget(seconds: float) -> str:
    """A wait budget in plain words: seconds below 90, else whole minutes."""
    return f"{seconds:g} s" if seconds < _SECONDS_SHOWN_BELOW else f"{round(seconds / 60)} min"


class LifecycleWaits:
    """The waiting of DaemonService, before it takes the lifecycle lock and once it holds it."""

    if TYPE_CHECKING:
        state_dir: Path
        lifecycle_wait_seconds: float | None
        _kernel: Kernel

        def lifecycle_busy(self) -> bool: ...

    lifecycle_poll_seconds: float = LIFECYCLE_POLL_SECONDS
    jobs_wait_seconds: float = JOBS_WAIT_SECONDS
    """How long an installation waits, once it holds the lifecycle lock, for the jobs that run then."""

    def _lifecycle_holder(self) -> str:
        """`tick` while a tick runs its jobs, else `other` (an update or another change); from read-only probes."""
        return "tick" if held(self.state_dir / "tick.lock") else "other"

    def _wait_budget(self) -> float:
        """Seconds a lifecycle writer waits now: the fixed budget, or the head's bound one, or none."""
        if self.lifecycle_wait_seconds is not None:
            return self.lifecycle_wait_seconds
        if self._kernel.provides(DaemonLifecycleWait):
            return self._kernel.resolve(DaemonLifecycleWait).seconds
        return 0.0

    def await_lifecycle(self) -> bool:
        """Wait, up to `lifecycle_wait_seconds`, until no other process holds the lifecycle lock; never takes it.

        A tick holds the lock while its jobs run (after a laptop wakes these can take minutes), and an update holds it
        while it installs. Only a held lock is waited for: a pending marker with a free lock is left for recovery.
        Returns whether the lock is free now; the caller still acquires it without waiting, as before.
        """
        if not self.lifecycle_busy():
            return True
        budget = self._wait_budget()
        if budget <= 0:
            return False
        holder = self._lifecycle_holder()
        log_event(logger, "daemon.lifecycle.wait", phase="start", holder=holder, budget_seconds=budget)
        started = time.monotonic()
        deadline = started + budget
        with self._kernel.resolve(Progress).task(f"Waiting for {_HOLDERS[holder]} to finish (up to {_budget(budget)})"):
            while self.lifecycle_busy() and time.monotonic() < deadline:
                time.sleep(min(self.lifecycle_poll_seconds, max(0.0, deadline - time.monotonic())))
        free = not self.lifecycle_busy()
        log_event(
            logger,
            "daemon.lifecycle.wait",
            phase="outcome",
            holder=holder,
            outcome="free" if free else "busy",
            waited_seconds=round(time.monotonic() - started, 1),
        )
        return free

    def _await_jobs(self) -> None:
        """Wait, up to `jobs_wait_seconds`, for the runs that are going: a job still loading would find half the files.

        The caller holds the lifecycle lock, so the resident service starts no further one. A run that takes longer
        doesn't hold the installation up; it goes on as if nothing had been waited for.
        """
        tick = self.state_dir / "tick.lock"
        if not held(tick) or self.jobs_wait_seconds <= 0:
            return
        started = time.monotonic()
        deadline = started + self.jobs_wait_seconds
        most = _budget(self.jobs_wait_seconds)
        with self._kernel.resolve(Progress).task(f"Waiting for {_HOLDERS['tick']} to finish (up to {most})"):
            while (going := held(tick)) and time.monotonic() < deadline:
                time.sleep(min(self.lifecycle_poll_seconds, max(0.0, deadline - time.monotonic())))
        log_event(
            logger,
            "daemon.jobs.wait",
            level=logging.WARNING if going else logging.INFO,
            outcome="still running" if going else "ended",
            waited_seconds=round(time.monotonic() - started, 1),
        )

    def _lifecycle_refusal(self, *, busy: bool) -> str:
        """Why a lifecycle writer can't start, in plain words, with what to do; `busy` when the lock was held."""
        if busy:
            budget = self._wait_budget()
            waited = f" after waiting {_budget(budget)}" if budget > 0 else ""
            return (
                f"The daemon lifecycle is changing: {_HOLDERS[self._lifecycle_holder()]} is still running{waited}. "
                "Nothing was changed; try again in a minute or two."
            )
        return (
            "The daemon lifecycle requires recovery: an earlier update or service change did not finish. "
            "Nothing was changed; `hz system doctor fix` repairs it or names the fix."
        )
