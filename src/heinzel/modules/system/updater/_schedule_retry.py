"""When the automatic update schedule asks again: soon after a failed check, at once after a repair (ADR 0116).

A part of `_schedule.Schedule`, which it extends.

- A check that GitHub or PyPI didn't answer (a Mac that just woke, a slow `gh api`) is asked again after
  `CHECK_RETRY`, doubling up to the usual cadence, instead of only at the next half hour (f2h7w).
- A failed update waits six hours (`RETRY_AFTER_FAILURE`). That wait is for the update itself, not for what blocked
  it: once another installation change's gate is gone, or the installed tool is no longer the one the update failed on
  (a doctor fix, the standard reinstall), the next check tries again (4d0pr).
- An update that couldn't be downloaded installed nothing: it is tried again after `DOWNLOAD_RETRY`, doubling up to
  the six hours, so a short network drop costs minutes (6m5cb).
- A verified plugin rollback whose handover was uncertain gets one early countdown on Dev if a fresh check
  confirms the same selection and the daemon has observed that exact restored installation (82t2x).
"""

__lazy_modules__ = [
    "heinzel.modules.system._handover",
    "heinzel.modules.system.updater._busy",
    "heinzel.modules.system.updater._schedule_plan",
    "heinzel.modules.system.updater._schedule_release",
    "heinzel.modules.system.updater._schedule_state",
]

import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import DaemonInstallationLifecycle, Installation
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system._handover import RestoredHandoverError
from heinzel.modules.system.updater._busy import gate_present
from heinzel.modules.system.updater._schedule_busy import ScheduleBusy
from heinzel.modules.system.updater._schedule_plan import (
    RELOAD_RETRY,
    Plan,
    download_failed,
    failed,
    failure_message,
)
from heinzel.modules.system.updater._schedule_release import plan_news
from heinzel.modules.system.updater._schedule_state import unlock as _unlock
from heinzel.services.install import _replaced_files

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had: log names stay as they were before the plan moved here."""

events = get_logger("web.auto_update")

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
        plan.failed_handover,
        plan.handover_retry_until,
        plan_news(plan),
    )


def _record_rollback(plan: Plan, error: RestoredHandoverError, attempted: dict[str, Any]) -> None:
    """Preserve refusal of the attempted release, or bind evidence only to an unchanged plugin selection."""
    if error.refused:
        plan.refused = {"core": attempted["core"], "plugins": attempted["plugins"]}
        plan.message = plan.failed_reason
    elif (
        plan.core is None
        and plan.plugins
        and plan.failed_tool == error.pending.generation
        and plan_news(plan) == attempted
    ):
        plan.failed_handover = error.pending.request_id


class ScheduleRetry(ScheduleBusy):
    """The retry side of the schedule; what it needs of the rest is declared here."""

    _stop: threading.Event
    _next_check: datetime
    _looked: tuple[datetime, bool, bool] | None
    plan: Plan

    _reload_at: datetime = datetime.min.replace(tzinfo=UTC)
    _failed_checks: int = 0
    """Consecutive unanswered checks, capped once the retry reaches the usual cadence; this process only."""

    def _fail(
        self,
        message: str,
        *,
        reason: str | None = None,
        gate: bool = False,
        rollback: tuple[RestoredHandoverError, dict[str, Any]] | None = None,
        download: bool = False,
    ) -> None:
        tool = self._tool()
        with self._editing() as plan:
            if download:
                download_failed(plan, message, self._clock(), self._version)
            else:
                failed(plan, message, self._clock(), self._version, reason)
            plan.failed_tool, plan.failed_gate = tool, gate
            if rollback is not None:
                _record_rollback(plan, *rollback)
        log_event(events, "update.auto.failed", level=logging.WARNING, outcome="error", reason=self.plan.failed_reason)
        _unlock(self._applying)
        self._applying = None

    def _load_installed(self, now: datetime) -> bool:
        """Restart into the hz installed under this process, declared by `Schedule`."""
        raise NotImplementedError

    def _files_replaced(self, now: datetime) -> bool:
        """Whether this process restarts because something failed on the files another update replaced.

        At the next step instead of the next check, and with automatic updates off too: nothing is installed. When
        work holds the restart off, or it fails, it is asked again after `RELOAD_RETRY`.
        """
        if not _replaced_files.noticed() or now < self._reload_at:
            return False
        self._reload_at = now + RELOAD_RETRY
        return self._load_installed(now)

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

    def _rollback_observed(self, plan: Plan, now: datetime) -> bool:
        """A new tick must cover the exact restored generation after its gates and handover have settled."""
        if not plan.failed_handover or not plan.failed_at or not plan.failed_tool or not self._gate_gone():
            return False
        if plan.handover_retry_until and now < plan.handover_retry_until:
            return False
        try:
            lifecycle = self._kernel.resolve(DaemonInstallationLifecycle)
            observed = lifecycle.observation(plan.failed_handover)
            return (
                observed is not None
                and observed.request_id == plan.failed_handover
                and observed.version == self._version
                and observed.fingerprint == plan.failed_tool
                and plan.failed_at < datetime.fromisoformat(observed.tick_at) <= now
                and self._kernel.resolve(Installation).startup_state_matches()
                and self._tool() == plan.failed_tool
                and self._gate_gone()
            )
        except Exception:  # noqa: BLE001 - any missing or unreadable proof keeps the normal delay
            return False

    def _repair_reason(self, plan: Plan, now: datetime, *, fresh_plugins: bool) -> str | None:
        if fresh_plugins:
            if self._rollback_observed(plan, now):
                return "the daemon confirmed the verified rollback of this plugin update"
            return None
        if plan.failed_gate and self._gate_gone():
            return "the installation change that held the update is gone"
        if plan.failed_tool is not None and (tool := self._tool()) is not None and tool != plan.failed_tool:
            return "the installation was repaired or reinstalled since the update failed"
        return None

    def _clear_repaired(self, now: datetime, *, fresh_plugins: bool = False) -> None:
        """Drop the six-hour wait of a failure whose cause was repaired since; the news waits only for its window."""
        plan = self.plan
        if plan.retry_at is None or plan.retry_at <= now or not (plan.failed_gate or plan.failed_tool):
            return
        record = _retry_record(plan)
        why = self._repair_reason(plan, now, fresh_plugins=fresh_plugins)
        if why is None:
            return
        with self._editing() as edited:
            # Another window can record a new failure or postpone while we check the installation.
            if _retry_record(edited) != record:
                return
            if edited.postponements or edited.refused or edited.blocked or edited.applying:
                return
            log_event(log, "update.auto.retry_cleared", reason=why, retry_at=plan.retry_at.isoformat())
            if fresh_plugins:
                edited.handover_retry_until = edited.retry_at
            edited.clear_retry()
            if edited.pending:
                edited.window_at = now
