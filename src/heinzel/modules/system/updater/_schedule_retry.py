"""When the automatic update schedule asks again: soon after a failed check, at once after a repair (ADR 0116).

A part of `_schedule.Schedule`, which it extends.

- A check that GitHub or PyPI didn't answer (a Mac that just woke, a slow `gh api`) is asked again after
  `CHECK_RETRY`, doubling up to the usual cadence, instead of only at the next half hour (f2h7w).
- A failed update waits six hours (`RETRY_AFTER_FAILURE`). That wait is for the update itself, not for what blocked
  it: once another installation change's gate is gone, or the installed tool is no longer the one the update failed on
  (a doctor fix, the standard reinstall), the next check tries again (4d0pr).
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._busy",
    "heinzel.modules.system.updater._schedule_plan",
]

import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import Installation
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._busy import gate_present
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import Plan, failure_message

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had: log names stay as they were before the plan moved here."""

CHECK_RETRY = timedelta(minutes=2)
"""How soon a check that wasn't answered is asked again; each failure in a row doubles it, up to the cadence."""


WAKE_GAP = timedelta(minutes=1)
"""A one-second scheduler sleep that lasted a minute may have spanned system sleep."""
WAKE_PROBES = 6
WAKE_PROBE_SECONDS = 1
WAKE_WAIT_SECONDS = 4
"""Six one-second queries, with at most five four-second waits, before the release check proceeds anyway."""


def _network_ready() -> bool:
    """Ask macOS for its route to the release host. An unavailable tool leaves the actual check in charge."""
    try:
        result = SYSTEM_RUNNER.run(("/usr/sbin/scutil", "-r", "api.github.com"), timeout=WAKE_PROBE_SECONDS)
    except OSError:
        return True
    except subprocess.TimeoutExpired:
        return False
    if result.returncode:
        return True
    flags = {part.strip() for part in result.stdout.split(",")}
    return "Reachable" in flags and "Connection Required" not in flags


def _retry_record(plan: Plan) -> tuple[object, ...]:
    """The failure and repair evidence a check applies to, independent of message dismissals."""
    return (
        plan.retry_at,
        plan.failed_at,
        plan.failed_on,
        plan.failed_target,
        plan.failed_reason,
        plan.failed_tool,
        plan.failed_gate,
    )


class ScheduleRetry:
    """The retry side of the schedule; what it needs of the rest is declared here."""

    _kernel: UpdateKernel
    _version: str
    _error: str | None
    _clock: Callable[[], datetime]
    _stop: threading.Event
    _next_check: datetime
    _looked: tuple[datetime, bool, bool] | None
    plan: Plan

    _failed_checks: int = 0
    """Consecutive unanswered checks, capped once the retry reaches the usual cadence; this process only."""

    def _editing(self) -> Any:  # noqa: ANN401 - the plan's context manager, declared by `Schedule`
        """The saved plan, to change and save."""
        raise NotImplementedError

    def _with_reason(self, message: str | None) -> str | None:
        """The plan's failure message with why it failed, when this process saw the failure; the stored words stay."""
        if message is not None and self._error and message == failure_message(self._version):
            return f"{message} Reason: {self._error}"
        return message

    def _stopped_during_wake(self, before_wait: datetime, reason: Callable[[], str | None]) -> bool:
        """A due automatic check after macOS sleep waits briefly for a route; ordinary ticks run immediately."""
        now = self._clock()
        platform: str = sys.platform
        if platform != "darwin" or now - before_wait < WAKE_GAP or now < self._next_check or reason() is not None:
            return False
        for attempt in range(WAKE_PROBES):
            if attempt and self._stop.wait(WAKE_WAIT_SECONDS):
                return True
            if _network_ready():
                break
        return self._stop.is_set()

    def _after_check(self, now: datetime, every: timedelta) -> None:
        """Ask again within minutes when the check at `now` wasn't answered; an answered one resets the count."""
        if self._looked is None or self._looked[0] != now:
            return  # nothing was asked: this process restarts into another hz
        if self._looked[1] and self._looked[2]:
            self._failed_checks = 0
            return
        retry = min(CHECK_RETRY * 2**self._failed_checks, every)
        if retry < every:
            self._failed_checks += 1
        self._next_check = min(self._next_check, now + retry)
        log_event(log, "update.auto.check_retry", retry_in_seconds=round(retry.total_seconds()))

    def _tool(self) -> str | None:
        """The installed tool's startup fingerprint; None when it can't be read (doubt clears nothing)."""
        try:
            return self._kernel.resolve(Installation).startup_fingerprint()
        except Exception:
            log.debug("the installed tool's fingerprint couldn't be read", exc_info=True)
            return None

    def _gate_gone(self) -> bool:
        """Whether no installation change gate is there now; doubt counts as there."""
        try:
            return not gate_present(self._kernel.resolve(Installation).prefix, self._kernel.settings.state_dir)
        except Exception:  # noqa: BLE001 - unreadable gates keep the failure as it is
            return False

    def _note_failure(self, *, gate: bool = False) -> None:
        """Keep, beside the failure just recorded, the tool it failed on and whether a stale gate caused it."""
        tool = self._tool()
        with self._editing() as plan:
            plan.failed_tool = tool
            plan.failed_gate = gate or plan.failed_gate

    def _clear_repaired(self, now: datetime) -> None:
        """Drop the six-hour wait of a failure whose cause was repaired since; the news waits only for its window."""
        plan = self.plan
        if plan.retry_at is None or plan.retry_at <= now or not (plan.failed_gate or plan.failed_tool):
            return
        record = _retry_record(plan)
        why: str | None = None
        if plan.failed_gate and self._gate_gone():
            why = "the installation change that held the update is gone"
        elif plan.failed_tool is not None and (tool := self._tool()) is not None and tool != plan.failed_tool:
            why = "the installation was repaired or reinstalled since the update failed"
        if why is None:
            return
        with self._editing() as edited:
            # Another window can record a new failure or postpone while we check the installation.
            if _retry_record(edited) != record:
                return
            if edited.postponements or edited.refused or edited.blocked or edited.applying:
                return
            log_event(log, "update.auto.retry_cleared", reason=why, retry_at=plan.retry_at.isoformat())
            edited.clear_retry()
            if edited.pending:
                edited.window_at = now
